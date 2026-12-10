from __future__ import annotations

from pathlib import Path
import logging
from typing import Optional

import pyarrow.dataset as arrow_dataset

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_current_user
from app.api.result_scope import ResultScope, get_result_scope
from app.db.models import Alert, Drive, MaintenanceRecommendation, Prediction, ProcessingObservation, SmartObservation, User
from app.db.session import get_db
from app.ml.predictor import score_latest_drive_observations
from app.schemas.drive import (
    DriveDetailResponse,
    DriveListResponse,
    DriveSummaryResponse,
    PredictionResponse,
    SmartObservationResponse,
)
from app.services.model_artifacts import verified_model_path

router = APIRouter(prefix="/drives", tags=["HDD Monitoring"])
logger = logging.getLogger(__name__)


def _build_drive_summary(
    drive: Drive, pred: Optional[Prediction], rec: Optional[MaintenanceRecommendation],
    observations: list[SmartObservation | ProcessingObservation] | None = None,
) -> DriveSummaryResponse:
    metadata = {key: getattr(drive, key) for key in (
        "model", "capacity_bytes", "datacenter", "cluster_id", "pod_id", "pod_slot_num",
        "first_observed_date", "last_observed_date", "observed_failure", "failure_date",
    )}
    if observations is not None:
        latest = max(observations, key=lambda obs: obs.observed_date)
        failures = [obs.observed_date for obs in observations if obs.failure]
        metadata.update({
            "model": "Unknown model", "capacity_bytes": None, "datacenter": None,
            "cluster_id": None, "pod_id": None, "pod_slot_num": None,
            **(latest.drive_metadata_json or {}),
            "first_observed_date": min(obs.observed_date for obs in observations),
            "last_observed_date": latest.observed_date,
            "observed_failure": bool(failures),
            "failure_date": min(failures) if failures else None,
        })
    return DriveSummaryResponse(
        id=drive.id,
        serial_number=drive.serial_number,
        **metadata,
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
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Drive)
    observation = scope.observation_type
    model_column = Drive.model
    date_column = Drive.last_observed_date
    failure_column = Drive.observed_failure
    if scope.dataset:
        inventory = db.query(
            observation.drive_id,
            func.max(observation.observed_date).label("last_date"),
            func.max(observation.failure).label("failed"),
        ).filter(*scope.observation_filters()).group_by(observation.drive_id).subquery()
        # Resolve the latest observation by its primary key. Joining again by
        # dataset and date can make SQLite walk the whole dataset for each drive.
        latest = aliased(observation)
        latest_scope = (
            latest.processing_run_id == scope.processing_run.id
            if observation is ProcessingObservation else latest.dataset_id == scope.dataset.id
        )
        latest_id = (
            db.query(latest.id)
            .filter(latest_scope, latest.drive_id == inventory.c.drive_id, latest.observed_date == inventory.c.last_date)
            .correlate(inventory)
            .scalar_subquery()
        )
        query = query.join(inventory, inventory.c.drive_id == Drive.id).join(
            observation, observation.id == latest_id,
        )
        model_column = observation.drive_metadata_json["model"].as_string()
        date_column = inventory.c.last_date
        failure_column = inventory.c.failed

    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(Drive.serial_number.ilike(pattern), model_column.ilike(pattern)))
    if model_filter:
        query = query.filter(model_column == model_filter)
    if observed_failure is not None:
        query = query.filter(failure_column == observed_failure)

    # If filtering or sorting by latest prediction fields, join latest predictions
    latest_preds_subq = (
        scope.predictions(db.query(Prediction.drive_id, Prediction.risk_score, Prediction.risk_category))
        .filter(Prediction.is_latest == True)  # noqa: E712
        .subquery()
    )

    joined = query.outerjoin(latest_preds_subq, Drive.id == latest_preds_subq.c.drive_id)
    has_risk_filter = risk_category in {"LOW", "MEDIUM", "HIGH"}
    if has_risk_filter:
        joined = joined.filter(latest_preds_subq.c.risk_category == risk_category)
    total = joined.count() if has_risk_filter or scope.dataset is None else query.count()

    order_fn = desc if sort_order == "desc" else asc
    if sort_by == "risk_score":
        joined = joined.order_by(order_fn(latest_preds_subq.c.risk_score), Drive.serial_number.asc())
    elif sort_by == "last_observed_date":
        joined = joined.order_by(order_fn(date_column), Drive.serial_number.asc())
    elif sort_by == "model":
        joined = joined.order_by(order_fn(model_column), Drive.serial_number.asc())
    else:
        joined = joined.order_by(order_fn(Drive.serial_number))

    drives = joined.offset((page - 1) * page_size).limit(page_size).all()
    drive_ids = [d.id for d in drives]

    preds_map = {}
    recs_map = {}
    observations_map = {}
    if drive_ids:
        if scope.dataset:
            for obs in db.query(observation).filter(
                *scope.observation_filters(), observation.drive_id.in_(drive_ids)
            ):
                observations_map.setdefault(obs.drive_id, []).append(obs)
        for p in (
            scope.predictions(db.query(Prediction))
            .filter(Prediction.drive_id.in_(drive_ids), Prediction.is_latest == True)  # noqa: E712
            .all()
        ):
            preds_map[p.drive_id] = p
        for r in (
            scope.predictions(db.query(MaintenanceRecommendation).join(
                Prediction, MaintenanceRecommendation.prediction_id == Prediction.id
            ))
            .filter(MaintenanceRecommendation.drive_id.in_(drive_ids), MaintenanceRecommendation.status == "open")
            .all()
        ):
            recs_map[r.drive_id] = r

    items = [_build_drive_summary(d, preds_map.get(d.id), recs_map.get(d.id), observations_map.get(d.id)) for d in drives]
    if scope.model and not scope.model.artifact_checksum:
        items = [item.model_copy(update={"top_contributing_features": []}) for item in items]
    return DriveListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/models-list")
