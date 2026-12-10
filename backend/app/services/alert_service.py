from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.db.batch_utils import (
    DEFAULT_SQLITE_BATCH_SIZE,
    bulk_insert_in_batches,
    fetch_in_batches,
)
from app.db.models import Alert, Drive, Prediction, SystemSetting


def _build_fingerprint(serial_number: str, risk_category: str, risk_score: float, top_attrs: List[str]) -> str:
    key = f"{serial_number}|{risk_category}|{round(risk_score, 1)}|{','.join(sorted(top_attrs[:3]))}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_alerts_for_predictions(db: Session, predictions: List[Prediction], commit: bool = True) -> int:
    """
    Create deduplicated system alerts for HIGH risk predictions.
    Avoids repeatedly generating identical alerts for unchanged predictions.
    """
    policy_row = db.query(SystemSetting).filter(SystemSetting.key == "alert_policy").first()
    policy = policy_row.value_json if policy_row else {"auto_generate_on_high_risk": True, "deduplicate_unchanged": True}
    if not policy.get("auto_generate_on_high_risk", True):
        return 0

    deduplicate = policy.get("deduplicate_unchanged", True)
    created_count = 0

    drive_ids = {p.drive_id for p in predictions if p.risk_category == "HIGH"}
    if not drive_ids:
        return 0

    drives_map = {
        d.id: d
        for d in fetch_in_batches(db, Drive, Drive.id, drive_ids, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    }

    existing_fps: set[str] = set()
    candidate_fps: List[str] = []
    if deduplicate:
        for pred in predictions:
            if pred.risk_category != "HIGH":
                continue
            drive = drives_map.get(pred.drive_id)
            if not drive:
                continue
            top_attrs = [f.get("feature", "") for f in (pred.top_contributing_features_json or [])[:4]]
            scope = f"{pred.dataset_id}:{pred.model_version_id}:{drive.serial_number}"
            candidate_fps.append(_build_fingerprint(scope, pred.risk_category, pred.risk_score, top_attrs))

        if candidate_fps:
            existing_fps = {
                r.fingerprint
                for r in fetch_in_batches(
                    db,
                    (Alert.fingerprint,),
                    Alert.fingerprint,
                    candidate_fps,
                    batch_size=DEFAULT_SQLITE_BATCH_SIZE,
                )
            }
    now_utc = datetime.now(timezone.utc)
    alert_mappings: List[Dict[str, Any]] = []
    for pred in predictions:
        if pred.risk_category != "HIGH":
            continue
        drive = drives_map.get(pred.drive_id)
        if not drive:
            continue

        top_attrs = [f.get("feature", "") for f in (pred.top_contributing_features_json or [])[:4]]
        scope = f"{pred.dataset_id}:{pred.model_version_id}:{drive.serial_number}"
        fp = _build_fingerprint(scope, pred.risk_category, pred.risk_score, top_attrs)

        if deduplicate:
            if fp in existing_fps:
                continue
            existing_fps.add(fp)

        attr_str = ", ".join(top_attrs[:3]) if top_attrs else "elevated SMART risk indicators"
        action = (
            f"Prioritize physical inspection and data backup for drive {drive.serial_number} "
            f"(model {(pred.observation_metadata_json or {}).get('model', 'unknown')}). "
            f"Review {attr_str} and schedule preventive replacement if degradation persists."
        )

        alert_mappings.append(
            {
                "drive_id": drive.id,
                "prediction_id": pred.id,
                "serial_number": drive.serial_number,
                "risk_score": pred.risk_score,
                "risk_category": pred.risk_category,
                "top_attributes_json": (pred.top_contributing_features_json or [])[:4],
                "recommended_action": action,
                "status": "active",
                "is_demo": False,
                "fingerprint": fp,
                "generated_at": now_utc,
            }
        )
        created_count += 1

    if alert_mappings:
        bulk_insert_in_batches(db, Alert, alert_mappings, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    if commit:
        db.commit()
    return created_count
