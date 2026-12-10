from datetime import date
import pandas as pd
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.batch_utils import (
    DEFAULT_SQLITE_BATCH_SIZE,
    fetch_in_batches,
    update_in_batches,
)
from app.db.models import Dataset, DatasetProcessingRun, Drive, Prediction, ProcessingObservation
from app.services.alert_service import generate_alerts_for_predictions
from app.services.dataset_service import _sync_drives_and_observations
from app.services.recommendation_service import generate_recommendations_for_predictions


def test_batched_queries_and_sync_exceeding_sqlite_var_limit(tmp_path):
    db_path = tmp_path / "batch_test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    max_params_seen = 0

    @event.listens_for(engine, "before_cursor_execute")
    def _track_params(_conn, _cursor, _statement, parameters, _context, executemany):
        nonlocal max_params_seen
        if not executemany and isinstance(parameters, (list, tuple, dict)):
            max_params_seen = max(max_params_seen, len(parameters))

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = Session()

    try:
        ds = Dataset(
            name="batch-test",
            filenames_json=["test.csv"],
            file_paths_json=["test.csv"],
            status="preprocessing",
        )
        db.add(ds)
        db.commit()
        db.refresh(ds)
        processing = DatasetProcessingRun(dataset_id=ds.id, status="completed")
        db.add(processing)
        db.commit()

        # Pre-seed an existing drive to verify preservation & update
        existing_drive = Drive(
            serial_number="SN_00000",
            model="OLD_MODEL",
            observed_failure=False,
        )
        db.add(existing_drive)
        db.commit()

        # 2,500 drives (> 999 SQLite historical limit, 5 batches of 500)
        n_drives = 2500
        rows = []
        for i in range(n_drives):
            rows.append(
                {
                    "serial_number": f"SN_{i:05d}",
                    "model": "ST12000NM0008",
                    "capacity_bytes": 12000138625024,
                    "date": pd.Timestamp("2024-01-01"),
                    "failure": 1 if i < 25 else 0,
                    "smart_5_raw": 10.0 if i < 25 else 0.0,
                }
            )
        # Add a second historical date for SN_00000 to verify multi-date observations
        rows.append(
            {
                "serial_number": "SN_00000",
                "model": "ST12000NM0008",
                "capacity_bytes": 12000138625024,
                "date": pd.Timestamp("2024-01-02"),
                "failure": 0,
                "smart_5_raw": 0.0,
            }
        )
        df = pd.DataFrame(rows)

        _sync_drives_and_observations(db, ds.id, processing.id, df)
        db.commit()

        assert db.query(Drive).count() == n_drives
        assert db.query(ProcessingObservation).count() == n_drives + 1
        updated_existing = db.query(Drive).filter(Drive.serial_number == "SN_00000").first()
        assert updated_existing is not None
        assert updated_existing.model == "ST12000NM0008"
        assert updated_existing.observed_failure is True

        serials = [f"SN_{i:05d}" for i in range(n_drives)]
        fetched = fetch_in_batches(db, (Drive.id, Drive.serial_number), Drive.serial_number, serials)
        assert len(fetched) == n_drives

        drive_ids = [r.id for r in fetched]
        # Create predictions and test batched alerts & recommendations
        preds = []
        for idx, d_id in enumerate(drive_ids):
            p = Prediction(
                drive_id=d_id,
                model_version_id=1,
                dataset_id=ds.id,
                prediction_date=date(2024, 1, 2),
                failure_probability=0.9 if idx < 600 else 0.1,
                risk_score=90.0 if idx < 600 else 10.0,
                risk_category="HIGH" if idx < 600 else "LOW",
                prediction_horizon_days=14,
                top_contributing_features_json=[{"feature": "smart_5_raw", "importance": 0.5}],
                shap_values_json={},
                explanation_text="test",
                is_latest=True,
            )
            preds.append(p)
        db.add_all(preds)
        db.commit()

        alerts_n = generate_alerts_for_predictions(db, preds)
        recs_n = generate_recommendations_for_predictions(db, preds, processing_run_id=processing.id)
        assert alerts_n == 600
        assert recs_n == n_drives

        updated_preds = update_in_batches(
            db, Prediction, Prediction.drive_id, drive_ids, {"is_latest": False}
        )
        db.commit()
        assert updated_preds == n_drives

        assert max_params_seen <= DEFAULT_SQLITE_BATCH_SIZE + 10, f"Exceeded batch size: {max_params_seen}"
    finally:
        db.close()
        engine.dispose()
