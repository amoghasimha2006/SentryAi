from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.batch_utils import (
    DEFAULT_SQLITE_BATCH_SIZE,
    bulk_insert_in_batches,
    chunked,
    deduplicate_preserving_order,
    fetch_in_batches,
)
from app.db.models import Drive, MaintenanceRecommendation, Prediction, ProcessingObservation, SmartObservation


SMART_RULE_DESCRIPTIONS = {
    "smart_5_raw": ("Reallocated Sectors Count", "Media surface reallocation detected; inspect for sector growth."),
    "smart_187_raw": ("Reported Uncorrectable Errors", "Uncorrectable read/write errors observed; verify data integrity and backup."),
    "smart_188_raw": ("Command Timeout", "Repeated command timeouts may indicate controller, cable, or head/media latency."),
    "smart_197_raw": ("Current Pending Sector Count", "Unstable sectors awaiting remapping; run extended diagnostics and prepare spare."),
    "smart_198_raw": ("Offline Uncorrectable Sector Count", "Offline surface scan failures detected; high priority for replacement review."),
    "smart_194_raw": ("Drive Temperature (C)", "Check rack airflow, cooling fans, and pod thermal profile if elevated (>45 C)."),
}


def build_recommendation_for_drive(
    drive: Drive,
    prediction: Prediction,
    latest_obs: Optional[SmartObservation | ProcessingObservation],
) -> Dict[str, Any]:
    """Generate grounded maintenance recommendation from actual SMART values and model prediction."""
    triggered: List[Dict[str, Any]] = []

    if latest_obs:
        checks = [
            ("smart_5_raw", latest_obs.smart_5_raw, 0.0),
            ("smart_187_raw", latest_obs.smart_187_raw, 0.0),
            ("smart_188_raw", latest_obs.smart_188_raw, 0.0),
            ("smart_197_raw", latest_obs.smart_197_raw, 0.0),
            ("smart_198_raw", latest_obs.smart_198_raw, 0.0),
            ("smart_194_raw", latest_obs.smart_194_raw, 45.0),
        ]
        for attr, val, thresh in checks:
            if val is not None and val > thresh:
                label, note = SMART_RULE_DESCRIPTIONS[attr]
                triggered.append({"attribute": attr, "label": label, "observed_value": val, "note": note})

    top_shap = [f.get("feature") for f in (prediction.top_contributing_features_json or [])[:3]]
    top_shap_str = ", ".join(top_shap) if top_shap else "historical SMART telemetry"

    if prediction.risk_category == "HIGH":
        priority = "critical"
        title = f"Prioritize Inspection & Preventive Replacement ({drive.serial_number})"
        action = (
            "Verify RAID/replication health, back up critical workloads, and schedule drive inspection "
            "or preventive replacement within the next maintenance window."
        )
    elif prediction.risk_category == "MEDIUM":
        priority = "moderate"
        title = f"Increase Monitoring Cadence ({drive.serial_number})"
        action = (
            "Monitor increasing error indicators and review historical SMART changes across recent days. "
            "Keep a spare drive staged if error counters trend upward."
        )
    else:
        priority = "routine"
        title = f"Continue Routine Monitoring ({drive.serial_number})"
        action = "No immediate hardware intervention indicated by historical observations; continue standard telemetry collection."

    if triggered:
        obs_summary = "; ".join(f"{t['label']}={t['observed_value']}" for t in triggered[:4])
        rationale = (
            f"Risk score {prediction.risk_score:.1f}/100 ({prediction.risk_category}). "
            f"Observed elevated SMART counters: {obs_summary}. "
            f"Top model SHAP contributors: {top_shap_str}."
        )
    else:
        rationale = (
            f"Risk score {prediction.risk_score:.1f}/100 ({prediction.risk_category}) based on "
            f"historical multivariate SMART pattern ({top_shap_str})."
        )

    return {
        "priority": priority,
        "title": title,
        "action_summary": action,
        "rationale": rationale,
        "triggered_attributes": triggered,
    }


def generate_recommendations_for_predictions(db: Session, predictions: List[Prediction], commit: bool = True, processing_run_id: int | None = None) -> int:
    drive_ids = deduplicate_preserving_order(p.drive_id for p in predictions)
    if not drive_ids:
        return 0
    dataset_id = predictions[0].dataset_id

    drives_map = {
        d.id: d
        for d in fetch_in_batches(db, Drive, Drive.id, drive_ids, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    }

    observation = ProcessingObservation if processing_run_id is not None else SmartObservation
    snapshot = (ProcessingObservation.processing_run_id == processing_run_id
                if processing_run_id is not None else SmartObservation.dataset_id == dataset_id)
    # Fetch latest observation per drive in safe batches
    latest_obs_map: Dict[int, SmartObservation | ProcessingObservation] = {}
    for batch in chunked(drive_ids, batch_size=DEFAULT_SQLITE_BATCH_SIZE):
        subq = (
            db.query(
                observation.drive_id,
                func.max(observation.observed_date).label("max_date"),
            )
            .filter(observation.drive_id.in_(batch), snapshot)
            .group_by(observation.drive_id)
            .subquery()
        )
        rows = (
            db.query(observation)
            .join(
                subq,
                (observation.drive_id == subq.c.drive_id)
                & (observation.observed_date == subq.c.max_date),
            )
            .filter(snapshot)
            .all()
        )
        for obs in rows:
            latest_obs_map[obs.drive_id] = obs

    now_utc = datetime.now(timezone.utc)
    rec_mappings: List[Dict[str, Any]] = []
    for pred in predictions:
        drive = drives_map.get(pred.drive_id)
        if not drive:
            continue

        latest_obs = latest_obs_map.get(drive.id)
        rec_data = build_recommendation_for_drive(drive, pred, latest_obs)

        rec_mappings.append(
            {
                "drive_id": drive.id,
                "prediction_id": pred.id,
                "priority": rec_data["priority"],
                "title": rec_data["title"],
                "action_summary": rec_data["action_summary"],
                "rationale": rec_data["rationale"],
                "triggered_attributes_json": rec_data["triggered_attributes"],
                "status": "open",
                "created_at": now_utc,
            }
        )

    if rec_mappings:
        bulk_insert_in_batches(db, MaintenanceRecommendation, rec_mappings, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    if commit:
        db.commit()
    return len(rec_mappings)
