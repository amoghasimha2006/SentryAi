from __future__ import annotations

from dataclasses import dataclass
import gc
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.ml.ingestion import read_tabular_file
from app.ml.memory import estimate_dataset_memory, get_system_memory_info

logger = logging.getLogger(__name__)

METADATA_COLUMNS = {
    "date",
    "serial_number",
    "model",
    "capacity_bytes",
    "failure",
    "datacenter",
    "cluster_id",
    "vault_id",
    "pod_id",
    "pod_slot_num",
}

PRIORITIZED_SMART_COLUMNS = {
    "smart_1_normalized",
    "smart_5_normalized",
    "smart_5_raw",
    "smart_9_normalized",
    "smart_9_raw",
    "smart_187_normalized",
    "smart_187_raw",
    "smart_194_normalized",
    "smart_194_raw",
    "smart_197_normalized",
    "smart_197_raw",
    "smart_198_normalized",
    "smart_198_raw",
    "smart_241_normalized",
    "smart_242_normalized",
}

KEY_SMART_RAW_FOR_LAGS = [
    "smart_5_raw",
    "smart_9_raw",
    "smart_187_raw",
    "smart_188_raw",
    "smart_194_raw",
    "smart_197_raw",
    "smart_198_raw",
]


@dataclass
class PreprocessingResult:
    dataframe: Optional[pd.DataFrame]
    report: Dict[str, Any]
    selected_features: List[str]
    removed_features: List[Dict[str, str]]
    processed_path: str
    latest_path: str
    processed_chunks: int


def _validate_backblaze_columns(columns: List[str]) -> None:
    required = {"date", "serial_number", "failure"}
    missing = required - set(columns)
    if missing:
        raise ValueError(
            f"Uploaded dataset is missing required Backblaze columns: {sorted(missing)}. "
            "Expected at least: date, serial_number, failure, and SMART attributes."
        )


def _iter_file_chunks(
    file_path: Path,
    chunk_size: int,
    selected_sheet: Optional[str] = None,
    usecols: Optional[List[str]] = None,
):
    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        df = read_tabular_file(file_path, selected_sheet=selected_sheet)
        if usecols:
            keep = [c for c in usecols if c in df.columns]
            df = df[keep]
        for start in range(0, len(df), chunk_size):
            yield df.iloc[start : start + chunk_size].copy()
    else:
        reader = pd.read_csv(
            file_path,
            chunksize=chunk_size,
            low_memory=False,
            usecols=(lambda c: str(c).strip() in usecols) if usecols else None,
        )
        for chunk in reader:
            chunk.columns = [str(c).strip() for c in chunk.columns]
            yield chunk


