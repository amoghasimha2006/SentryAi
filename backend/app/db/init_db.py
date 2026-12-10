from datetime import datetime, timezone
import logging
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.models import Dataset, DatasetProcessingRun, SystemSetting, TrainingRun, User
from app.db.session import engine

logger = logging.getLogger(__name__)


DEFAULT_SETTINGS = {
    "risk_thresholds": {
        "value": {
            "medium_min": 35.0,
            "high_min": 70.0,
            "prediction_horizon_days": 14,
            "note": (
                "Thresholds are configurable operational heuristics on a 0-100 risk score scale "
                "(100 * predicted failure probability), not universal hardware standards."
            ),
        },
        "description": "Configurable risk classification thresholds and prediction lookahead horizon.",
    },
    "alert_policy": {
        "value": {
            "auto_generate_on_high_risk": True,
            "deduplicate_unchanged": True,
        },
        "description": "Automatic alert generation and deduplication settings.",
    },
}


def _ensure_audit_schema(db: Session) -> None:
    """Add compatible columns and indexes to an existing database."""
    inspector = inspect(engine)
    if "datasets" not in inspector.get_table_names():
        return
    alters = {"datasets": [
        ("source_format", "VARCHAR(16) NOT NULL DEFAULT 'csv'"),
        ("extracted_csv_count", "INTEGER NOT NULL DEFAULT 0"),
        ("sheet_names_json", "JSON NOT NULL DEFAULT '[]'"),
        ("selected_sheet", "VARCHAR(120)"),
        ("inspection_summary_json", "JSON NOT NULL DEFAULT '{}'"),
        ("raw_file_hash", "VARCHAR(64)"),
        ("canonical_fingerprint", "VARCHAR(64)"),
    ], "model_versions": [
        ("artifact_checksum", "VARCHAR(64)"),
    ], "smart_observations": [
        ("drive_metadata_json", "JSON"),
    ], "predictions": [
        ("observation_metadata_json", "JSON"),
    ], "training_runs": [
        ("config_fingerprint", "VARCHAR(64)"),
        ("active_key", "VARCHAR(64)"),
        ("diagnostics_json", "JSON"),
    ]}
    for table, columns in alters.items():
        existing = {col["name"] for col in inspector.get_columns(table)}
        for col_name, col_def in columns:
            if col_name not in existing:
                db.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))
    db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_dataset_canonical ON datasets(canonical_fingerprint)"))
    db.execute(text("CREATE INDEX IF NOT EXISTS ix_dataset_raw_hash ON datasets(raw_file_hash)"))
    db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_training_active_key ON training_runs(active_key)"))
    db.execute(text("CREATE INDEX IF NOT EXISTS ix_training_cache ON training_runs(dataset_id, config_fingerprint, status)"))
    db.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_predictions_scope_latest_drive "
        "ON predictions(dataset_id, model_version_id, is_latest, drive_id, risk_category)"
    ))
    db.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_smart_obs_scope_drive_date "
        "ON smart_observations(dataset_id, drive_id, observed_date, failure)"
    ))
    db.commit()


def _recover_interrupted_jobs(db: Session) -> None:
    """
    On application startup, mark any stale 'queued' or 'running' background jobs as 'failed'
    so a server restart or crash never leaves UI progress spinners stuck indefinitely.
    """
    now_utc = datetime.now(timezone.utc)
    stale_proc = (
        db.query(DatasetProcessingRun)
        .filter(DatasetProcessingRun.status.in_(["queued", "running"]))
        .all()
    )
    for run in stale_proc:
        run.status = "failed"
        run.current_stage = "Interrupted"
        run.error_message = "Preprocessing was interrupted by a server restart. Please re-run preprocessing."
        run.completed_at = now_utc

    stale_datasets = db.query(Dataset).filter(Dataset.status == "preprocessing").all()
    for ds in stale_datasets:
        has_completed = (
            db.query(DatasetProcessingRun)
            .filter(DatasetProcessingRun.dataset_id == ds.id, DatasetProcessingRun.status == "completed")
            .first()
        )
        if has_completed:
            ds.status = "preprocessed"
        else:
            ds.status = "failed"
            ds.error_message = "Preprocessing was interrupted by a server restart. Please re-run preprocessing."

    stale_training = (
        db.query(TrainingRun)
        .filter(TrainingRun.status.in_(["queued", "running"]))
        .all()
    )
    for tr in stale_training:
        tr.status = "failed"
        tr.active_key = None
        tr.current_stage = "Interrupted"
        tr.error_message = "Training was interrupted by a server restart. Please start training again."
        tr.completed_at = now_utc
        tr.diagnostics_json = [{
            "code": "TRAINING_INTERRUPTED", "stage": "restart recovery",
            "dataset_id": tr.dataset_id, "training_run_id": tr.id, "timestamp": now_utc.isoformat(),
            "message": tr.error_message, "suggested_action": "Start a new training run from Dataset History.",
        }]

    if stale_proc or stale_datasets or stale_training:
        logger.info(
            "Recovered stale jobs on startup: %d processing runs, %d datasets, %d training runs.",
            len(stale_proc),
            len(stale_datasets),
            len(stale_training),
        )
        db.commit()


def init_database(db: Session) -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_audit_schema(db)
    _recover_interrupted_jobs(db)
    for key, payload in DEFAULT_SETTINGS.items():
        existing = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if not existing:
            db.add(
                SystemSetting(
                    key=key,
                    value_json=payload["value"],
                    description=payload["description"],
                )
            )

    settings = get_settings()
    if settings.SEED_DEMO_USER and settings.DEMO_USER_PASSWORD:
        existing_user = db.query(User).filter(User.email == settings.DEMO_USER_EMAIL.lower()).first()
        if not existing_user:
            db.add(
                User(
                    full_name="SentryAI Local Engineer",
                    email=settings.DEMO_USER_EMAIL.lower(),
                    hashed_password=hash_password(settings.DEMO_USER_PASSWORD),
                    role="admin",
                    is_active=True,
                )
            )
            logger.info("Seeded local development user from environment variables.")

    db.commit()
