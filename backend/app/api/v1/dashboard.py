from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import (
    Alert,
    DatasetProcessingRun,
    Drive,
    ModelVersion,
    Prediction,
    SmartObservation,
    TrainingRun,
    User,
)
from app.db.session import get_db

router = APIRouter(prefix="/dashboard", tags=["Dashboard Analytics"])


@router.get("/overview")
def get_dashboard_overview(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    total_records = db.query(func.count(SmartObservation.id)).scalar() or 0
    unique_drives = db.query(func.count(Drive.id)).scalar() or 0

    risk_counts_raw = (
        db.query(Prediction.risk_category, func.count(Prediction.id))
        .filter(Prediction.is_latest == True)  # noqa: E712
        .group_by(Prediction.risk_category)
        .all()
    )
    risk_counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for cat, cnt in risk_counts_raw:
        if cat in risk_counts:
            risk_counts[cat] = int(cnt)

    failure_drives = db.query(func.count(Drive.id)).filter(Drive.observed_failure == True).scalar() or 0  # noqa: E712
    healthy_drives = max(0, unique_drives - failure_drives)

    active_alerts = db.query(func.count(Alert.id)).filter(Alert.status == "active").scalar() or 0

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

    # Failure trends over time (from observed SMART observations)
    trend_rows = (
        db.query(
            SmartObservation.observed_date,
            func.count(SmartObservation.id).label("total"),
            func.sum(SmartObservation.failure).label("failures"),
        )
        .group_by(SmartObservation.observed_date)
        .order_by(SmartObservation.observed_date.asc())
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

    # Risk distribution by drive model
    model_risk_rows = (
        db.query(Drive.model, Prediction.risk_category, func.count(Prediction.id))
        .join(Prediction, Drive.id == Prediction.drive_id)
        .filter(Prediction.is_latest == True)  # noqa: E712
        .group_by(Drive.model, Prediction.risk_category)
        .all()
    )
    model_risk_map: dict[str, dict[str, int]] = {}
    for m_name, r_cat, cnt in model_risk_rows:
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
                "global_shap": active_model.global_shap_json[:12],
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
