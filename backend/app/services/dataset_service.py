from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from pathlib import Path
import threading
from typing import Any, Dict, List

import pandas as pd
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.batch_utils import (
    DEFAULT_SQLITE_BATCH_SIZE,
    bulk_insert_in_batches,
    bulk_update_in_batches,
    fetch_in_batches,
)
from app.db.models import Dataset, DatasetProcessingRun, Drive, ProcessingObservation
from app.db.session import SessionLocal
from app.ml.fingerprints import dataset_digest
from app.ml.preprocessing import preprocess_backblaze_dataset

logger = logging.getLogger(__name__)


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if math.isnan(f) or math.isinf(f) else f
    except (TypeError, ValueError):
        return None


def _sync_drives_and_observations(db: Session, dataset_id: int, processing_run_id: int, df: pd.DataFrame) -> None:
    """Upsert Drive records and bulk-insert SmartObservation rows for UI monitoring."""
    if len(df) == 0:
        return

    grouped = df.sort_values(["serial_number", "date"]).groupby("serial_number", as_index=False)
    drive_stats = grouped.agg(
        model=("model", "last"),
        capacity_bytes=("capacity_bytes", "last") if "capacity_bytes" in df.columns else ("model", lambda _: None),
        datacenter=("datacenter", "last") if "datacenter" in df.columns else ("model", lambda _: None),
        cluster_id=("cluster_id", "last") if "cluster_id" in df.columns else ("model", lambda _: None),
        pod_id=("pod_id", "last") if "pod_id" in df.columns else ("model", lambda _: None),
        pod_slot_num=("pod_slot_num", "last") if "pod_slot_num" in df.columns else ("model", lambda _: None),
        first_date=("date", "min"),
        last_date=("date", "max"),
        observed_failure=("failure", "max"),
    )

    fail_dates = df[df["failure"] == 1].groupby("serial_number")["date"].min().to_dict()
    serials = [str(s) for s in drive_stats["serial_number"].tolist()]
    existing_rows = fetch_in_batches(
        db,
        (
            Drive.id,
            Drive.serial_number,
            Drive.capacity_bytes,
            Drive.datacenter,
            Drive.cluster_id,
            Drive.pod_id,
            Drive.pod_slot_num,
            Drive.first_observed_date,
            Drive.last_observed_date,
            Drive.observed_failure,
            Drive.failure_date,
        ),
        Drive.serial_number,
        serials,
        batch_size=DEFAULT_SQLITE_BATCH_SIZE,
    )
    existing_drives = {r.serial_number: r for r in existing_rows}

    now_utc = datetime.now(timezone.utc)
    to_insert: List[Dict[str, Any]] = []
    to_update: List[Dict[str, Any]] = []
    seen_new: set[str] = set()

    for row in drive_stats.itertuples(index=False):
        serial = str(row.serial_number)
        first_d = row.first_date.date() if hasattr(row.first_date, "date") else pd.to_datetime(row.first_date).date()
        last_d = row.last_date.date() if hasattr(row.last_date, "date") else pd.to_datetime(row.last_date).date()
        cap_val = _safe_float(row.capacity_bytes)
        slot_val = _safe_float(row.pod_slot_num)
        f_date_raw = fail_dates.get(serial)
        f_date = f_date_raw.date() if f_date_raw is not None and hasattr(f_date_raw, "date") else None
        dc_val = str(row.datacenter) if pd.notna(row.datacenter) else None
        cl_val = str(row.cluster_id) if pd.notna(row.cluster_id) else None
        pod_val = str(row.pod_id) if pd.notna(row.pod_id) else None
        obs_fail = bool(int(row.observed_failure) == 1)

        existing = existing_drives.get(serial)
        if existing is not None:
            to_update.append(
                {
                    "id": existing.id,
                    "model": str(row.model),
                    "capacity_bytes": int(cap_val) if cap_val is not None else existing.capacity_bytes,
                    "datacenter": dc_val if dc_val is not None else existing.datacenter,
                    "cluster_id": cl_val if cl_val is not None else existing.cluster_id,
                    "pod_id": pod_val if pod_val is not None else existing.pod_id,
                    "pod_slot_num": int(slot_val) if slot_val is not None else existing.pod_slot_num,
                    "first_observed_date": min(existing.first_observed_date, first_d) if existing.first_observed_date else first_d,
                    "last_observed_date": max(existing.last_observed_date, last_d) if existing.last_observed_date else last_d,
                    "observed_failure": bool(existing.observed_failure or obs_fail),
                    "failure_date": existing.failure_date or f_date,
                    "latest_dataset_id": dataset_id,
                    "updated_at": now_utc,
                }
            )
        elif serial not in seen_new:
            seen_new.add(serial)
            to_insert.append(
                {
                    "serial_number": serial,
                    "model": str(row.model),
                    "capacity_bytes": int(cap_val) if cap_val is not None else None,
                    "datacenter": dc_val,
                    "cluster_id": cl_val,
                    "pod_id": pod_val,
                    "pod_slot_num": int(slot_val) if slot_val is not None else None,
                    "first_observed_date": first_d,
                    "last_observed_date": last_d,
                    "observed_failure": obs_fail,
                    "failure_date": f_date,
                    "latest_dataset_id": dataset_id,
                    "updated_at": now_utc,
                }
            )

    if to_update:
        bulk_update_in_batches(db, Drive, to_update, batch_size=DEFAULT_SQLITE_BATCH_SIZE)
    if to_insert:
        bulk_insert_in_batches(db, Drive, to_insert, batch_size=DEFAULT_SQLITE_BATCH_SIZE)

    # Refresh drive IDs in safe batches
    drive_id_map = {
        r.serial_number: r.id
        for r in fetch_in_batches(
            db,
            (Drive.id, Drive.serial_number),
            Drive.serial_number,
            serials,
            batch_size=DEFAULT_SQLITE_BATCH_SIZE,
        )
    }

    # The compact snapshot indexes inventory. Drive history is read from the run's Parquet file.
    obs_df = df
    smart_cols = [c for c in obs_df.columns if c.startswith("smart_") and not c.endswith(("_delta1", "_roll3_mean"))]

    batch: List[Dict[str, Any]] = []
    for row in obs_df.to_dict(orient="records"):
        serial = str(row["serial_number"])
        d_id = drive_id_map.get(serial)
        if not d_id:
            continue
        obs_date = row["date"].date() if hasattr(row["date"], "date") else pd.to_datetime(row["date"]).date()

        attrs: Dict[str, Any] = {}
        for col in smart_cols:
            v = _safe_float(row.get(col))
            if v is not None:
                attrs[col] = round(v, 4)

        batch.append(
            {
                "drive_id": d_id,
                "dataset_id": dataset_id,
                "processing_run_id": processing_run_id,
                "observed_date": obs_date,
                "failure": int(row["failure"]),
                "smart_5_raw": _safe_float(row.get("smart_5_raw")),
                "smart_9_raw": _safe_float(row.get("smart_9_raw")),
                "smart_187_raw": _safe_float(row.get("smart_187_raw")),
                "smart_188_raw": _safe_float(row.get("smart_188_raw")),
                "smart_194_raw": _safe_float(row.get("smart_194_raw")),
                "smart_197_raw": _safe_float(row.get("smart_197_raw")),
                "smart_198_raw": _safe_float(row.get("smart_198_raw")),
                "smart_attributes_json": attrs,
                "drive_metadata_json": {
                    "model": str(row["model"]), "capacity_bytes": _safe_float(row.get("capacity_bytes")),
                    **{key: str(row[key]) if key in row and pd.notna(row[key]) else None
                       for key in ("datacenter", "cluster_id", "pod_id")},
                    "pod_slot_num": _safe_float(row.get("pod_slot_num")),
                },
            }
        )
        if len(batch) >= DEFAULT_SQLITE_BATCH_SIZE:
            db.bulk_insert_mappings(ProcessingObservation, batch)
            batch.clear()

    if batch:
        db.bulk_insert_mappings(ProcessingObservation, batch)


