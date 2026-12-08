from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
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
        mv = db.query(ModelVersion).filter(ModelVersion.id == model_version_id).first()
    else:
        mv = db.query(ModelVersion).filter(ModelVersion.is_active == True).first()  # noqa: E712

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
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Prediction, Drive).join(Drive, Prediction.drive_id == Drive.id)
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
            "model": d.model,
            "capacity_bytes": d.capacity_bytes,
            "prediction_date": p.prediction_date,
            "failure_probability": p.failure_probability,
            "risk_score": p.risk_score,
            "risk_category": p.risk_category,
            "prediction_horizon_days": p.prediction_horizon_days,
            "top_contributing_features": p.top_contributing_features_json,
            "explanation_text": p.explanation_text,
            "model_version_id": p.model_version_id,
            "created_at": p.created_at,
        }
        for p, d in rows
    ]
