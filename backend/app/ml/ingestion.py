from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple
import zipfile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as arrow_csv

from app.ml.memory import estimate_dataset_memory

logger = logging.getLogger(__name__)

BACKBLAZE_KNOWN_COLUMNS = {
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

BACKBLAZE_KEY_SMART_COLUMNS = {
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


def extract_zip_safely(zip_path: Path, extract_dir: Path) -> List[str]:
    """
    Validate ZIP archive integrity, guard against Zip-Slip path traversal,
    and recursively extract CSV / CSV.GZ files from nested folders.
    Never executes any archive contents.
    """
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(f"'{zip_path.name}' is not a valid ZIP archive.")

    extract_dir.mkdir(parents=True, exist_ok=True)
    extract_root = extract_dir.resolve()
    byte_budget = min(int(shutil.disk_usage(extract_root).free * 0.6), 40 * 1024**3)
    members: dict[Path, zipfile.ZipInfo] = {}

    with zipfile.ZipFile(zip_path, "r") as zf:
        entries = zf.infolist()
        if len(entries) > 10_000:
            raise ValueError("Split the ZIP archive into smaller batches of fewer than 10,000 files.")
        for info in entries:
            # Skip directories and macOS resource fork metadata
            if info.is_dir():
                continue
            member_name = info.filename
            if "__MACOSX" in member_name or Path(member_name).name.startswith("._"):
                continue

            # Guard against symlinks in Unix-created ZIPs (mode 0120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ValueError(f"Security error: ZIP archive contains a symbolic link ('{member_name}').")

            # Zip-Slip path traversal protection
            target_path = (extract_root / member_name).resolve()
            if target_path == extract_root or not target_path.is_relative_to(extract_root):
                raise ValueError(f"Security error: illegal path traversal entry '{member_name}' in ZIP archive.")

            lower_name = target_path.name.lower()
            if lower_name.endswith(".csv") or lower_name.endswith(".csv.gz"):
                byte_budget -= info.file_size
                if byte_budget < 0:
                    raise ValueError("The extracted CSV files would exceed the available disk budget.")
                if target_path in members:
                    raise ValueError(f"ZIP archive contains duplicate CSV path '{member_name}'.")
                members[target_path] = info

        if not members:
            raise ValueError(f"ZIP archive '{zip_path.name}' does not contain any .csv or .csv.gz files.")

        def extract(target_path: Path) -> None:
            info = members[target_path]
            remaining = info.file_size
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target_path.open("xb") as dst:
                while chunk := src.read(1024 * 1024):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError(f"ZIP entry '{info.filename}' exceeds its declared size.")
                    dst.write(chunk)
            if remaining:
                raise ValueError(f"ZIP entry '{info.filename}' is incomplete.")

        # Member validation and the total disk budget are checked before any worker writes.
        pool = ThreadPoolExecutor(max_workers=min(len(members), 4))
        try:
            for _ in pool.map(extract, members):
                pass
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    return sorted(str(path) for path in members)


def get_excel_sheet_names(excel_path: Path) -> List[str]:
    suffix = excel_path.suffix.lower()
    engine = "openpyxl" if suffix == ".xlsx" else "xlrd"
    with pd.ExcelFile(excel_path, engine=engine) as workbook:
        return [str(s) for s in workbook.sheet_names]


def read_tabular_file(
    file_path: Path,
    selected_sheet: Optional[str] = None,
    nrows: Optional[int] = None,
) -> pd.DataFrame:
    suffix = file_path.suffix.lower()
    if suffix in {".xlsx", ".xls"}:
        engine = "openpyxl" if suffix == ".xlsx" else "xlrd"
        sheet = selected_sheet if selected_sheet else 0
        df = pd.read_excel(file_path, sheet_name=sheet, engine=engine, nrows=nrows)
    else:
        df = pd.read_csv(file_path, low_memory=False, nrows=nrows)

    df.columns = [str(c).strip() for c in df.columns]
    return df


def check_csv_schemas(file_paths: List[str]) -> Dict[str, Any]:
    """
    Inspect header schemas across multiple CSV files without loading data into RAM.
    Identifies compatible files vs files with differing or incompatible columns.
    """
    if not file_paths:
        return {"compatible": True, "strategy": "single_file", "compatible_paths": [], "skipped_files": []}

    file_cols: List[Tuple[str, List[str]]] = []
    for p_str in file_paths:
        p = Path(p_str)
        if p.suffix.lower() in {".xlsx", ".xls"}:
            return {
                "compatible": True,
                "strategy": "excel_workbook",
                "compatible_paths": file_paths,
                "skipped_files": [],
                "files_with_differences": [],
            }
        header_df = pd.read_csv(p, nrows=0)
        cols = [str(c).strip() for c in header_df.columns]
        file_cols.append((p_str, cols))

    base_set = set(file_cols[0][1])
    compatible_paths: List[str] = []
    skipped_files: List[Dict[str, str]] = []
    diff_files: List[str] = []

    # Check if dataset looks like Backblaze telemetry (at least one file has date & serial_number)
    has_bb_core = any({"date", "serial_number"}.issubset(set(c)) for _, c in file_cols)

    for p_str, cols in file_cols:
        cset = set(cols)
        if has_bb_core and not {"date", "serial_number"}.issubset(cset):
            skipped_files.append({"file": Path(p_str).name, "reason": "Missing core Backblaze columns (date, serial_number)"})
            continue
        if cset != base_set:
            diff_files.append(Path(p_str).name)
        compatible_paths.append(p_str)

    if not compatible_paths:
        # Fall back to all paths if none matched Backblaze core (generic tabular dataset)
        compatible_paths = list(file_paths)
        skipped_files = []

    strategy = "exact_match" if not diff_files else "superset_union_safe"
    return {
        "compatible": len(skipped_files) == 0,
        "strategy": strategy,
        "compatible_paths": compatible_paths,
        "skipped_files": skipped_files,
        "files_with_differences": diff_files,
    }


def load_dataset_dataframe(
    file_paths: List[str],
    selected_sheet: Optional[str] = None,
    nrows_per_file: Optional[int] = None,
) -> pd.DataFrame:
    frames: List[pd.DataFrame] = []
    for p_str in file_paths:
        p = Path(p_str)
        if not p.exists():
            raise FileNotFoundError(f"Dataset file not found: {p_str}")
        df = read_tabular_file(p, selected_sheet=selected_sheet, nrows=nrows_per_file)
        if len(df.columns) > 0:
            # Memory-efficient downcast for numeric SMART columns when combining multi-CSV archives
            if len(file_paths) > 1:
                float_cols = df.select_dtypes(include=["float64"]).columns
                if len(float_cols) > 0:
                    df[float_cols] = df[float_cols].astype("float32")
            frames.append(df)

    if not frames:
        raise ValueError("No readable tabular data found in uploaded files.")

    if len(frames) == 1:
        return frames[0]
    return pd.concat(frames, ignore_index=True, sort=False)


def _classify_column_role(col_name: str, series: pd.Series) -> str:
    lower = col_name.lower()
    if lower == "failure":
        return "target"
    if lower in {"serial_number"}:
        return "identifier"
    if lower == "date" or pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if lower == "date":
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        return "numerical"
    # Check if string column parses cleanly as date
    if series.dtype == object and lower in {"date", "timestamp", "observed_date"}:
        return "datetime"
    return "categorical"


def _csv_drive_counts(path: Path) -> tuple[int, int, set[str], set[str]]:
    """Scan only the two fleet columns, without loading the SMART matrix."""
    total_rows = failed_rows = 0
    all_drives: set[str] = set()
    failed_drives: set[str] = set()
    options = arrow_csv.ConvertOptions(
        include_columns=["serial_number", "failure"],
        column_types={"serial_number": pa.string(), "failure": pa.float64()},
        strings_can_be_null=True,
    )
    options.null_values = [*options.null_values, "<NA>", "None"]
    with arrow_csv.open_csv(
        str(path), read_options=arrow_csv.ReadOptions(block_size=4 * 1024**2),
        parse_options=arrow_csv.ParseOptions(newlines_in_values=True), convert_options=options,
    ) as batches:
        for batch in batches:
            serials = pc.utf8_trim_whitespace(batch[0])
            failures = pc.equal(batch[1], 1)
            total_rows += batch.num_rows
            failed_rows += pc.sum(failures).as_py() or 0
            all_drives.update(pc.drop_null(pc.unique(serials)).to_pylist())
            failed_drives.update(pc.drop_null(pc.unique(pc.filter(serials, failures))).to_pylist())
    return total_rows, failed_rows, all_drives, failed_drives


def inspect_dataset_files(
    file_paths: List[str],
    selected_sheet: Optional[str] = None,
    max_inspect_rows: int = 10_000,
) -> Dict[str, Any]:
    """
    Inspect uploaded CSV / Excel / extracted ZIP CSVs in a memory-efficient manner.
    - Detailed column profiles use up to `max_inspect_rows` records.
    - Exact row and drive totals use a projected scan across all files.
    """
    inspected_rows = 0
    missing_values_total = 0
    infinite_values_total = 0
    duplicate_rows_total = 0
    invalid_date_rows = 0

    col_missing: Dict[str, int] = {}
    sample_df: Optional[pd.DataFrame] = None
    all_columns: List[str] = []

    first_workbook: Optional[pd.DataFrame] = None
    for p_str in file_paths:
        remaining = max_inspect_rows - inspected_rows
        if remaining <= 0:
            break
        p = Path(p_str)
        suffix = p.suffix.lower()
        if suffix in {".xlsx", ".xls"}:
            workbook = read_tabular_file(p, selected_sheet=selected_sheet)
            if p_str == file_paths[0]:
                first_workbook = workbook
            chunks = [workbook.head(remaining)]
        else:
            chunks = pd.read_csv(p, low_memory=False, nrows=remaining, chunksize=min(50_000, remaining))

        for chunk in chunks:
            chunk.columns = [str(c).strip() for c in chunk.columns]
            if sample_df is None:
                sample_df = chunk.head(200).copy()
                all_columns = list(chunk.columns)

            n = len(chunk)
            inspected_rows += n
            missing_values_total += int(chunk.isna().sum().sum())

            for c in chunk.columns:
                col_missing[c] = col_missing.get(c, 0) + int(chunk[c].isna().sum())

            num_chunk = chunk.select_dtypes(include=[np.number])
            if not num_chunk.empty:
                infinite_values_total += int(np.isinf(num_chunk.to_numpy(dtype=float, copy=False)).sum())

            if "serial_number" in chunk.columns and "date" in chunk.columns:
                duplicate_rows_total += int(chunk.duplicated(subset=["serial_number", "date"]).sum())
                parsed_dates = pd.to_datetime(chunk["date"], errors="coerce")
                invalid_date_rows += int(parsed_dates.isna().sum())
            else:
                duplicate_rows_total += int(chunk.duplicated().sum())

    if sample_df is None:
        raise ValueError("Uploaded dataset is empty.")

    col_set = set(all_columns)
    # Fast exact count across ALL files using only serial_number & failure
    total_rows = 0
    failed_rows = 0
    failed_drives_set: set[str] = set()
    all_drives_set: set[str] = set()

    scan_cols = {"serial_number", "failure"} & col_set
    for number, p_str in enumerate(file_paths):
        p = Path(p_str)
        if p.suffix.lower() in {".xlsx", ".xls"}:
            workbook = first_workbook if number == 0 else read_tabular_file(p, selected_sheet=selected_sheet)
            chunks = [workbook]
        elif scan_cols:
            try:
                rows, failures, serials, failed_serials = _csv_drive_counts(p)
            except (pa.ArrowInvalid, pa.ArrowNotImplementedError, KeyError):
                # Keep the permissive parser for nonstandard headers or failure labels.
                chunks = pd.read_csv(
                    p, usecols=lambda name: str(name).strip() in scan_cols,
                    dtype=str, chunksize=100_000, low_memory=False,
                )
            else:
                total_rows += rows
                failed_rows += failures
                all_drives_set.update(serials)
                failed_drives_set.update(failed_serials)
                continue
        else:
            with p.open("rb") as source:
                total_rows += max(0, sum(1 for _ in source) - 1)
            continue

        for chunk in chunks:
            chunk.columns = [str(c).strip() for c in chunk.columns]
            total_rows += len(chunk)
            if "serial_number" in chunk.columns:
                serials = chunk["serial_number"].dropna().astype(str).str.strip()
                all_drives_set.update(serials.tolist())
                if "failure" in chunk.columns:
                    failure_mask = pd.to_numeric(chunk["failure"], errors="coerce") == 1
                    failed_rows += int(failure_mask.sum())
                    failed_drives_set.update(serials[failure_mask].tolist())

    smart_detected = [c for c in all_columns if c.lower().startswith("smart_")]
    known_bb_detected = sorted(col_set & (BACKBLAZE_KNOWN_COLUMNS | BACKBLAZE_KEY_SMART_COLUMNS))
    backblaze_detected = bool(
        {"date", "serial_number"}.issubset(col_set) and (len(smart_detected) > 0 or "failure" in col_set)
    )

    column_profiles: List[Dict[str, Any]] = []
    for c in all_columns:
        miss_cnt = col_missing.get(c, 0)
        miss_pct = round(100.0 * miss_cnt / max(inspected_rows, 1), 2)
        role = _classify_column_role(c, sample_df[c]) if c in sample_df.columns else "unknown"
        dtype_str = str(sample_df[c].dtype) if c in sample_df.columns else "unknown"
        column_profiles.append(
            {
                "name": c,
                "dtype": dtype_str,
                "role": role,
                "missing_count": miss_cnt,
                "missing_pct": miss_pct,
            }
        )

    healthy_drives = max(0, len(all_drives_set - failed_drives_set))
    memory_profile = estimate_dataset_memory(file_paths, row_count=total_rows, column_count=len(all_columns))

    return {
        "row_count": total_rows,
        "inspected_sample_rows": inspected_rows,
        "column_count": len(all_columns),
        "missing_values_count": missing_values_total,
        "duplicate_rows_count": duplicate_rows_total,
        "infinite_values_count": infinite_values_total,
        "invalid_rows_count": invalid_date_rows,
        "failed_drives_count": len(failed_drives_set),
        "healthy_drives_count": healthy_drives,
        "failed_observations_count": failed_rows,
        "unique_drives_count": len(all_drives_set),
        "backblaze_detected": backblaze_detected,
        "target_column": "failure" if "failure" in col_set else None,
        "smart_columns_count": len(smart_detected),
        "backblaze_columns_detected": known_bb_detected,
        "column_profiles": column_profiles,
        "memory_profile": memory_profile,
    }
