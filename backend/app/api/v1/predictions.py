from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.result_scope import ResultScope, get_result_scope
from app.db.models import Drive, ModelVersion, Prediction, User
from app.db.session import get_db
from app.services.prediction_service import run_predictions_for_dataset

router = APIRouter(prefix="/predictions", tags=["Predictions"])


@router.post("/run/{dataset_id}")
def trigger_batch_predictions(
    dataset_id: int,
    model_version_id: Optional[int] = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if model_version_id:
        mv = db.query(ModelVersion).filter_by(id=model_version_id, dataset_id=dataset_id).first()
    else:
        mv = get_result_scope(dataset_id=dataset_id, db=db).model

    if not mv:
        raise HTTPException(
            status_code=400,
            detail="No active trained model found. Train and activate a model first.",
        )

    try:
        summary = run_predictions_for_dataset(db, dataset_id=dataset_id, model_version=mv)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "model_version_id": mv.id,
        "model_name": mv.name,
        **summary,
    }


@router.get("")
def list_predictions(
    risk_category: Optional[str] = Query(default=None),
    latest_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = scope.predictions(
        db.query(Prediction, Drive, ModelVersion.artifact_checksum)
        .join(Drive, Prediction.drive_id == Drive.id)
        .join(ModelVersion, Prediction.model_version_id == ModelVersion.id)
    )
    if latest_only:
        q = q.filter(Prediction.is_latest == True)  # noqa: E712
    if risk_category in {"LOW", "MEDIUM", "HIGH"}:
        q = q.filter(Prediction.risk_category == risk_category)

    rows = q.order_by(Prediction.risk_score.desc()).limit(limit).all()
    return [
        {
            "id": p.id,
            "drive_id": d.id,
            "serial_number": d.serial_number,
            "model": (p.observation_metadata_json or {}).get("model", "Unknown model") if scope.dataset else d.model,
            "capacity_bytes": (p.observation_metadata_json or {}).get("capacity_bytes") if scope.dataset else d.capacity_bytes,
            "prediction_date": p.prediction_date,
            "failure_probability": p.failure_probability,
            "risk_score": p.risk_score,
            "risk_category": p.risk_category,
            "prediction_horizon_days": p.prediction_horizon_days,
            "top_contributing_features": p.top_contributing_features_json if checksum else [],
            "explanation_text": p.explanation_text if checksum else "Historical model score. SHAP is unavailable for this archived version.",
            "model_version_id": p.model_version_id,
            "dataset_id": p.dataset_id,
            "training_run_id": scope.run.id if scope.run else None,
            "created_at": p.created_at,
        }
        for p, d, checksum in rows
    ]