def preprocess_backblaze_dataset(
    file_paths: List[str],
    output_parquet_path: str,
    prediction_horizon_days: int = 14,
    missing_threshold: float = 0.60,
    selected_sheet: Optional[str] = None,
    missing_strategy: str = "causal_ffill",
    drop_duplicates: bool = True,
    chunk_size: Optional[int] = None,
    progress_callback: Optional[Callable[[int, str, int], None]] = None,
) -> PreprocessingResult:
    """
    Out-of-core streaming Backblaze preprocessing pipeline.
    Never concatenates all chunks into one giant DataFrame or dense NumPy array.

    Pass 1: Streaming chunk scan -> missingness, min/max variance check, drive failure dates,
            first-observed dates, and Backblaze feature selection.
    Pass 2: Streaming chunk transform (float32/int32/int8) -> incremental ParquetWriter output
            plus a compact latest-per-drive Parquet for monitoring & prediction scoring.
    """
    mem_info = get_system_memory_info()
    eff_chunk_size = int(chunk_size or mem_info["recommended_chunk_size"])
    processed_chunks = 0

    def _progress(pct: int, stage: str) -> None:
        if progress_callback:
            try:
                progress_callback(pct, stage, processed_chunks)
            except TypeError:
                progress_callback(pct, stage)  # backward-compatible 2-arg callback

    if not file_paths:
        raise ValueError("No dataset files were provided for preprocessing.")

    # Inspect header from first file
    first_file = Path(file_paths[0])
    head_df = read_tabular_file(first_file, selected_sheet=selected_sheet, nrows=5)
    all_columns = list(head_df.columns)
    _validate_backblaze_columns(all_columns)
    smart_cols = [c for c in all_columns if c.startswith("smart_")]

    _progress(5, f"Pass 1/2: Streaming inspection (chunk size {eff_chunk_size:,})")

    total_records = 0
    missing_values_total = 0
    col_missing: Dict[str, int] = {c: 0 for c in all_columns}
    col_min: Dict[str, float] = {}
    col_max: Dict[str, float] = {}
    drive_fail_date: Dict[str, pd.Timestamp] = {}
    drive_first_date: Dict[str, pd.Timestamp] = {}
    has_capacity = "capacity_bytes" in all_columns
    cap_vals_seen: set[float] = set()

    for f_idx, p_str in enumerate(file_paths):
        p = Path(p_str)
        for chunk in _iter_file_chunks(p, eff_chunk_size, selected_sheet=selected_sheet):
            processed_chunks += 1
            n = len(chunk)
            total_records += n
            missing_values_total += int(chunk.isna().sum().sum())

            # Vectorized missingness & min/max for variance check across SMART columns
            na_counts = chunk.isna().sum()
            for c, cnt in na_counts.items():
                if c in col_missing:
                    col_missing[c] += int(cnt)

            present_smart = [c for c in smart_cols if c in chunk.columns]
            if present_smart:
                sub_smart = chunk[present_smart]
                obj_cols = sub_smart.select_dtypes(include=["object"]).columns
                if len(obj_cols) > 0:
                    sub_smart = sub_smart.copy()
                    for oc in obj_cols:
                        sub_smart[oc] = pd.to_numeric(sub_smart[oc], errors="coerce")
                mins = sub_smart.min(numeric_only=True)
                maxs = sub_smart.max(numeric_only=True)
                for c in mins.index:
                    mn = float(mins[c])
                    mx = float(maxs[c])
                    if np.isfinite(mn):
                        col_min[c] = mn if c not in col_min else min(col_min[c], mn)
                    if np.isfinite(mx):
                        col_max[c] = mx if c not in col_max else max(col_max[c], mx)

            if has_capacity and "capacity_bytes" in chunk.columns and len(cap_vals_seen) < 5:
                caps = pd.to_numeric(chunk["capacity_bytes"], errors="coerce").dropna().unique()[:5]
                cap_vals_seen.update(float(x) for x in caps)

            # Track drive first-observed dates and failure dates
            dates = pd.to_datetime(chunk["date"], errors="coerce")
            serials = chunk["serial_number"].astype(str).str.strip()
            failures = pd.to_numeric(chunk["failure"], errors="coerce").fillna(0).astype(int)

            valid_mask = dates.notna() & serials.ne("") & serials.ne("nan")
            if valid_mask.any():
                sub = pd.DataFrame(
                    {"serial": serials[valid_mask], "date": dates[valid_mask], "fail": failures[valid_mask]}
                )
                min_dates = sub.groupby("serial")["date"].min()
                for s_id, dt in min_dates.items():
                    if s_id not in drive_first_date or dt < drive_first_date[s_id]:
                        drive_first_date[s_id] = dt

                fail_sub = sub[sub["fail"] == 1]
                if len(fail_sub) > 0:
                    f_dates = fail_sub.groupby("serial")["date"].min()
                    for s_id, dt in f_dates.items():
                        if s_id not in drive_fail_date or dt < drive_fail_date[s_id]:
                            drive_fail_date[s_id] = dt

            del chunk
        if f_idx % 5 == 0:
            pct = 5 + int(35 * (f_idx + 1) / max(len(file_paths), 1))
            _progress(pct, f"Pass 1/2: Scanned {f_idx + 1}/{len(file_paths)} files ({total_records:,} rows)")

    gc.collect()

    _progress(42, "Selecting Backblaze SMART features and filtering sparse/constant columns")
    removed_features: List[Dict[str, str]] = []
    candidate_smart: List[str] = []

    for c in smart_cols:
        miss_ratio = float(col_missing.get(c, total_records) / max(total_records, 1))
        if miss_ratio > missing_threshold and c not in PRIORITIZED_SMART_COLUMNS:
            removed_features.append(
                {"feature": c, "reason": f"Missingness {miss_ratio:.1%} exceeds {missing_threshold:.0%} threshold"}
            )
            continue
        if miss_ratio >= 0.999:
            removed_features.append({"feature": c, "reason": "All-NaN column (99.9%+ missing)"})
            continue
        if c in col_min and c in col_max and col_min[c] == col_max[c]:
            removed_features.append({"feature": c, "reason": "Constant column (zero variance)"})
            continue
        if c not in col_min:
            removed_features.append({"feature": c, "reason": "All-NaN column"})
            continue
        candidate_smart.append(c)

    for meta_col in ["date", "serial_number", "datacenter", "cluster_id", "vault_id", "pod_id", "pod_slot_num"]:
        if meta_col in all_columns:
            removed_features.append(
                {"feature": meta_col, "reason": "Identifier/location metadata excluded from ML features"}
            )

    selected_features: List[str] = ["model"]
    if has_capacity and len(cap_vals_seen) > 1:
        selected_features.append("capacity_bytes")
    selected_features.extend(candidate_smart)
    selected_features.append("drive_observed_days")
    selected_features = list(dict.fromkeys(selected_features))

    # Columns to read in Pass 2 (strictly minimal usecols!)
    base_meta = [c for c in ["date", "serial_number", "model", "capacity_bytes", "failure", "datacenter", "cluster_id", "pod_id", "pod_slot_num"] if c in all_columns]
    pass2_usecols = list(dict.fromkeys(base_meta + candidate_smart))

    out_path = Path(output_parquet_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out_path = out_path.with_suffix(".parquet.tmp")
    latest_path = out_path.with_name(f"{out_path.stem}_latest.parquet")

    # Build fixed PyArrow schema for consistent multi-chunk Parquet writing
    pa_fields = [
        pa.field("date", pa.timestamp("us")),
        pa.field("serial_number", pa.string()),
        pa.field("model", pa.string()),
        pa.field("failure", pa.int8()),
        pa.field("target_will_fail", pa.int8()),
        pa.field("drive_observed_days", pa.float32()),
    ]
    if "capacity_bytes" in pass2_usecols:
        pa_fields.append(pa.field("capacity_bytes", pa.float32()))
    for opt_meta in ["datacenter", "cluster_id", "pod_id"]:
        if opt_meta in pass2_usecols:
            pa_fields.append(pa.field(opt_meta, pa.string()))
    if "pod_slot_num" in pass2_usecols:
        pa_fields.append(pa.field("pod_slot_num", pa.float32()))
    for sc in candidate_smart:
        pa_fields.append(pa.field(sc, pa.float32()))
    target_schema = pa.schema(pa_fields)

    writer: Optional[pq.ParquetWriter] = None
    duplicate_records = 0
    post_fail_dropped = 0
    final_training_rows = 0
    failure_records = 0
    normal_records = 0
    horizon_positive_records = 0
    date_min: Optional[pd.Timestamp] = None
    date_max: Optional[pd.Timestamp] = None
    latest_df_acc: Optional[pd.DataFrame] = None

    _progress(45, f"Pass 2/2: Streaming transform & Parquet write ({missing_strategy})")

    try:
        writer = pq.ParquetWriter(tmp_out_path, target_schema, compression="snappy")

        for f_idx, p_str in enumerate(file_paths):
            p = Path(p_str)
            for chunk in _iter_file_chunks(p, eff_chunk_size, selected_sheet=selected_sheet, usecols=pass2_usecols):
                processed_chunks += 1

                if "model" not in chunk.columns:
                    chunk["model"] = "UNKNOWN"
                chunk["date"] = pd.to_datetime(chunk["date"], errors="coerce")
                chunk = chunk.dropna(subset=["date", "serial_number"])
                if len(chunk) == 0:
                    continue

                chunk["serial_number"] = chunk["serial_number"].astype(str).str.strip()
                chunk["model"] = chunk["model"].fillna("UNKNOWN").astype(str).str.strip()
                chunk["failure"] = pd.to_numeric(chunk["failure"], errors="coerce").fillna(0).astype(np.int8).clip(0, 1)

                if drop_duplicates:
                    before_len = len(chunk)
                    chunk = chunk.drop_duplicates(subset=["serial_number", "date"], keep="last")
                    duplicate_records += int(before_len - len(chunk))

                # Drop post-failure records (avoid target leakage)
                fail_dt_series = chunk["serial_number"].map(drive_fail_date)
                post_fail_mask = fail_dt_series.notna() & (chunk["date"] > fail_dt_series)
                if post_fail_mask.any():
                    post_fail_dropped += int(post_fail_mask.sum())
                    chunk = chunk[~post_fail_mask].copy()
                    fail_dt_series = chunk["serial_number"].map(drive_fail_date)

                if len(chunk) == 0:
                    continue

                days_to_fail = (fail_dt_series - chunk["date"]).dt.days
                chunk["target_will_fail"] = (
                    fail_dt_series.notna() & (days_to_fail >= 0) & (days_to_fail <= prediction_horizon_days)
                ).astype(np.int8)

                first_dt_series = chunk["serial_number"].map(drive_first_date)
                chunk["drive_observed_days"] = (chunk["date"] - first_dt_series).dt.days.fillna(0).astype(np.float32)

                if "capacity_bytes" in chunk.columns:
                    chunk["capacity_bytes"] = pd.to_numeric(chunk["capacity_bytes"], errors="coerce").astype(np.float32)

                for opt_meta in ["datacenter", "cluster_id", "pod_id"]:
                    if opt_meta in chunk.columns:
                        s_meta = chunk[opt_meta]
                        chunk[opt_meta] = s_meta.where(s_meta.isna(), s_meta.astype(str))
                        chunk[opt_meta] = chunk[opt_meta].where(chunk[opt_meta].notna(), None)
                if "pod_slot_num" in chunk.columns:
                    chunk["pod_slot_num"] = pd.to_numeric(chunk["pod_slot_num"], errors="coerce").astype(np.float32)

                # Coerce SMART columns to float32 and handle inf/-inf
                for sc in candidate_smart:
                    if sc in chunk.columns:
                        arr = pd.to_numeric(chunk[sc], errors="coerce").to_numpy(dtype=np.float32, copy=True)
                        inf_mask = np.isinf(arr)
                        if inf_mask.any():
                            arr[inf_mask] = np.nan
                        chunk[sc] = arr
                    else:
                        chunk[sc] = np.float32(np.nan)

                if candidate_smart:
                    if missing_strategy == "zero":
                        chunk[candidate_smart] = chunk[candidate_smart].fillna(np.float32(0.0))
                    elif missing_strategy == "drop_rows":
                        chunk = chunk.dropna(subset=candidate_smart)
                    elif missing_strategy == "causal_ffill":
                        chunk = chunk.sort_values(["serial_number", "date"])
                        chunk[candidate_smart] = chunk.groupby("serial_number", sort=False)[candidate_smart].ffill()

                if len(chunk) == 0:
                    continue

                # Accumulate counters
                n_out = len(chunk)
                final_training_rows += n_out
                f_cnt = int((chunk["failure"] == 1).sum())
                failure_records += f_cnt
                normal_records += int(n_out - f_cnt)
                horizon_positive_records += int((chunk["target_will_fail"] == 1).sum())

                c_min = chunk["date"].min()
                c_max = chunk["date"].max()
                date_min = c_min if date_min is None or c_min < date_min else date_min
                date_max = c_max if date_max is None or c_max > date_max else date_max

                # Update latest observation per drive in compact float32 DataFrame (~110MB vs ~1GB dicts)
                chunk_latest = chunk.sort_values("date").groupby("serial_number", as_index=False).tail(1)
                if latest_df_acc is None:
                    latest_df_acc = chunk_latest
                else:
                    latest_df_acc = (
                        pd.concat([latest_df_acc, chunk_latest], ignore_index=True)
                        .sort_values("date")
                        .drop_duplicates(subset=["serial_number"], keep="last")
                    )

                # Reorder columns to exact target_schema and write to Parquet
                ordered_cols = [field.name for field in target_schema]
                table = pa.Table.from_pandas(chunk[ordered_cols], schema=target_schema, preserve_index=False)
                writer.write_table(table)
                del chunk, table

            pct = 45 + int(45 * (f_idx + 1) / max(len(file_paths), 1))
            _progress(pct, f"Pass 2/2: Processed {f_idx + 1}/{len(file_paths)} files ({final_training_rows:,} rows)")
            gc.collect()
    finally:
        if writer is not None:
            writer.close()

    if tmp_out_path.exists():
        tmp_out_path.replace(out_path)

    # Write compact latest-per-drive Parquet for fast prediction & UI sync
    if latest_df_acc is not None and len(latest_df_acc) > 0:
        ordered_cols = [field.name for field in target_schema if field.name in latest_df_acc.columns]
        latest_df_acc[ordered_cols].to_parquet(latest_path, index=False)
        del latest_df_acc
    else:
        pd.DataFrame(columns=[f.name for f in target_schema]).to_parquet(latest_path, index=False)

    unique_drives = len(drive_first_date)
    imbalance_summary = {
        "raw_failure_records": failure_records,
        "raw_normal_records": normal_records,
        "raw_failure_rate_pct": round(100.0 * failure_records / max(final_training_rows, 1), 4),
        "horizon_positive_records": horizon_positive_records,
        "horizon_negative_records": int(final_training_rows - horizon_positive_records),
        "horizon_positive_rate_pct": round(100.0 * horizon_positive_records / max(final_training_rows, 1), 4),
        "prediction_horizon_days": prediction_horizon_days,
        "post_failure_records_removed": post_fail_dropped,
    }

    memory_profile = estimate_dataset_memory(file_paths, row_count=total_records, column_count=len(all_columns))

    report = {
        "total_records": total_records,
        "total_columns": len(all_columns),
        "missing_values_count": missing_values_total,
        "duplicate_records": duplicate_records,
        "failure_records": failure_records,
        "normal_records": normal_records,
        "unique_drives": unique_drives,
        "date_range_start": date_min.date().isoformat() if date_min is not None else None,
        "date_range_end": date_max.date().isoformat() if date_max is not None else None,
        "selected_features": selected_features,
        "removed_features": removed_features,
        "outlier_summary": {},
        "imbalance_summary": imbalance_summary,
        "final_training_rows": final_training_rows,
        "processed_chunks": processed_chunks,
        "chunk_size": eff_chunk_size,
        "latest_parquet_path": str(latest_path),
        "memory_profile": memory_profile,
    }

    # Only materialize DataFrame in memory for small datasets (e.g. unit tests <= 50k rows)
    small_df = pd.read_parquet(out_path) if final_training_rows <= 50_000 else None

    _progress(100, f"Streaming preprocessing completed ({processed_chunks} chunks)")
    return PreprocessingResult(
        dataframe=small_df,
        report=report,
        selected_features=selected_features,
        removed_features=removed_features,
        processed_path=str(out_path),
        latest_path=str(latest_path),
        processed_chunks=processed_chunks,
    )
