from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import Dataset, DatasetProcessingRun, ModelVersion, Prediction, TrainingRun, User
from app.db.session import get_db
from app.schemas.ml import ModelVersionResponse, TrainingRunResponse, TrainingStartRequest
from app.ml.fingerprints import PIPELINE_VERSION, payload_digest, training_digest
from app.services.model_artifacts import verified_model_path
from app.services.training_service import start_training_background

router = APIRouter(prefix="/models", tags=["Machine Learning & Models"])


def _serialize_training_run(db: Session, tr: TrainingRun, cache_hit: bool = False) -> TrainingRunResponse:
    lgbm = db.query(ModelVersion).filter(ModelVersion.id == tr.lgbm_model_version_id).first() if tr.lgbm_model_version_id else None
    rf = db.query(ModelVersion).filter(ModelVersion.id == tr.rf_model_version_id).first() if tr.rf_model_version_id else None
    return TrainingRunResponse(
        id=tr.id,
        dataset_id=tr.dataset_id,
        processing_run_id=tr.processing_run_id,
        status=tr.status,
        progress_pct=tr.progress_pct,
        current_stage=tr.current_stage,
        config_json=tr.config_json or {},
        lgbm_model_version_id=tr.lgbm_model_version_id,
        rf_model_version_id=tr.rf_model_version_id,
        recommended_algorithm=tr.recommended_algorithm,
        comparison_summary_json=tr.comparison_summary_json or {},
        error_message=tr.error_message,
        diagnostics=tr.diagnostics_json or [],
        cache_hit=cache_hit,
        started_at=tr.started_at,
        completed_at=tr.completed_at,
        lgbm_model=ModelVersionResponse.model_validate(lgbm) if lgbm else None,
        rf_model=ModelVersionResponse.model_validate(rf) if rf else None,
    )


@router.post("/train", response_model=TrainingRunResponse, status_code=status.HTTP_202_ACCEPTED)
def start_training(
    payload: TrainingStartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == payload.dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    proc_run = (
        db.query(DatasetProcessingRun)
        .filter(
            DatasetProcessingRun.dataset_id == ds.id,
            DatasetProcessingRun.status == "completed",
        )
        .order_by(DatasetProcessingRun.completed_at.desc())
        .first()
    )
    if not proc_run:
        raise HTTPException(
            status_code=400,
            detail="Dataset must be successfully preprocessed before model training.",
        )

    configuration = payload.model_dump(exclude={"force_retrain", "dataset_id"})
    dataset_hash = (proc_run.report_json or {}).get("dataset_fingerprint")
    if not dataset_hash:
        # Only new processing runs know the exact dataset identity and censoring policy they used.
        if not (proc_run.report_json or {}).get("observation_snapshot_version") or not ds.canonical_fingerprint:
            raise HTTPException(status_code=409, detail=(
                "Preprocess this dataset again before training so SentryAI can generate corrected failure labels."
            ))
        dataset_hash = ds.canonical_fingerprint
    digest = training_digest(
        dataset_hash, configuration, (proc_run.report_json or {}).get("preprocessing_config", {}),
        proc_run.selected_features_json,
    )
    dataset_id, processing_run_id, user_id = ds.id, proc_run.id, current_user.id
    key = payload_digest([dataset_id, digest])
    # Serialize the cache decision and queue insertion with the worker's completion transaction.
    db.rollback()
    dataset = db.query(Dataset.id).filter_by(id=dataset_id)
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        dataset = dataset.with_for_update()
    if dataset.first() is None:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    active = db.query(TrainingRun).filter_by(active_key=key).first()
    if active:
        db.commit()
        return _serialize_training_run(db, active)
    if not payload.force_retrain:
        cached = (
            db.query(TrainingRun).filter_by(dataset_id=dataset_id, config_fingerprint=digest, status="completed")
            .order_by(TrainingRun.id.desc()).first()
        )
        if cached:
            db.commit()
            try:
                models = [db.get(ModelVersion, model_id) for model_id in (
                    cached.lgbm_model_version_id, cached.rf_model_version_id
                ) if model_id is not None]
                if len(models) != 2 or any(model is None or not model.metrics_json for model in models):
                    raise ValueError("Saved evaluation results are incomplete.")
                for model in models:
                    verified_model_path(model)
                    if configuration["run_predictions_after"]:
                        recorded = (cached.comparison_summary_json.get("prediction_results") or {}).get(model.algorithm)
                        count = db.query(Prediction.id).filter_by(
                            dataset_id=dataset_id, model_version_id=model.id, is_latest=True
                        ).count()
                        if recorded is None or count != recorded["predictions_created"]:
                            raise ValueError("Saved drive predictions are incomplete.")
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=409, detail={
                    "code": "CACHE_ARTIFACT_INVALID", "message": str(exc) if isinstance(exc, ValueError) else
                    "A saved model artifact cannot be read.", "stage": "cache validation",
                    "dataset_id": dataset_id, "training_run_id": cached.id,
                    "suggested_action": "Use Force retrain to regenerate models and predictions.",
                    "timestamp": cached.completed_at.isoformat(),
                }) from exc
            return _serialize_training_run(db, cached, cache_hit=True)

    tr = TrainingRun(
        dataset_id=dataset_id,
        processing_run_id=processing_run_id,
        status="queued",
        progress_pct=0,
        current_stage="Queued for model training",
        config_json={**configuration, "pipeline_version": PIPELINE_VERSION},
        config_fingerprint=digest,
        active_key=key,
        started_by=user_id,
    )
    db.add(tr)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        active = db.query(TrainingRun).filter_by(active_key=key).first()
        if active is None:
            raise
        return _serialize_training_run(db, active)
    db.refresh(tr)

    start_training_background(tr.id, user_id)
    return _serialize_training_run(db, tr)


