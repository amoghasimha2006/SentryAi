from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import Alert, Drive, MaintenanceRecommendation, Prediction, SmartObservation, User
from app.db.session import get_db
from app.schemas.drive import (
    DriveDetailResponse,
    DriveListResponse,
    DriveSummaryResponse,
    PredictionResponse,
    SmartObservationResponse,
)

router = APIRouter(prefix="/drives", tags=["HDD Monitoring"])


def _build_drive_summary(db: Session, drive: Drive, pred: Optional[Prediction], rec: Optional[MaintenanceRecommendation]) -> DriveSummaryResponse:
    return DriveSummaryResponse(
        id=drive.id,
        serial_number=drive.serial_number,
        model=drive.model,
        capacity_bytes=drive.capacity_bytes,
        datacenter=drive.datacenter,
        cluster_id=drive.cluster_id,
        pod_id=drive.pod_id,
        pod_slot_num=drive.pod_slot_num,
        first_observed_date=drive.first_observed_date,
        last_observed_date=drive.last_observed_date,
        observed_failure=drive.observed_failure,
        failure_date=drive.failure_date,
        risk_score=pred.risk_score if pred else None,
        failure_probability=pred.failure_probability if pred else None,
        risk_category=pred.risk_category if pred else None,
        prediction_horizon_days=pred.prediction_horizon_days if pred else None,
        top_contributing_features=pred.top_contributing_features_json[:4] if pred else [],
        recommended_action=rec.action_summary if rec else None,
    )


@router.get("", response_model=DriveListResponse)
def list_drives(
    search: Optional[str] = Query(default=None),
    risk_category: Optional[str] = Query(default=None),
    model_filter: Optional[str] = Query(default=None),
    observed_failure: Optional[bool] = Query(default=None),
    sort_by: str = Query(default="risk_score"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=5, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Drive)

    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(Drive.serial_number.ilike(pattern), Drive.model.ilike(pattern)))
    if model_filter:
        query = query.filter(Drive.model == model_filter)
    if observed_failure is not None:
        query = query.filter(Drive.observed_failure == observed_failure)

    # If filtering or sorting by latest prediction fields, join latest predictions
    latest_preds_subq = (
        db.query(Prediction)
        .filter(Prediction.is_latest == True)  # noqa: E712
        .subquery()
    )

    joined = query.outerjoin(latest_preds_subq, Drive.id == latest_preds_subq.c.drive_id)
    if risk_category and risk_category in {"LOW", "MEDIUM", "HIGH"}:
        joined = joined.filter(latest_preds_subq.c.risk_category == risk_category)

    total = joined.count()

    order_fn = desc if sort_order == "desc" else asc
    if sort_by == "risk_score":
        joined = joined.order_by(order_fn(latest_preds_subq.c.risk_score), Drive.serial_number.asc())
    elif sort_by == "last_observed_date":
        joined = joined.order_by(order_fn(Drive.last_observed_date), Drive.serial_number.asc())
    elif sort_by == "model":
        joined = joined.order_by(order_fn(Drive.model), Drive.serial_number.asc())
    else:
        joined = joined.order_by(order_fn(Drive.serial_number))

    drives = joined.offset((page - 1) * page_size).limit(page_size).all()
    drive_ids = [d.id for d in drives]

    preds_map = {}
    recs_map = {}
    if drive_ids:
        for p in (
            db.query(Prediction)
            .filter(Prediction.drive_id.in_(drive_ids), Prediction.is_latest == True)  # noqa: E712
            .all()
        ):
            preds_map[p.drive_id] = p
        for r in (
            db.query(MaintenanceRecommendation)
            .filter(MaintenanceRecommendation.drive_id.in_(drive_ids), MaintenanceRecommendation.status == "open")
            .all()
        ):
            recs_map[r.drive_id] = r

    items = [_build_drive_summary(db, d, preds_map.get(d.id), recs_map.get(d.id)) for d in drives]
    return DriveListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/models-list")
def list_unique_drive_models(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.query(Drive.model).distinct().order_by(Drive.model.asc()).all()
    return [r[0] for r in rows]


@router.get("/{serial_number}", response_model=DriveDetailResponse)
def get_drive_detail(
    serial_number: str,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    drive = db.query(Drive).filter(Drive.serial_number == serial_number).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")

    latest_pred = (
        db.query(Prediction)
        .filter(Prediction.drive_id == drive.id, Prediction.is_latest == True)  # noqa: E712
        .order_by(Prediction.created_at.desc())
        .first()
    )
    observations = (
        db.query(SmartObservation)
        .filter(SmartObservation.drive_id == drive.id)
        .order_by(SmartObservation.observed_date.asc())
        .all()
    )
    recs = (
        db.query(MaintenanceRecommendation)
        .filter(MaintenanceRecommendation.drive_id == drive.id)
        .order_by(MaintenanceRecommendation.created_at.desc())
        .limit(10)
        .all()
    )
    alerts = (
        db.query(Alert)
        .filter(Alert.drive_id == drive.id)
        .order_by(Alert.generated_at.desc())
        .limit(10)
        .all()
    )

    latest_rec = recs[0] if recs else None
    summary = _build_drive_summary(db, drive, latest_pred, latest_rec)

    horizon = latest_pred.prediction_horizon_days if latest_pred else 14
    limitations_note = (
        f"Risk estimates are computed from historical Backblaze-format SMART observations using a {horizon}-day "
        "lookahead training target. SentryAI does not monitor live physical hardware unless hardware telemetry "
        "ingestion is connected, and a predicted probability is not a guaranteed failure."
    )

    return DriveDetailResponse(
        drive=summary,
        latest_prediction=PredictionResponse.model_validate(latest_pred) if latest_pred else None,
        observations=[SmartObservationResponse.model_validate(o) for o in observations],
        recommendations=[
            {
                "id": r.id,
                "priority": r.priority,
                "title": r.title,
                "action_summary": r.action_summary,
                "rationale": r.rationale,
                "triggered_attributes": r.triggered_attributes_json,
                "status": r.status,
                "created_at": r.created_at,
            }
            for r in recs
        ],
        alerts=[
            {
                "id": a.id,
                "risk_score": a.risk_score,
                "risk_category": a.risk_category,
                "recommended_action": a.recommended_action,
                "status": a.status,
                "is_demo": a.is_demo,
                "generated_at": a.generated_at,
            }
            for a in alerts
        ],
        limitations_note=limitations_note,
    )
