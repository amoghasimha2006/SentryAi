from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy.orm import Session

from app.db.batch_utils import (
    DEFAULT_SQLITE_BATCH_SIZE,
    bulk_insert_in_batches,
    fetch_in_batches,
    update_in_batches,
)
from app.db.models import DatasetProcessingRun, Drive, ModelVersion, Prediction, SystemSetting
from app.ml.predictor import score_latest_drive_observations
from app.services.alert_service import generate_alerts_for_predictions
from app.services.recommendation_service import generate_recommendations_for_predictions

logger = logging.getLogger(__name__)


def get_risk_thresholds(db: Session) -> Dict[str, float]:
    setting = db.query(SystemSetting).filter(SystemSetting.key == "risk_thresholds").first()
    if setting and isinstance(setting.value_json, dict):
        return {
            "medium_min": float(setting.value_json.get("medium_min", 35.0)),
            "high_min": float(setting.value_json.get("high_min", 70.0)),
        }
    return {"medium_min": 35.0, "high_min": 70.0}


def run_predictions_for_dataset(
    db: Session,
    dataset_id: int,
    model_version: ModelVersion,
    progress_callback: Any = None,
) -> Dict[str, int]:
    """
    Score all drives in the latest preprocessed dataset using the active ModelVersion,
    persist Prediction records, generate deduplicated alerts and maintenance recommendations.
    """
    proc_run = (
        db.query(DatasetProcessingRun)
        .filter(
            DatasetProcessingRun.dataset_id == dataset_id,
            DatasetProcessingRun.status == "completed",
        )
        .order_by(DatasetProcessingRun.completed_at.desc())
        .first()
    )
    if not proc_run or not proc_run.processed_file_path or not Path(proc_run.processed_file_path).exists():
        raise ValueError("Preprocessed dataset parquet file not found. Run preprocessing first.")

    latest_path = (proc_run.report_json or {}).get("latest_parquet_path")
    target_path = latest_path if latest_path and Path(latest_path).exists() else proc_run.processed_file_path
    df_processed = pd.read_parquet(target_path)
    thresholds = get_risk_thresholds(db)

    scored = score_latest_drive_observations(
        artifact_path=model_version.artifact_path,
        df_processed=df_processed,
        medium_min=thresholds["medium_min"],
        high_min=thresholds["high_min"],
    )
    if not scored:
        return {"predictions_created": 0, "alerts_created": 0, "recommendations_created": 0}

    serials = [str(s["serial_number"]) for s in scored]
    drives_map = {
        r.serial_number: r
        for r in fetch_in_batches(
            db,
            (Drive.id, Drive.serial_number),
            Drive.serial_number,
            serials,
            batch_size=DEFAULT_SQLITE_BATCH_SIZE,
        )
    }

    # Mark existing latest predictions for these drives as historical in safe batches
    drive_ids = [d.id for d in drives_map.values()]
    if drive_ids:
        update_in_batches(
            db,
            Prediction,
            Prediction.drive_id,
            drive_ids,
            {"is_latest": False},
            batch_size=DEFAULT_SQLITE_BATCH_SIZE,
            extra_filters=[Prediction.is_latest == True],  # noqa: E712
        )

    now_utc = datetime.now(timezone.utc)
    pred_mappings: List[Dict[str, Any]] = []
    matched_drive_ids: List[int] = []
    for item in scored:
        drive = drives_map.get(str(item["serial_number"]))
        if not drive:
            continue
        matched_drive_ids.append(drive.id)
        pred_mappings.append(
            {
                "drive_id": drive.id,
                "model_version_id": model_version.id,
                "dataset_id": dataset_id,
                "prediction_date": item["prediction_date"],
                "failure_probability": item["failure_probability"],
                "risk_score": item["risk_score"],
                "risk_category": item["risk_category"],
                "prediction_horizon_days": item["prediction_horizon_days"],
                "top_contributing_features_json": item["top_contributing_features"],
                "shap_values_json": item["shap_values"],
                "explanation_text": item["explanation_text"],
                "is_latest": True,
                "created_at": now_utc,
            }
        )

    bulk_insert_in_batches(db, Prediction, pred_mappings, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    db.commit()

    if progress_callback:
        progress_callback(97, "Generating alerts and maintenance recommendations")

    new_predictions: List[Prediction] = fetch_in_batches(
        db,
        Prediction,
        Prediction.drive_id,
        matched_drive_ids,
        batch_size=DEFAULT_SQLITE_BATCH_SIZE,
        extra_filters=[
            Prediction.is_latest == True,  # noqa: E712
            Prediction.model_version_id == model_version.id,
        ],
    )

    alerts_created = generate_alerts_for_predictions(db, new_predictions)
    recs_created = generate_recommendations_for_predictions(db, new_predictions)

    logger.info(
        "Predictions completed: %d predictions, %d alerts, %d recommendations",
        len(new_predictions),
        alerts_created,
        recs_created,
    )
    return {
        "predictions_created": len(new_predictions),
        "alerts_created": alerts_created,
        "recommendations_created": recs_created,
    }
