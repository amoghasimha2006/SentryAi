from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.result_scope import ResultScope, get_result_scope
from app.db.models import Alert, Prediction, User
from app.db.session import get_db
from app.schemas.alert import AlertResolveRequest, AlertResponse

router = APIRouter(prefix="/alerts", tags=["Alerts"])


@router.get("", response_model=List[AlertResponse])
def list_alerts(
    status_filter: Optional[str] = Query(default=None),
    risk_category: Optional[str] = Query(default=None),
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Alert)
    if scope.dataset:
        q = scope.predictions(q.join(Prediction, Alert.prediction_id == Prediction.id))
    if status_filter in {"active", "acknowledged", "resolved"}:
        q = q.filter(Alert.status == status_filter)
    if risk_category in {"LOW", "MEDIUM", "HIGH"}:
        q = q.filter(Alert.risk_category == risk_category)
    return q.order_by(Alert.generated_at.desc()).limit(200).all()


@router.patch("/{alert_id}", response_model=AlertResponse)
def update_alert_status(
    alert_id: int,
    payload: AlertResolveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")

    alert.status = payload.status
    alert.resolution_note = payload.resolution_note
    if payload.status == "resolved":
        alert.resolved_at = datetime.now(timezone.utc)
        alert.resolved_by = current_user.id
    elif payload.status == "active":
        alert.resolved_at = None
        alert.resolved_by = None

    db.commit()
    db.refresh(alert)
    return alert
