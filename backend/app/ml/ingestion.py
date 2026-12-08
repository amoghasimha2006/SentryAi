from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import zipfile

import numpy as np
import pandas as pd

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
    extracted_csvs: List[str] = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"Corrupted ZIP archive '{zip_path.name}' (failed CRC check on '{bad_member}').")

        for info in zf.infolist():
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
            if not str(target_path).startswith(str(extract_root)):
                raise ValueError(f"Security error: illegal path traversal entry '{member_name}' in ZIP archive.")

            lower_name = target_path.name.lower()
            if lower_name.endswith(".csv") or lower_name.endswith(".csv.gz"):
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                    while True:
                        buf = src.read(1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                extracted_csvs.append(str(target_path))

    if not extracted_csvs:
        raise ValueError(
            f"ZIP archive '{zip_path.name}' does not contain any .csv or .csv.gz files."
        )

    extracted_csvs.sort()
    return extracted_csvs


def get_excel_sheet_names(excel_path: Path) -> List[str]:
    suffix = excel_path.suffix.lower()
    engine = "openpyxl" if suffix == ".xlsx" else "xlrd"
    xl = pd.ExcelFile(excel_path, engine=engine)
    return [str(s) for s in xl.sheet_names]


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


def inspect_dataset_files(
    file_paths: List[str],
    selected_sheet: Optional[str] = None,
    max_inspect_rows: int = 100_000,
) -> Dict[str, Any]:
    """
    Inspect uploaded CSV / Excel / extracted ZIP CSVs in a memory-efficient manner.
    - Detailed 183-column profile is computed on up to `max_inspect_rows` streamed chunks.
    - Exact total rows, failed drives, and unique drives are counted across ALL files using
      a minimal 2-column (`serial_number`, `failure`) chunked scan (<20 MB RAM even for 25M+ rows).
    """
    inspected_rows = 0
    missing_values_total = 0
    infinite_values_total = 0
    duplicate_rows_total = 0
    invalid_date_rows = 0

    col_missing: Dict[str, int] = {}
    sample_df: Optional[pd.DataFrame] = None
    all_columns: List[str] = []

    stop_detailed = False
    for p_str in file_paths:
        if stop_detailed:
            break
        p = Path(p_str)
        suffix = p.suffix.lower()
        if suffix in {".xlsx", ".xls"}:
            chunks = [read_tabular_file(p, selected_sheet=selected_sheet)]
        else:
            chunks = pd.read_csv(p, low_memory=False, chunksize=50_000)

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

            if inspected_rows >= max_inspect_rows:
                stop_detailed = True
                break

    if sample_df is None:
        raise ValueError("Uploaded dataset is empty.")

    col_set = set(all_columns)
    # Fast exact count across ALL files using only serial_number & failure
    total_rows = 0
    failed_rows = 0
    failed_drives_set: set[str] = set()
    all_drives_set: set[str] = set()

    if len(file_paths) == 1 and Path(file_paths[0]).suffix.lower() in {".xlsx", ".xls"}:
        full_df = read_tabular_file(Path(file_paths[0]), selected_sheet=selected_sheet)
        total_rows = len(full_df)
        if "serial_number" in full_df.columns:
            serials = full_df["serial_number"].dropna().astype(str).str.strip()
            all_drives_set.update(serials.tolist())
            if "failure" in full_df.columns:
                f_vals = pd.to_numeric(full_df["failure"], errors="coerce").fillna(0)
                fail_mask = f_vals == 1
                failed_rows = int(fail_mask.sum())
                failed_drives_set.update(serials[fail_mask].tolist())
    else:
        scan_cols = [c for c in ["serial_number", "failure"] if c in col_set]
        for p_str in file_paths:
            p = Path(p_str)
            if scan_cols:
                for ch in pd.read_csv(p, usecols=lambda c: str(c).strip() in scan_cols, chunksize=100_000, low_memory=False):
                    ch.columns = [str(c).strip() for c in ch.columns]
                    total_rows += len(ch)
                    if "serial_number" in ch.columns:
                        serials = ch["serial_number"].dropna().astype(str).str.strip()
                        all_drives_set.update(serials.tolist())
                        if "failure" in ch.columns:
                            f_vals = pd.to_numeric(ch["failure"], errors="coerce").fillna(0)
                            fail_mask = f_vals == 1
                            failed_rows += int(fail_mask.sum())
                            failed_drives_set.update(serials[fail_mask].tolist())
            else:
                with open(p, "rb") as f:
                    total_rows += max(0, sum(1 for _ in f) - 1)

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
