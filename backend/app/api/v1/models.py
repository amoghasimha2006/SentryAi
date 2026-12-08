from __future__ import annotations

from pathlib import Path
from typing import List
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
import joblib
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.models import Dataset, DatasetProcessingRun, ModelVersion, TrainingRun, User
from app.db.session import get_db
from app.schemas.ml import ModelVersionResponse, TrainingRunResponse, TrainingStartRequest
from app.services.training_service import start_training_background

router = APIRouter(prefix="/models", tags=["Machine Learning & Models"])


def _serialize_training_run(db: Session, tr: TrainingRun) -> TrainingRunResponse:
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

    existing_active = (
        db.query(TrainingRun)
        .filter(
            TrainingRun.dataset_id == ds.id,
            TrainingRun.status.in_(["queued", "running"]),
        )
        .first()
    )
    if existing_active:
        raise HTTPException(
            status_code=409,
            detail=f"A training run (#{existing_active.id}) is already in progress for this dataset.",
        )

    tr = TrainingRun(
        dataset_id=ds.id,
        processing_run_id=proc_run.id,
        status="queued",
        progress_pct=0,
        current_stage="Queued for model training",
        config_json=payload.model_dump(),
        started_by=current_user.id,
    )
    db.add(tr)
    db.commit()
    db.refresh(tr)

    start_training_background(tr.id, current_user.id)
    return _serialize_training_run(db, tr)


@router.get("/training-runs", response_model=List[TrainingRunResponse])
def list_training_runs(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    runs = db.query(TrainingRun).order_by(TrainingRun.started_at.desc()).limit(30).all()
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
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return db.query(ModelVersion).order_by(ModelVersion.created_at.desc()).all()


@router.post("/versions/{model_id}/activate", response_model=ModelVersionResponse)
def activate_model_version(
    model_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    mv = db.query(ModelVersion).filter(ModelVersion.id == model_id).first()
    if not mv:
        raise HTTPException(status_code=404, detail="Model version not found.")
    if mv.status != "trained" or not Path(mv.artifact_path).exists():
        raise HTTPException(status_code=400, detail="Cannot activate a failed or missing model artifact.")

    db.query(ModelVersion).update({"is_active": False}, synchronize_session=False)
    mv.is_active = True
    db.commit()
    db.refresh(mv)
    return mv


@router.post("/import", response_model=ModelVersionResponse, status_code=status.HTTP_201_CREATED)
async def import_external_model(
    file: UploadFile = File(...),
    activate: bool = True,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Import a trained .joblib model bundle (e.g., from optional Google Colab workflow)."""
    if not (file.filename or "").lower().endswith(".joblib"):
        raise HTTPException(status_code=400, detail="Only .joblib model bundles are supported.")

    settings = get_settings()
    out_dir = Path(settings.ARTIFACTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"imported_{uuid4().hex[:8]}_{Path(file.filename).name}"

    content = await file.read()
    dest.write_bytes(content)

    try:
        bundle = joblib.load(dest)
        if "pipeline" not in bundle or "selected_features" not in bundle:
            raise ValueError("Missing required keys ('pipeline', 'selected_features') in model bundle.")
    except Exception as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Invalid model bundle: {exc}")

    algo = str(bundle.get("algorithm", "lightgbm"))
    vtag = f"{algo}_imported_{uuid4().hex[:6]}"
    if activate:
        db.query(ModelVersion).update({"is_active": False}, synchronize_session=False)

    mv = ModelVersion(
        name=f"Imported {algo.upper()} ({vtag})",
        algorithm=algo,
        version_tag=vtag,
        artifact_path=str(dest),
        is_active=activate,
        status="trained",
        selected_features_json=list(bundle.get("selected_features", [])),
        feature_importance_json=list(bundle.get("feature_importance", [])),
        global_shap_json=list(bundle.get("global_shap", [])),
        metrics_json=dict(bundle.get("metrics", {})),
        validation_strategy=str(bundle.get("validation_strategy", "Imported external training bundle")),
        prediction_horizon_days=int(bundle.get("prediction_horizon_days", 14)),
        created_by=current_user.id,
    )
    db.add(mv)
    db.commit()
    db.refresh(mv)
    return mv
