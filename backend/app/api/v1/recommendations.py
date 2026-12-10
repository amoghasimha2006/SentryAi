from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.result_scope import ResultScope, get_result_scope
from app.db.models import Drive, MaintenanceRecommendation, Prediction, User
from app.db.session import get_db
from app.schemas.alert import RecommendationResponse, RecommendationStatusRequest

router = APIRouter(prefix="/recommendations", tags=["Maintenance Recommendations"])


@router.get("", response_model=List[RecommendationResponse])
def list_recommendations(
    priority: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None),
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = (
        db.query(MaintenanceRecommendation, Drive, Prediction)
        .join(Drive, MaintenanceRecommendation.drive_id == Drive.id)
        .outerjoin(Prediction, MaintenanceRecommendation.prediction_id == Prediction.id)
    )
    q = scope.predictions(q)
    if priority in {"critical", "high", "moderate", "routine"}:
        q = q.filter(MaintenanceRecommendation.priority == priority)
    if status_filter in {"open", "in_progress", "completed", "dismissed"}:
        q = q.filter(MaintenanceRecommendation.status == status_filter)
    else:
        q = q.filter(MaintenanceRecommendation.status != "dismissed")

    rows = q.order_by(MaintenanceRecommendation.created_at.desc()).limit(200).all()
    results: List[RecommendationResponse] = []
    for rec, drive, pred in rows:
        results.append(
            RecommendationResponse(
                id=rec.id,
                drive_id=rec.drive_id,
                serial_number=drive.serial_number,
                drive_model=(pred.observation_metadata_json or {}).get("model", "Unknown model") if scope.dataset and pred else drive.model,
                risk_score=pred.risk_score if pred else None,
                prediction_id=rec.prediction_id,
                priority=rec.priority,
                title=rec.title,
                action_summary=rec.action_summary,
                rationale=rec.rationale,
                triggered_attributes_json=rec.triggered_attributes_json or [],
                status=rec.status,
                created_at=rec.created_at,
                updated_at=rec.updated_at,
            )
        )
    return results


@router.patch("/{rec_id}")
def update_recommendation_status(
    rec_id: int,
    payload: RecommendationStatusRequest,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(MaintenanceRecommendation).filter(MaintenanceRecommendation.id == rec_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    rec.status = payload.status
    db.commit()
    db.refresh(rec)
    return {"id": rec.id, "status": rec.status}
