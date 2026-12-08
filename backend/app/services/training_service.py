from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
import threading

import pandas as pd

from app.core.config import get_settings
from app.db.models import DatasetProcessingRun, ModelVersion, TrainingRun
from app.db.session import SessionLocal
from app.ml.training import load_training_dataframe_from_parquet, train_and_evaluate_models
from app.services.prediction_service import run_predictions_for_dataset

logger = logging.getLogger(__name__)


def execute_training_sync(training_run_id: int, user_id: int | None) -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        tr = db.query(TrainingRun).filter(TrainingRun.id == training_run_id).first()
        if not tr:
            return

        tr.status = "running"
        tr.progress_pct = 5
        tr.current_stage = "Loading preprocessed dataset"
        db.commit()

        proc_run = (
            db.query(DatasetProcessingRun)
            .filter(
                DatasetProcessingRun.dataset_id == tr.dataset_id,
                DatasetProcessingRun.status == "completed",
            )
            .order_by(DatasetProcessingRun.completed_at.desc())
            .first()
        )
        if not proc_run or not proc_run.processed_file_path or not Path(proc_run.processed_file_path).exists():
            raise ValueError("No completed preprocessing run found for this dataset. Run preprocessing first.")

        tr.processing_run_id = proc_run.id
        tr.current_stage = "Streaming failure-preserving training sample from Parquet"
        tr.progress_pct = 8
        db.commit()

        cfg = tr.config_json or {}
        max_rows = cfg.get("max_training_rows", 500_000)
        df, sampling_summary = load_training_dataframe_from_parquet(
            parquet_path=proc_run.processed_file_path,
            selected_features=list(proc_run.selected_features_json),
            max_training_rows=max_rows,
        )

        def _cb(pct: int, stage: str) -> None:
            tr.progress_pct = min(92, pct)
            tr.current_stage = stage
            db.commit()

        outcome = train_and_evaluate_models(
            df=df,
            selected_features=list(proc_run.selected_features_json),
            artifacts_dir=settings.ARTIFACTS_DIR,
            prediction_horizon_days=int(cfg.get("prediction_horizon_days", 14)),
            validation_split_ratio=float(cfg.get("validation_split_ratio", 0.2)),
            lgbm_n_estimators=int(cfg.get("lgbm_n_estimators", 200)),
            rf_n_estimators=int(cfg.get("rf_n_estimators", 150)),
            progress_callback=_cb,
        )
        del df
        outcome["comparison_summary"]["sampling_summary"] = sampling_summary

        lgbm_res = outcome["lightgbm"]
        rf_res = outcome["random_forest"]
        recommended = outcome["recommended_algorithm"]
        auto_activate = bool(cfg.get("auto_activate_best", True))

        lgbm_mv = ModelVersion(
            name=f"LightGBM ({lgbm_res.version_tag})",
            algorithm="lightgbm",
            version_tag=lgbm_res.version_tag,
            dataset_id=tr.dataset_id,
            processing_run_id=proc_run.id,
            artifact_path=lgbm_res.artifact_path,
            metadata_path=lgbm_res.metadata_path,
            is_active=False,
            status="trained",
            selected_features_json=lgbm_res.selected_features,
            feature_importance_json=lgbm_res.feature_importance[:30],
            global_shap_json=lgbm_res.global_shap[:30],
            metrics_json=lgbm_res.metrics,
            validation_strategy=lgbm_res.validation_strategy,
            prediction_horizon_days=lgbm_res.prediction_horizon_days,
            created_by=user_id,
        )
        rf_mv = ModelVersion(
            name=f"Random Forest ({rf_res.version_tag})",
            algorithm="random_forest",
            version_tag=rf_res.version_tag,
            dataset_id=tr.dataset_id,
            processing_run_id=proc_run.id,
            artifact_path=rf_res.artifact_path,
            metadata_path=rf_res.metadata_path,
            is_active=False,
            status="trained",
            selected_features_json=rf_res.selected_features,
            feature_importance_json=rf_res.feature_importance[:30],
            global_shap_json=rf_res.global_shap[:30],
            metrics_json=rf_res.metrics,
            validation_strategy=rf_res.validation_strategy,
            prediction_horizon_days=rf_res.prediction_horizon_days,
            created_by=user_id,
        )
        db.add(lgbm_mv)
        db.add(rf_mv)
        db.commit()
        db.refresh(lgbm_mv)
        db.refresh(rf_mv)

        # Only activate AFTER both models succeeded and artifacts exist (never overwrite active model on failure)
        active_mv = lgbm_mv if recommended == "lightgbm" else rf_mv
        if auto_activate:
            db.query(ModelVersion).update({"is_active": False}, synchronize_session=False)
            active_mv.is_active = True
            db.commit()

        if cfg.get("run_predictions_after", True):
            tr.progress_pct = 94
            tr.current_stage = "Generating drive failure risk predictions"
            db.commit()
            target_mv = active_mv if auto_activate else (db.query(ModelVersion).filter(ModelVersion.is_active == True).first() or active_mv)  # noqa: E712

            def _pred_cb(pct: int, stage: str) -> None:
                tr.progress_pct = pct
                tr.current_stage = stage
                db.commit()

            run_predictions_for_dataset(db, tr.dataset_id, target_mv, progress_callback=_pred_cb)

        tr.lgbm_model_version_id = lgbm_mv.id
        tr.rf_model_version_id = rf_mv.id
        tr.recommended_algorithm = recommended
        tr.comparison_summary_json = outcome["comparison_summary"]
        tr.status = "completed"
        tr.progress_pct = 100
        tr.current_stage = "Training completed"
        tr.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        logger.exception("Training run %s failed", training_run_id)
        db.rollback()
        tr = db.query(TrainingRun).filter(TrainingRun.id == training_run_id).first()
        if tr:
            tr.status = "failed"
            tr.error_message = str(exc)
            tr.current_stage = "Failed"
            tr.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


def start_training_background(training_run_id: int, user_id: int | None) -> None:
    t = threading.Thread(
        target=execute_training_sync,
        args=(training_run_id, user_id),
        daemon=True,
    )
    t.start()
