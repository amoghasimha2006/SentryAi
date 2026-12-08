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


def generate_alerts_for_predictions(db: Session, predictions: List[Prediction]) -> int:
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
    active_score_by_drive: Dict[int, float] = {}
    candidate_fps: List[str] = []
    if deduplicate:
        for pred in predictions:
            if pred.risk_category != "HIGH":
                continue
            drive = drives_map.get(pred.drive_id)
            if not drive:
                continue
            top_attrs = [f.get("feature", "") for f in (pred.top_contributing_features_json or [])[:4]]
            candidate_fps.append(_build_fingerprint(drive.serial_number, pred.risk_category, pred.risk_score, top_attrs))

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
        for row in fetch_in_batches(
            db,
            (Alert.drive_id, Alert.risk_score),
            Alert.drive_id,
            drive_ids,
            batch_size=DEFAULT_SQLITE_BATCH_SIZE,
            extra_filters=[Alert.status == "active"],
        ):
            active_score_by_drive[row.drive_id] = float(row.risk_score)

    now_utc = datetime.now(timezone.utc)
    alert_mappings: List[Dict[str, Any]] = []
    for pred in predictions:
        if pred.risk_category != "HIGH":
            continue
        drive = drives_map.get(pred.drive_id)
        if not drive:
            continue

        top_attrs = [f.get("feature", "") for f in (pred.top_contributing_features_json or [])[:4]]
        fp = _build_fingerprint(drive.serial_number, pred.risk_category, pred.risk_score, top_attrs)

        if deduplicate:
            if fp in existing_fps:
                continue
            existing_score = active_score_by_drive.get(drive.id)
            if existing_score is not None and abs(existing_score - pred.risk_score) < 2.0:
                continue
            existing_fps.add(fp)
            active_score_by_drive[drive.id] = float(pred.risk_score)

        attr_str = ", ".join(top_attrs[:3]) if top_attrs else "elevated SMART risk indicators"
        action = (
            f"Prioritize physical inspection and data backup for drive {drive.serial_number} "
            f"(model {drive.model}). Review {attr_str} and schedule preventive replacement if degradation persists."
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
    db.commit()
    return created_count
