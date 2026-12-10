from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.result_scope import ResultScope, get_result_scope
from app.db.models import (
    Alert,
    DatasetProcessingRun,
    Drive,
    ModelVersion,
    Prediction,
    TrainingRun,
    User,
)
from app.db.session import get_db

router = APIRouter(prefix="/dashboard", tags=["Dashboard Analytics"])


@router.get("/overview")
def get_dashboard_overview(
    scope: ResultScope = Depends(get_result_scope),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    completed_runs = (
        db.query(
            DatasetProcessingRun.total_records,
            func.row_number().over(
                partition_by=DatasetProcessingRun.dataset_id,
                order_by=(DatasetProcessingRun.completed_at.desc(), DatasetProcessingRun.id.desc()),
            ).label("run_rank"),
        )
        .filter(DatasetProcessingRun.status == "completed")
        .subquery()
    )
    total_records = db.query(func.sum(completed_runs.c.total_records)).filter(completed_runs.c.run_rank == 1).scalar() or 0
    unique_drives = db.query(func.count(Drive.id)).scalar() or 0

    risk_counts_raw = (
        scope.predictions(db.query(Prediction.risk_category, func.count(Prediction.id)))
        .filter(Prediction.is_latest == True)  # noqa: E712
        .group_by(Prediction.risk_category)
        .all()
    )
    risk_counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for cat, cnt in risk_counts_raw:
        if cat in risk_counts:
            risk_counts[cat] = int(cnt)

    failure_drives = db.query(func.count(Drive.id)).filter(Drive.observed_failure == True).scalar() or 0  # noqa: E712
    alert_query = db.query(func.count(Alert.id)).filter(Alert.status == "active")
    if scope.dataset:
        alert_query = scope.predictions(alert_query.join(Prediction, Alert.prediction_id == Prediction.id))
    active_alerts = alert_query.scalar() or 0

    latest_proc = (
        db.query(DatasetProcessingRun)
        .filter(DatasetProcessingRun.status == "completed")
        .order_by(DatasetProcessingRun.completed_at.desc())
        .first()
    )
    latest_training = db.query(TrainingRun).order_by(TrainingRun.started_at.desc()).first()
    active_model = db.query(ModelVersion).filter(ModelVersion.is_active == True).first()  # noqa: E712

    # Latest LightGBM vs Random Forest comparison from latest completed training run
    latest_completed_tr = (
        db.query(TrainingRun)
        .filter(TrainingRun.status == "completed")
        .order_by(TrainingRun.completed_at.desc())
        .first()
    )

    observation = scope.observation_type
    trend_query = db.query(
        observation.observed_date,
        func.count(observation.id).label("total"),
        func.sum(observation.failure).label("failures"),
    )
    daily_observations = None
    if scope.dataset:
        latest_proc = scope.processing_run
        total_records = latest_proc.total_records if latest_proc else 0
        unique_drives = latest_proc.unique_drives if latest_proc else 0
        trend_query = trend_query.filter(*scope.observation_filters())
        failure_drives = db.query(func.count(func.distinct(observation.drive_id))).filter(
            *scope.observation_filters(), observation.failure == 1
        ).scalar() or 0
        daily_observations = (latest_proc.report_json or {}).get("daily_observations") if latest_proc else None
        latest_training = scope.run
        latest_completed_tr = scope.run if scope.model else None
        active_model = scope.model
    healthy_drives = max(0, unique_drives - failure_drives)

    # Failure trends over time (from observed SMART observations)
    trend_rows = (
        trend_query
        .group_by(observation.observed_date)
        .order_by(observation.observed_date.asc())
        .limit(90)
        .all()
    )
    failure_trends = [
        {
            "date": r.observed_date.isoformat(),
            "observations": int(r.total or 0),
            "failures": int(r.failures or 0),
        }
        for r in trend_rows
    ]
    if daily_observations is not None:
        failure_trends = daily_observations[-90:]

    # Risk distribution by drive model
    model_name = Prediction.observation_metadata_json["model"].as_string() if scope.dataset else Drive.model
    model_risk_rows = (
        scope.predictions(
            db.query(model_name, Prediction.risk_category, func.count(Prediction.id))
            .select_from(Prediction)
            .join(Drive, Drive.id == Prediction.drive_id)
        )
        .filter(Prediction.is_latest == True)  # noqa: E712
        .group_by(model_name, Prediction.risk_category)
        .all()
    )
    model_risk_map: dict[str, dict[str, int]] = {}
    for m_name, r_cat, cnt in model_risk_rows:
        m_name = m_name or "Unknown model"
        entry = model_risk_map.setdefault(m_name, {"model": m_name, "HIGH": 0, "MEDIUM": 0, "LOW": 0})
        if r_cat in entry:
            entry[r_cat] = int(cnt)
    risk_by_model = list(model_risk_map.values())

    return {
        "kpis": {
            "total_records_analyzed": int(total_records),
            "total_unique_drives": int(unique_drives),
            "high_risk_drives": risk_counts["HIGH"],
            "medium_risk_drives": risk_counts["MEDIUM"],
            "low_risk_drives": risk_counts["LOW"],
            "active_alerts": int(active_alerts),
            "latest_processing_date": latest_proc.completed_at.isoformat() if latest_proc and latest_proc.completed_at else None,
            "model_training_status": latest_training.status if latest_training else "not_trained",
        },
        "active_model": (
            {
                "id": active_model.id,
                "name": active_model.name,
                "algorithm": active_model.algorithm,
                "version_tag": active_model.version_tag,
                "prediction_horizon_days": active_model.prediction_horizon_days,
                "validation_strategy": active_model.validation_strategy,
                "metrics": active_model.metrics_json,
                "feature_importance": active_model.feature_importance_json[:12],
                "global_shap": active_model.global_shap_json[:12] if active_model.artifact_checksum else [],
            }
            if active_model
            else None
        ),
        "model_comparison": latest_completed_tr.comparison_summary_json if latest_completed_tr else None,
        "charts": {
            "risk_distribution": [
                {"name": "Low Risk", "value": risk_counts["LOW"], "key": "LOW"},
                {"name": "Medium Risk", "value": risk_counts["MEDIUM"], "key": "MEDIUM"},
                {"name": "High Risk", "value": risk_counts["HIGH"], "key": "HIGH"},
            ],
            "failure_distribution": [
                {"name": "Healthy Drives", "value": healthy_drives},
                {"name": "Observed Failures", "value": int(failure_drives)},
            ],
            "failure_trends": failure_trends,
            "risk_by_model": risk_by_model,
        },
        "telemetry_notice": (
            "Predictions and monitoring metrics are computed from historical Backblaze-format datasets "
            "stored in SentryAI. Live physical drive telemetry is not connected."
        ),
    }