@router.get("/training-runs", response_model=List[TrainingRunResponse])
def list_training_runs(
    dataset_id: int | None = None,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(TrainingRun)
    if dataset_id is not None:
        query = query.filter_by(dataset_id=dataset_id)
    runs = query.order_by(TrainingRun.id.desc()).limit(100).all()
    return [_serialize_training_run(db, r) for r in runs]


@router.get("/training-runs/{run_id}", response_model=TrainingRunResponse)
def get_training_run(
    run_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tr = db.query(TrainingRun).filter(TrainingRun.id == run_id).first()
    if not tr:
        raise HTTPException(status_code=404, detail="Training run not found.")
    return _serialize_training_run(db, tr)


@router.get("/versions", response_model=List[ModelVersionResponse])
def list_model_versions(
    dataset_id: int | None = None,
    training_run_id: int | None = None,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(ModelVersion)
    if dataset_id is not None:
        run = db.get(TrainingRun, training_run_id) if training_run_id is not None else (
            db.query(TrainingRun).filter_by(dataset_id=dataset_id).order_by(TrainingRun.id.desc()).first()
        )
        if not run or run.dataset_id != dataset_id or run.status not in {"completed", "partially_failed"}:
            return []
        query = query.filter(ModelVersion.dataset_id == dataset_id, ModelVersion.id.in_([
            run.lgbm_model_version_id, run.rf_model_version_id
        ]))
    return query.order_by(ModelVersion.created_at.desc()).all()


@router.post("/versions/{model_id}/activate", response_model=ModelVersionResponse)
def activate_model_version(
    model_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    mv = db.query(ModelVersion).filter(ModelVersion.id == model_id).first()
    if not mv:
        raise HTTPException(status_code=404, detail="Model version not found.")
    try:
        verified_model_path(mv)
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="The saved model is unavailable. Retrain its dataset.")
    if mv.status != "trained" or mv.dataset_id is None:
        raise HTTPException(status_code=400, detail="Cannot activate a failed or missing model artifact.")

    db.query(ModelVersion).filter_by(dataset_id=mv.dataset_id).update({"is_active": False})
    mv.is_active = True
    db.commit()
    db.refresh(mv)
    return mv


@router.post("/import")
def import_external_model(_current_user: User = Depends(get_current_user)):
    raise HTTPException(
        status_code=415,
        detail="External serialized models are unsupported. Upload telemetry and train a model inside SentryAI.",
    )
