import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.v1.datasets import delete_dataset
from app.db.models import Base, Dataset, DatasetProcessingRun, ModelVersion, TrainingRun


@pytest.mark.parametrize(
    ("run_status", "has_model", "processing", "expected"),
    [
        ("failed", False, False, None),
        ("failed", True, False, 409),
        ("failed", False, True, 409),
        ("queued", False, False, 409),
        ("running", False, False, 409),
        ("completed", False, False, 409),
        ("partially_failed", False, False, 409),
    ],
)
def test_remove_dataset_preserves_saved_results_and_active_jobs(tmp_path, run_status, has_model, processing, expected):
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    source = tmp_path / "telemetry.csv"
    source.write_text("date,serial_number,failure\n", encoding="utf-8")
    with Session(engine) as db:
        dataset = Dataset(name="Removal test", file_paths_json=[str(source)])
        db.add(dataset)
        db.flush()
        dataset_id = dataset.id
        db.add(TrainingRun(dataset_id=dataset_id, status=run_status))
        if has_model:
            db.add(ModelVersion(
                dataset_id=dataset_id, name="Saved model", algorithm="lightgbm",
                version_tag="saved-model", artifact_path="saved.joblib", validation_strategy="test",
            ))
        if processing:
            db.add(DatasetProcessingRun(dataset_id=dataset_id, status="running"))
        db.commit()

        if expected:
            with pytest.raises(HTTPException) as exc:
                delete_dataset(dataset_id, confirm=True, db=db)
            assert exc.value.status_code == expected
            assert db.get(Dataset, dataset_id) is not None
        else:
            delete_dataset(dataset_id, confirm=True, db=db)
            assert db.get(Dataset, dataset_id) is None
            assert db.query(TrainingRun).filter_by(dataset_id=dataset_id).count() == 0
        assert source.is_file()
