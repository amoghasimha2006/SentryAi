"""
SentryAI Beginner-Friendly Local ML Pipeline Runner.

Usage:
  python scripts/run_pipeline.py --sample
  python scripts/run_pipeline.py --input data/2024-01-01.csv data/2024-01-02.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.db.init_db import init_database  # noqa: E402
from app.db.models import Dataset, DatasetProcessingRun, ModelVersion, TrainingRun  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.ml.sample_data import generate_backblaze_sample_csv  # noqa: E402
from app.services.dataset_service import execute_preprocessing_sync  # noqa: E402
from app.services.training_service import execute_training_sync  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SentryAI end-to-end Backblaze ML pipeline locally.")
    parser.add_argument("--input", nargs="+", help="Path(s) to Backblaze CSV file(s)")
    parser.add_argument("--sample", action="store_true", help="Generate and use a Backblaze-schema sample CSV")
    parser.add_argument("--name", default="CLI Backblaze Dataset", help="Dataset display name")
    parser.add_argument("--horizon", type=int, default=14, help="Failure prediction horizon in days (default: 14)")
    args = parser.parse_args()

    settings = get_settings()
    settings.ensure_directories()

    if args.sample:
        sample_csv = Path(settings.UPLOAD_DIR) / "cli_sample_backblaze.csv"
        generate_backblaze_sample_csv(str(sample_csv), num_drives=150, num_days=30, failure_drive_count=20)
        file_paths = [str(sample_csv)]
        dataset_name = "CLI Backblaze-Schema Sample (150 Drives, 30 Days)"
    elif args.input:
        file_paths = [str(Path(p).resolve()) for p in args.input]
        for fp in file_paths:
            if not Path(fp).exists():
                raise FileNotFoundError(f"CSV file not found: {fp}")
        dataset_name = args.name
    else:
        parser.error("Provide either --input <csv_files...> or --sample.")
        return

    db = SessionLocal()
    try:
        init_database(db)
        total_size = sum(Path(p).stat().st_size for p in file_paths)
        ds = Dataset(
            name=dataset_name,
            description="Ingested via scripts/run_pipeline.py",
            filenames_json=[Path(p).name for p in file_paths],
            file_paths_json=file_paths,
            total_files=len(file_paths),
            file_size_bytes=total_size,
            status="uploaded",
        )
        db.add(ds)
        db.commit()
        db.refresh(ds)

        proc_run = DatasetProcessingRun(dataset_id=ds.id, status="pending", progress_pct=0)
        db.add(proc_run)
        db.commit()
        db.refresh(proc_run)

        print(f"[1/3] Preprocessing dataset #{ds.id} ({dataset_name})...")
        execute_preprocessing_sync(ds.id, proc_run.id, prediction_horizon_days=args.horizon)
        db.refresh(proc_run)
        if proc_run.status != "completed":
            raise RuntimeError(f"Preprocessing failed: {proc_run.error_message}")
        print(
            f"      Done: {proc_run.final_training_rows} rows, {proc_run.unique_drives} drives, "
            f"{len(proc_run.selected_features_json)} selected features."
        )

        tr = TrainingRun(
            dataset_id=ds.id,
            processing_run_id=proc_run.id,
            status="queued",
            config_json={
                "prediction_horizon_days": args.horizon,
                "validation_split_ratio": 0.2,
                "auto_activate_best": True,
                "run_predictions_after": True,
                "lgbm_n_estimators": 200,
                "rf_n_estimators": 150,
            },
        )
        db.add(tr)
        db.commit()
        db.refresh(tr)

        print("[2/3] Training LightGBM and Random Forest with drive-aware chronological validation...")
        execute_training_sync(tr.id, user_id=None)
        db.refresh(tr)
        if tr.status != "completed":
            raise RuntimeError(f"Training failed: {tr.error_message}")

        print("[3/3] Pipeline complete!")
        print(f"      Recommended model: {tr.recommended_algorithm}")
        print(f"      Summary: {tr.comparison_summary_json.get('selection_rationale')}")

        active = db.query(ModelVersion).filter(ModelVersion.is_active == True).first()  # noqa: E712
        if active:
            print(f"      Active model artifact: {active.artifact_path}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
