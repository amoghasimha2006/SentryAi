from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import Dataset, TrainingRun


def test_additive_migration_preserves_legacy_data_and_recovers_interrupted_job(tmp_path, monkeypatch):
    from app.db import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    monkeypatch.setattr(init_db, "engine", engine)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset = Dataset(name="Legacy fleet", file_paths_json=["legacy.csv"], row_count=58)
        db.add(dataset)
        db.flush()
        run = TrainingRun(dataset_id=dataset.id, status="running", current_stage="Training")
        db.add(run)
        db.flush()
        dataset_id, run_id = dataset.id, run.id
        db.commit()

    removed_columns = {
        "datasets": ["raw_file_hash", "canonical_fingerprint"],
        "training_runs": ["config_fingerprint", "active_key", "diagnostics_json"],
        "model_versions": ["artifact_checksum"],
        "smart_observations": ["drive_metadata_json"],
        "predictions": ["observation_metadata_json"],
    }
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX IF EXISTS ix_predictions_scope_latest_drive"))
        connection.execute(text("DROP INDEX IF EXISTS ix_smart_obs_scope_drive_date"))
        for table, columns in removed_columns.items():
            for column in columns:
                connection.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))
        connection.execute(text("DROP TABLE processing_observations"))

    with Session(engine) as db:
        init_db.init_database(db)
        init_db.init_database(db)
        migrated = db.get(Dataset, dataset_id)
        assert (migrated.name, migrated.row_count, migrated.file_paths_json) == ("Legacy fleet", 58, ["legacy.csv"])
        recovered = db.get(TrainingRun, run_id)
        assert recovered.status == "failed"
        assert recovered.diagnostics_json[0]["code"] == "TRAINING_INTERRUPTED"

    inspector = inspect(engine)
    assert "processing_observations" in inspector.get_table_names()
    assert any(index["name"] == "ux_training_active_key" and index["unique"]
               for index in inspector.get_indexes("training_runs"))
    prediction_indexes = {entry["name"]: entry["column_names"] for entry in inspector.get_indexes("predictions")}
    assert prediction_indexes["ix_predictions_scope_latest_drive"] == [
        "dataset_id", "model_version_id", "is_latest", "drive_id", "risk_category",
    ]
    observation_indexes = {entry["name"]: entry["column_names"] for entry in inspector.get_indexes("smart_observations")}
    assert observation_indexes["ix_smart_obs_scope_drive_date"] == ["dataset_id", "drive_id", "observed_date", "failure"]
    engine.dispose()
