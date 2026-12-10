from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
import threading

from app.core.config import get_settings
from app.db.models import DatasetProcessingRun, ModelVersion, TrainingRun
from app.db.session import SessionLocal
from app.ml.fingerprints import file_digest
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

        proc_run = db.get(DatasetProcessingRun, tr.processing_run_id)
        if (
            not proc_run or proc_run.dataset_id != tr.dataset_id or proc_run.status != "completed"
            or not proc_run.processed_file_path or not Path(proc_run.processed_file_path).is_file()
        ):
            raise ValueError("Run preprocessing to prepare a readable dataset before training.")

        tr.current_stage = "Creating grouped training and validation sets"
        tr.progress_pct = 8
        db.commit()

        cfg = tr.config_json or {}
        horizon = int(cfg.get("prediction_horizon_days", 14))
        split_ratio = float(cfg.get("validation_split_ratio", 0.2))
        df, sampling_summary = load_training_dataframe_from_parquet(
            parquet_path=proc_run.processed_file_path,
            selected_features=list(proc_run.selected_features_json),
            max_training_rows=cfg.get("max_training_rows", 500_000),
            prediction_horizon_days=horizon,
            validation_split_ratio=split_ratio,
        )

        def _cb(pct: int, stage: str) -> None:
            tr.progress_pct = pct
            tr.current_stage = stage
            db.commit()

        outcome = train_and_evaluate_models(
            df=df,
            selected_features=list(proc_run.selected_features_json),
            artifacts_dir=settings.ARTIFACTS_DIR,
            prediction_horizon_days=horizon,
            validation_split_ratio=split_ratio,
            lgbm_n_estimators=int(cfg.get("lgbm_n_estimators", 200)),
            rf_n_estimators=int(cfg.get("rf_n_estimators", 150)),
            progress_callback=_cb,
            missing_threshold=(proc_run.report_json.get("preprocessing_config") or {}).get("missing_threshold", 0.60),
        )
        del df
        _cb(92, "Generating scoped drive predictions and saving results")
        now = datetime.now(timezone.utc)
        diagnostics = [
            {**error, "dataset_id": tr.dataset_id, "training_run_id": tr.id, "timestamp": now.isoformat()}
            for error in outcome["errors"]
        ]
        versions = {}
        for algorithm in ("lightgbm", "random_forest"):
            result = outcome.get(algorithm)
            if result is None:
                continue
            version = ModelVersion(
                name=f"{result.display_name} ({result.version_tag})", algorithm=algorithm,
                version_tag=result.version_tag, dataset_id=tr.dataset_id, processing_run_id=proc_run.id,
                artifact_path=result.artifact_path, artifact_checksum=file_digest(result.artifact_path),
                metadata_path=result.metadata_path, is_active=False, status="trained",
                selected_features_json=result.selected_features, metrics_json=result.metrics,
                feature_importance_json=result.feature_importance[:30], global_shap_json=result.global_shap[:30],
                validation_strategy=result.validation_strategy, prediction_horizon_days=horizon, created_by=user_id,
            )
            db.add(version)
            db.flush()
            versions[algorithm] = version

        recommended = outcome["recommended_algorithm"]
        prediction_results = {}
        if cfg.get("run_predictions_after", True):
            for version in versions.values():
                try:
                    with db.begin_nested():
                        prediction_results[version.algorithm] = run_predictions_for_dataset(
                            db, tr.dataset_id, version, commit=False
                        )
                except Exception:
                    logger.exception("Predictions unavailable for run %s model %s", tr.id, version.id)
                    diagnostics.append({
                        "code": "MODEL_PREDICTION_FAILED", "stage": "prediction", "algorithm": version.algorithm,
                        "model_id": version.id, "dataset_id": tr.dataset_id, "training_run_id": tr.id,
                        "timestamp": now.isoformat(),
                        "message": f"Drive predictions are unavailable for {version.algorithm.replace('_', ' ')}. Evaluation results are saved.",
                        "suggested_action": "Select this model in Predictions and try scoring again.",
                    })

        if recommended and cfg.get("auto_activate_best", True):
            db.query(ModelVersion).filter_by(dataset_id=tr.dataset_id).update({"is_active": False})
            versions[recommended].is_active = True

        for algorithm, field in (("lightgbm", "lgbm_model_version_id"), ("random_forest", "rf_model_version_id")):
            if algorithm in versions:
                setattr(tr, field, versions[algorithm].id)
        tr.recommended_algorithm = recommended
        tr.comparison_summary_json = {
            **outcome["comparison_summary"], "sampling_summary": sampling_summary, "prediction_results": prediction_results,
        }
        tr.diagnostics_json = diagnostics
        tr.status = {0: "failed", 1: "partially_failed", 2: "completed"}[len(versions)]
        tr.error_message = next((error["message"] for error in diagnostics if error["stage"] != "explanation"), None)
        if versions and tr.error_message:
            tr.status = "partially_failed"
        tr.progress_pct = 100 if versions else tr.progress_pct
        tr.current_stage = {"completed": "Completed", "partially_failed": "Partially failed", "failed": "Failed"}[tr.status]
        tr.active_key = None
        tr.completed_at = now
        db.commit()
    except Exception as exc:
        logger.exception("Training run %s failed", training_run_id)
        db.rollback()
        tr = db.query(TrainingRun).filter(TrainingRun.id == training_run_id).first()
        if tr:
            stage = tr.current_stage or "training"
            action = "Retry and inspect backend logs if the problem persists."
            if isinstance(exc, MemoryError):
                code, message = "MEMORY_LIMIT", str(exc)
                action = "Use a smaller dataset or lower the training row limit."
            elif isinstance(exc, ValueError) and str(exc).startswith((
                "No positive", "No negative", "Grouped validation", "No varying", "Run preprocessing",
                "Reprocess", "Increase the training", "Preprocessed dataset",
            )):
                code, message = "TRAINING_INPUT_INVALID", str(exc)
                action = "Correct the dataset or processing settings and start a new run."
            else:
                code, message = "TRAINING_STAGE_FAILED", f"The run could not finish this stage: {stage}."
            tr.status = "failed"
            tr.error_message = message
            tr.current_stage = "Failed"
            tr.completed_at = datetime.now(timezone.utc)
            tr.active_key = None
            tr.diagnostics_json = [{
                "code": code, "message": message, "stage": stage, "suggested_action": action,
                "dataset_id": tr.dataset_id, "training_run_id": tr.id, "timestamp": tr.completed_at.isoformat(),
            }]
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
