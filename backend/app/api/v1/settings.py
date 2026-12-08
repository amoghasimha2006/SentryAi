from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import SystemSetting, User
from app.db.session import get_db
from app.schemas.settings import AlertPolicyUpdate, RiskThresholdsUpdate

router = APIRouter(prefix="/settings", tags=["Settings"])


def _get_or_create_setting(db: Session, key: str, default_value: dict, description: str) -> SystemSetting:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if not row:
        row = SystemSetting(key=key, value_json=default_value, description=description)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


@router.get("")
def get_all_settings(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    thresholds = _get_or_create_setting(
        db,
        "risk_thresholds",
        {
            "medium_min": 35.0,
            "high_min": 70.0,
            "prediction_horizon_days": 14,
            "note": (
                "Thresholds are configurable operational heuristics on a 0-100 risk score scale "
                "(100 * predicted failure probability), not universal hardware standards."
            ),
        },
        "Configurable risk classification thresholds and prediction lookahead horizon.",
    )
    alert_policy = _get_or_create_setting(
        db,
        "alert_policy",
        {"auto_generate_on_high_risk": True, "deduplicate_unchanged": True},
        "Automatic alert generation and deduplication settings.",
    )
    return {
        "risk_thresholds": thresholds.value_json,
        "alert_policy": alert_policy.value_json,
    }


@router.put("/risk-thresholds")
def update_risk_thresholds(
    payload: RiskThresholdsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _get_or_create_setting(
        db,
        "risk_thresholds",
        {},
        "Configurable risk classification thresholds and prediction lookahead horizon.",
    )
    row.value_json = {
        "medium_min": payload.medium_min,
        "high_min": payload.high_min,
        "prediction_horizon_days": payload.prediction_horizon_days,
        "note": (
            "Thresholds are configurable operational heuristics on a 0-100 risk score scale "
            "(100 * predicted failure probability), not universal hardware standards."
        ),
    }
    row.updated_by = current_user.id
    db.commit()
    db.refresh(row)
    return {"risk_thresholds": row.value_json, "message": "Risk thresholds updated."}


@router.put("/alert-policy")
def update_alert_policy(
    payload: AlertPolicyUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _get_or_create_setting(
        db,
        "alert_policy",
        {},
        "Automatic alert generation and deduplication settings.",
    )
    row.value_json = {
        "auto_generate_on_high_risk": payload.auto_generate_on_high_risk,
        "deduplicate_unchanged": payload.deduplicate_unchanged,
    }
    row.updated_by = current_user.id
    db.commit()
    db.refresh(row)
    return {"alert_policy": row.value_json, "message": "Alert policy updated."}