def list_unique_drive_models(
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    observation = scope.observation_type
    column = observation.drive_metadata_json["model"].as_string() if scope.dataset else Drive.model
    models = db.query(column)
    if scope.dataset:
        models = models.filter(*scope.observation_filters())
    return [row[0] for row in models.distinct().order_by(column.asc()) if row[0]]


@router.get("/{serial_number}", response_model=DriveDetailResponse)
def get_drive_detail(
    serial_number: str,
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    drive = db.query(Drive).filter(Drive.serial_number == serial_number).first()
    if not drive:
        raise HTTPException(status_code=404, detail="Drive not found.")

    latest_pred = (
        scope.predictions(db.query(Prediction))
        .filter(Prediction.drive_id == drive.id, Prediction.is_latest == True)  # noqa: E712
        .order_by(Prediction.created_at.desc())
        .first()
    )
    observation = scope.observation_type
    observations = db.query(observation).filter(
        observation.drive_id == drive.id, *scope.observation_filters()
    ).order_by(observation.observed_date.asc()).all()
    if scope.dataset and not observations:
        raise HTTPException(status_code=404, detail="Drive does not occur in this dataset.")
    if not scope.dataset and not observations:
        observations = db.query(ProcessingObservation).filter_by(drive_id=drive.id).order_by(
            ProcessingObservation.processing_run_id.desc()
        ).limit(1).all()

    observation_output = [SmartObservationResponse.model_validate(obs) for obs in observations]
    proc = scope.processing_run
    if scope.observation_type is ProcessingObservation and proc and proc.processed_file_path:
        parquet_path = Path(proc.processed_file_path)
        if parquet_path.is_file():
            data = arrow_dataset.dataset(parquet_path, format="parquet")
            selected_columns = ["date", "failure"] + [
                field for field in SmartObservationResponse.model_fields if field.startswith("smart_") and field in data.schema.names
            ]
            history = data.to_table(
                columns=selected_columns, filter=arrow_dataset.field("serial_number") == serial_number
            ).sort_by("date")
            recent = history.slice(max(0, len(history) - 90))
            observation_output = [
                SmartObservationResponse(id=index, observed_date=row.pop("date").date(), **row)
                for index, row in enumerate(recent.to_pylist(), 1)
            ]
    if latest_pred and not latest_pred.top_contributing_features_json and scope.model and proc:
        latest_path = (proc.report_json or {}).get("latest_parquet_path")
        if latest_path and Path(latest_path).is_file():
            try:
                artifact = verified_model_path(scope.model)
                replay = arrow_dataset.dataset(latest_path, format="parquet").to_table(
                    filter=arrow_dataset.field("serial_number") == serial_number
                ).to_pandas()
                if not replay.empty and replay.iloc[0]["date"].date() == latest_pred.prediction_date:
                    result = score_latest_drive_observations(
                        str(artifact), replay, **(scope.model.metrics_json.get("risk_thresholds") or {})
                    )[0]
                    if result["top_contributing_features"]:
                        latest_pred.top_contributing_features_json = result["top_contributing_features"]
                        latest_pred.shap_values_json = result["shap_values"]
                        latest_pred.explanation_text = result["explanation_text"]
                        db.commit()
            except Exception:
                db.rollback()
                logger.exception("On-demand SHAP unavailable for prediction %s", latest_pred.id)

    rec_query = db.query(MaintenanceRecommendation)
    alert_query = db.query(Alert)
    if scope.dataset:
        rec_query = scope.predictions(rec_query.join(
            Prediction, MaintenanceRecommendation.prediction_id == Prediction.id
        ))
        alert_query = scope.predictions(alert_query.join(Prediction, Alert.prediction_id == Prediction.id))
    recs = (
        rec_query
        .filter(MaintenanceRecommendation.drive_id == drive.id)
        .order_by(MaintenanceRecommendation.created_at.desc())
        .limit(10)
        .all()
    )
    alerts = (
        alert_query
        .filter(Alert.drive_id == drive.id)
        .order_by(Alert.generated_at.desc())
        .limit(10)
        .all()
    )

    latest_rec = recs[0] if recs else None
    summary = _build_drive_summary(drive, latest_pred, latest_rec, observations if scope.dataset else None)
    prediction_output = PredictionResponse.model_validate(latest_pred) if latest_pred else None
    if prediction_output and scope.model and not scope.model.artifact_checksum:
        summary = summary.model_copy(update={"top_contributing_features": []})
        prediction_output = prediction_output.model_copy(update={
            "top_contributing_features_json": [], "shap_values_json": {},
            "explanation_text": "Historical model score. SHAP is unavailable for this archived version.",
        })

    horizon = latest_pred.prediction_horizon_days if latest_pred else 14
    limitations_note = (
        f"Risk estimates are computed from historical Backblaze-format SMART observations using a {horizon}-day "
        "lookahead training target. SentryAI does not monitor live physical hardware unless hardware telemetry "
        "ingestion is connected, and a predicted probability is not a guaranteed failure."
    )

    return DriveDetailResponse(
        drive=summary,
        latest_prediction=prediction_output,
        observations=observation_output,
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