def execute_preprocessing_sync(
    dataset_id: int,
    run_id: int,
    prediction_horizon_days: int = 14,
    missing_strategy: str = "median",
    missing_threshold: float = 0.60,
    drop_duplicates: bool = True,
    selected_sheet: str | None = None,
    chunk_size: int | None = 100_000,
) -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()
        run = db.query(DatasetProcessingRun).filter(DatasetProcessingRun.id == run_id).first()
        if not dataset or not run:
            return

        dataset.status = "preprocessing"
        run.status = "running"
        db.commit()

        def _cb(pct: int, stage: str, chunks: int = 0) -> None:
            run.progress_pct = pct
            run.current_stage = f"{stage} ({chunks} chunks)" if chunks else stage
            db.commit()

        out_parquet = str(Path(settings.PROCESSED_DIR) / f"dataset_{dataset.id}_run_{run.id}.parquet")
        sheet_to_use = selected_sheet or dataset.selected_sheet
        result = preprocess_backblaze_dataset(
            file_paths=list(dataset.file_paths_json),
            output_parquet_path=out_parquet,
            prediction_horizon_days=prediction_horizon_days,
            missing_threshold=missing_threshold,
            selected_sheet=sheet_to_use,
            missing_strategy=missing_strategy,
            drop_duplicates=drop_duplicates,
            chunk_size=chunk_size,
            progress_callback=_cb,
        )

        run.current_stage = "Syncing unique drive inventory to database"
        run.progress_pct = 95
        db.commit()
        latest_df = pd.read_parquet(result.latest_path)
        _sync_drives_and_observations(db, dataset.id, run.id, latest_df)

        rep = result.report
        rep["dataset_fingerprint"] = dataset.canonical_fingerprint or dataset_digest(dataset.file_paths_json, sheet_to_use)
        rep["observation_snapshot_version"] = 1
        rep["preprocessing_config"] = {
            "missing_strategy": missing_strategy, "missing_threshold": missing_threshold,
            "drop_duplicates": drop_duplicates, "selected_sheet": sheet_to_use, "chunk_size": chunk_size,
        }
        run.status = "completed"
        run.progress_pct = 100
        run.current_stage = "Completed"
        run.total_records = rep["total_records"]
        run.total_columns = rep["total_columns"]
        run.missing_values_count = rep["missing_values_count"]
        run.duplicate_records = rep["duplicate_records"]
        run.failure_records = rep["failure_records"]
        run.normal_records = rep["normal_records"]
        run.unique_drives = rep["unique_drives"]
        run.date_range_start = pd.to_datetime(rep["date_range_start"]).date() if rep["date_range_start"] else None
        run.date_range_end = pd.to_datetime(rep["date_range_end"]).date() if rep["date_range_end"] else None
        run.selected_features_json = result.selected_features
        run.removed_features_json = result.removed_features
        run.outlier_summary_json = rep["outlier_summary"]
        run.imbalance_summary_json = rep["imbalance_summary"]
        run.final_training_rows = rep["final_training_rows"]
        run.processed_file_path = result.processed_path
        run.report_json = rep
        run.completed_at = datetime.now(timezone.utc)

        dataset.status = "preprocessed"
        dataset.row_count = rep["final_training_rows"]
        dataset.column_count = rep["total_columns"]
        dataset.error_message = None
        db.commit()
    except Exception as exc:
        logger.exception("Preprocessing failed for dataset %s", dataset_id)
        db.rollback()
        dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()
        run = db.query(DatasetProcessingRun).filter(DatasetProcessingRun.id == run_id).first()
        message = str(exc) if isinstance(exc, ValueError) and str(exc).startswith((
            "Invalid or missing observation date", "Failure labels must", "No usable telemetry",
            "Uploaded dataset is missing", "No dataset files",
        )) else "Preprocessing could not finish. Check the source files and available disk space, then retry."
        if dataset:
            dataset.status = "failed"
            dataset.error_message = message
        if run:
            run.status = "failed"
            run.error_message = message
            run.completed_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()


def start_preprocessing_background(
    dataset_id: int,
    run_id: int,
    prediction_horizon_days: int = 14,
    missing_strategy: str = "causal_ffill",
    missing_threshold: float = 0.60,
    drop_duplicates: bool = True,
    selected_sheet: str | None = None,
    chunk_size: int | None = 100_000,
) -> None:
    t = threading.Thread(
        target=execute_preprocessing_sync,
        args=(
            dataset_id,
            run_id,
            prediction_horizon_days,
            missing_strategy,
            missing_threshold,
            drop_duplicates,
            selected_sheet,
            chunk_size,
        ),
        daemon=True,
    )
    t.start()
