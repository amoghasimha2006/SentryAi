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
            dtype={"serial_number": "string"},
            usecols=(lambda c: str(c).strip() in usecols) if usecols else None,
        )
        for chunk in reader:
            chunk.columns = [str(c).strip() for c in chunk.columns]
            yield chunk


def future_failure_labels(
    dates: pd.Series, failures: pd.Series, last_seen: pd.Series, horizon_days: int
) -> pd.Series:
    horizon = dates + pd.Timedelta(days=horizon_days)
    at_risk = dates.notna() & (failures.isna() | failures.gt(dates))
    positive = at_risk & failures.le(horizon)
    negative = at_risk & ~positive & last_seen.ge(horizon)
    labels = pd.Series(pd.NA, index=dates.index, dtype="Int8")
    labels.loc[positive] = 1
    labels.loc[negative] = 0
    return labels


def _with_causal_features(
    chunk: pd.DataFrame, previous: pd.DataFrame, feature_columns: list[str], forward_fill: bool
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if chunk.empty or not feature_columns:
        return chunk, previous
    serial = "serial_number"
    chunk = chunk.sort_values([serial, "date"], kind="stable")
    history_columns = [serial, *feature_columns]
    earlier = previous.loc[previous[serial].isin(chunk[serial]), history_columns]
    values = pd.concat([earlier, chunk[history_columns]], ignore_index=True)
    grouped = values.groupby(serial, sort=False)
    previous_day = grouped[feature_columns].shift(1)
    previous_two_days = grouped[feature_columns].shift(2)
    rolling = (values[feature_columns].fillna(0) + previous_day.fillna(0) + previous_two_days.fillna(0))
    valid = (
        values[feature_columns].notna().astype("int8") + previous_day.notna().astype("int8")
        + previous_two_days.notna().astype("int8")
    )
    deltas = values[feature_columns] - previous_day
    means = rolling / valid.where(valid.ne(0))
    for feature in feature_columns:
        chunk[f"{feature}_delta1"] = deltas[feature].tail(len(chunk)).to_numpy(dtype=np.float32)
        chunk[f"{feature}_roll3_mean"] = means[feature].tail(len(chunk)).to_numpy(dtype=np.float32)
    if forward_fill:
        chunk[feature_columns] = grouped[feature_columns].ffill().tail(len(chunk)).to_numpy(dtype=np.float32)
    recent = grouped.tail(2)
    previous = pd.concat([previous.loc[~previous[serial].isin(chunk[serial])], recent], ignore_index=True)
    return chunk, previous


def preprocess_backblaze_dataset(
    file_paths: List[str],
    output_parquet_path: str,
    prediction_horizon_days: int = 14,
    missing_threshold: float = 0.60,
    selected_sheet: Optional[str] = None,
    missing_strategy: str = "median",
    drop_duplicates: bool = True,
    chunk_size: Optional[int] = None,
    progress_callback: Optional[Callable[[int, str, int], None]] = None,
) -> PreprocessingResult:
    """
    Out-of-core streaming Backblaze preprocessing pipeline.
    Never concatenates all chunks into one giant DataFrame or dense NumPy array.

    Pass 1: Count missing cells and find each drive’s last observation and first failure.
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

    all_columns = []
    for path in file_paths:
        header = list(read_tabular_file(Path(path), selected_sheet=selected_sheet, nrows=0).columns)
        _validate_backblaze_columns(header)
        all_columns.extend(column for column in header if column not in all_columns)
    smart_cols = [c for c in all_columns if c.startswith("smart_")]

    _progress(5, f"Pass 1/2: Streaming inspection (chunk size {eff_chunk_size:,})")

    total_records = 0
    missing_values_total = 0
    drive_fail_date: Dict[str, pd.Timestamp] = {}
    drive_last_date: Dict[str, pd.Timestamp] = {}
    chronological_chunks = True
    has_capacity = "capacity_bytes" in all_columns

    for f_idx, p_str in enumerate(file_paths):
        p = Path(p_str)
        for chunk in _iter_file_chunks(p, eff_chunk_size, selected_sheet=selected_sheet):
            processed_chunks += 1
            n = len(chunk)
            total_records += n
            missing_values_total += int(chunk.isna().sum().sum())

            # Find the last observation and first failure for each drive.
            dates = pd.to_datetime(chunk["date"], errors="coerce").dt.normalize()
            serials = chunk["serial_number"].astype(str).str.strip()
            failures = pd.to_numeric(chunk["failure"], errors="coerce")

            if dates.isna().any():
                raise ValueError("Invalid or missing observation date. Use ISO dates such as 2024-01-01.")
            valid_mask = dates.notna() & serials.ne("") & serials.ne("nan")
            if valid_mask.any():
                if not failures[valid_mask].isin([0, 1]).all():
                    raise ValueError("Failure labels must be 0 or 1 for dated drive observations.")
                sub = pd.DataFrame(
                    {"serial": serials[valid_mask], "date": dates[valid_mask], "fail": failures[valid_mask]}
                )
                for s_id, first, last in sub.groupby("serial")["date"].agg(["min", "max"]).itertuples():
                    earlier = drive_last_date.get(s_id)
                    if earlier is not None and first < earlier:
                        chronological_chunks = False
                    if earlier is None or last > earlier:
                        drive_last_date[s_id] = last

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

    _progress(42, "Preparing candidate SMART features")
    removed_features: List[Dict[str, str]] = []
    candidate_smart = smart_cols

    for meta_col in ["date", "serial_number", "datacenter", "cluster_id", "vault_id", "pod_id", "pod_slot_num"]:
        if meta_col in all_columns:
            removed_features.append(
                {"feature": meta_col, "reason": "Identifier/location metadata excluded from ML features"}
            )

    selected_features: List[str] = ["model"]
    if has_capacity:
        selected_features.append("capacity_bytes")
    selected_features.extend(candidate_smart)
    trend_columns = [feature for feature in KEY_SMART_RAW_FOR_LAGS if feature in candidate_smart] if chronological_chunks else []
    derived_columns = [f"{feature}_{suffix}" for feature in trend_columns for suffix in ("delta1", "roll3_mean")]
    selected_features.extend(derived_columns)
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
        pa.field("failure_date", pa.timestamp("us")),
        pa.field("last_observed_date", pa.timestamp("us")),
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
    pa_fields.extend(pa.field(col, pa.float32()) for col in derived_columns)
    target_schema = pa.schema(pa_fields)

    writer: Optional[pq.ParquetWriter] = None
    duplicate_records = 0
    post_fail_dropped = 0
    final_training_rows = 0
    failure_records = 0
    normal_records = 0
    horizon_positive_records = 0
    horizon_negative_records = 0
    date_min: Optional[pd.Timestamp] = None
    date_max: Optional[pd.Timestamp] = None
    latest_df_acc: Optional[pd.DataFrame] = None
    daily_counts: Dict[pd.Timestamp, list[int]] = {}
    previous = pd.DataFrame(columns=["serial_number", *trend_columns])
    seen_days: dict[str, int] = {}

    _progress(45, f"Pass 2/2: Streaming transform & Parquet write ({missing_strategy})")

    try:
        writer = pq.ParquetWriter(tmp_out_path, target_schema, compression="snappy")

        for f_idx, p_str in enumerate(file_paths):
            p = Path(p_str)
            for chunk in _iter_file_chunks(p, eff_chunk_size, selected_sheet=selected_sheet, usecols=pass2_usecols):
                processed_chunks += 1

                if "model" not in chunk.columns:
                    chunk["model"] = "UNKNOWN"
                chunk["date"] = pd.to_datetime(chunk["date"], errors="coerce").dt.normalize()
                chunk = chunk.dropna(subset=["date", "serial_number"])
                if len(chunk) == 0:
                    continue

                chunk["serial_number"] = chunk["serial_number"].astype(str).str.strip()
                chunk = chunk.loc[chunk["serial_number"].ne("") & chunk["serial_number"].ne("nan")].copy()
                chunk["model"] = chunk["model"].fillna("UNKNOWN").astype(str).str.strip()
                chunk["failure"] = pd.to_numeric(chunk["failure"], errors="coerce").fillna(0).astype(np.int8).clip(0, 1)

                if drop_duplicates:
                    keep = []
                    for serial, observed in chunk[["serial_number", "date"]].itertuples(index=False, name=None):
                        offset = (drive_last_date[serial].date() - observed.date()).days
                        bit = 1 << offset
                        observed_days = seen_days.get(serial, 0)
                        keep.append(not (observed_days & bit))
                        seen_days[serial] = observed_days | bit
                    duplicate_records += len(keep) - sum(keep)
                    chunk = chunk.loc[keep].copy()

                # Drop post-failure records (avoid target leakage)
                fail_dt_series = pd.to_datetime(chunk["serial_number"].map(drive_fail_date))
                post_fail_mask = fail_dt_series.notna() & (chunk["date"] > fail_dt_series)
                if post_fail_mask.any():
                    post_fail_dropped += int(post_fail_mask.sum())
                    chunk = chunk[~post_fail_mask].copy()
                    fail_dt_series = pd.to_datetime(chunk["serial_number"].map(drive_fail_date))

                if len(chunk) == 0:
                    continue

                chunk["failure"] = chunk["date"].eq(fail_dt_series).astype(np.int8)
                chunk["failure_date"] = pd.to_datetime(fail_dt_series)
                chunk["last_observed_date"] = pd.to_datetime(chunk["serial_number"].map(drive_last_date))
                chunk["target_will_fail"] = future_failure_labels(
                    chunk["date"], chunk["failure_date"], chunk["last_observed_date"], prediction_horizon_days
                )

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

                chunk, previous = _with_causal_features(
                    chunk, previous, trend_columns, missing_strategy == "causal_ffill"
                )
                if candidate_smart:
                    if missing_strategy == "zero":
                        chunk[candidate_smart] = chunk[candidate_smart].fillna(np.float32(0.0))
                    elif missing_strategy == "drop_rows":
                        chunk = chunk.dropna(subset=candidate_smart)
                    elif missing_strategy == "causal_ffill" and chronological_chunks:
                        other_smart = [col for col in candidate_smart if col not in trend_columns]
                        chunk = chunk.sort_values(["serial_number", "date"])
                        chunk[other_smart] = chunk.groupby("serial_number", sort=False)[other_smart].ffill()

                if len(chunk) == 0:
                    continue

                for column in pass2_usecols:
                    if column not in chunk:
                        chunk[column] = None

                # Accumulate counters
                n_out = len(chunk)
                final_training_rows += n_out
                f_cnt = int((chunk["failure"] == 1).sum())
                failure_records += f_cnt
                normal_records += int(n_out - f_cnt)
                horizon_positive_records += int((chunk["target_will_fail"] == 1).sum())
                horizon_negative_records += int((chunk["target_will_fail"] == 0).sum())
                daily = chunk.groupby(chunk["date"].dt.normalize())["failure"].agg(["size", "sum"])
                for day, observations, failures in daily.itertuples():
                    counts = daily_counts.setdefault(day, [0, 0])
                    counts[0] += int(observations)
                    counts[1] += int(failures)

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

    if final_training_rows == 0:
        raise ValueError("No usable telemetry rows remained after preprocessing. Check the source and missing-value strategy.")
    if tmp_out_path.exists():
        tmp_out_path.replace(out_path)

    # Write compact latest-per-drive Parquet for fast prediction & UI sync
    if latest_df_acc is not None and len(latest_df_acc) > 0:
        ordered_cols = [field.name for field in target_schema if field.name in latest_df_acc.columns]
        latest_df_acc[ordered_cols].to_parquet(latest_path, index=False)
        del latest_df_acc
    else:
        pd.DataFrame(columns=[f.name for f in target_schema]).to_parquet(latest_path, index=False)

    unique_drives = len(drive_last_date)
    imbalance_summary = {
        "raw_failure_records": failure_records,
        "raw_normal_records": normal_records,
        "raw_failure_rate_pct": round(100.0 * failure_records / max(final_training_rows, 1), 4),
        "horizon_positive_records": horizon_positive_records,
        "horizon_negative_records": horizon_negative_records,
        "unlabeled_records": final_training_rows - horizon_positive_records - horizon_negative_records,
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
        "daily_observations": [
            {"date": day.date().isoformat(), "observations": count, "failures": failures}
            for day, (count, failures) in sorted(daily_counts.items())
        ],
        "temporal_features": (
            "Per-drive lag deltas and rolling means over up to three observations"
            if derived_columns else "No rolling features because input was out of order across chunks or lacked key counters"
        ),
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
