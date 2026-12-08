from __future__ import annotations

from pathlib import Path
import shutil
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile, status
import pandas as pd
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.models import Dataset, DatasetProcessingRun, SystemSetting, User
from app.db.session import get_db
from app.ml.ingestion import (
    check_csv_schemas,
    extract_zip_safely,
    get_excel_sheet_names,
    inspect_dataset_files,
    read_tabular_file,
)
from app.ml.memory import get_system_memory_info
from app.ml.sample_data import generate_backblaze_sample_csv
from app.schemas.dataset import (
    DatasetPreviewResponse,
    DatasetResponse,
    PreprocessConfigRequest,
    ProcessingRunResponse,
    SelectSheetRequest,
)
from app.services.dataset_service import start_preprocessing_background

router = APIRouter(prefix="/datasets", tags=["Datasets"])

ALLOWED_DATASET_EXTENSIONS = (".csv", ".csv.gz", ".xlsx", ".xls", ".zip")


def _serialize_dataset(db: Session, ds: Dataset) -> DatasetResponse:
    latest_run = (
        db.query(DatasetProcessingRun)
        .filter(DatasetProcessingRun.dataset_id == ds.id)
        .order_by(DatasetProcessingRun.started_at.desc())
        .first()
    )
    return DatasetResponse(
        id=ds.id,
        name=ds.name,
        description=ds.description,
        filenames_json=ds.filenames_json or [],
        source_format=ds.source_format or "csv",
        total_files=ds.total_files,
        extracted_csv_count=ds.extracted_csv_count or 0,
        sheet_names_json=ds.sheet_names_json or [],
        selected_sheet=ds.selected_sheet,
        inspection_summary_json=ds.inspection_summary_json or {},
        file_size_bytes=ds.file_size_bytes,
        row_count=ds.row_count,
        column_count=ds.column_count,
        status=ds.status,
        error_message=ds.error_message,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
        latest_processing_run=ProcessingRunResponse.model_validate(latest_run) if latest_run else None,
    )


def _is_allowed_dataset_file(filename: str) -> bool:
    lower = filename.lower()
    return any(lower.endswith(ext) for ext in ALLOWED_DATASET_EXTENSIONS)


@router.get("/system-memory")
def get_memory_status(_current_user: User = Depends(get_current_user)):
    return get_system_memory_info()


@router.get("", response_model=List[DatasetResponse])
def list_datasets(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    datasets = db.query(Dataset).order_by(Dataset.created_at.desc()).all()
    return [_serialize_dataset(db, d) for d in datasets]


@router.post("/upload", response_model=DatasetResponse, status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    files: List[UploadFile] = File(...),
    name: str = Form(...),
    description: Optional[str] = Form(default=None),
    confirm_overwrite: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one dataset file (.csv, .xlsx, .xls, .zip) must be uploaded.")

    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Dataset name is required.")

    existing_ds = db.query(Dataset).filter(Dataset.name == clean_name).first()
    if existing_ds and not confirm_overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"A dataset named '{clean_name}' already exists. Confirm overwrite or choose a different name.",
        )

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    batch_dir = Path(settings.UPLOAD_DIR) / uuid4().hex[:12]
    original_dir = batch_dir / "original"
    extracted_dir = batch_dir / "extracted"
    original_dir.mkdir(parents=True, exist_ok=True)

    processable_paths: List[str] = []
    uploaded_filenames: List[str] = []
    sheet_names: List[str] = []
    selected_sheet: Optional[str] = None
    extracted_csv_count = 0
    total_size = 0
    detected_format = "csv"

    try:
        for up in files:
            fname = Path(up.filename or "dataset.csv").name
            if not _is_allowed_dataset_file(fname):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Unsupported file type '{fname}'. "
                        "Dataset upload accepts .csv, .csv.gz, .xlsx, .xls, and .zip. "
                        "(Use 'Upload Trained Model' for .joblib files.)"
                    ),
                )

            dest = original_dir / fname
            with open(dest, "wb") as out_f:
                while True:
                    chunk = await up.read(1024 * 1024)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Total upload exceeds {settings.MAX_UPLOAD_MB} MB limit.",
                        )
                    out_f.write(chunk)

            uploaded_filenames.append(fname)
            lower = fname.lower()

            if lower.endswith(".zip"):
                detected_format = "zip"
                csvs = extract_zip_safely(dest, extracted_dir / dest.stem)
                extracted_csv_count += len(csvs)
                processable_paths.extend(csvs)
            elif lower.endswith(".xlsx") or lower.endswith(".xls"):
                detected_format = "xlsx" if lower.endswith(".xlsx") else "xls"
                sheets = get_excel_sheet_names(dest)
                if not sheets:
                    raise ValueError(f"Excel file '{fname}' contains no worksheets.")
                sheet_names = sheets
                selected_sheet = sheets[0]
                processable_paths.append(str(dest))
            else:
                processable_paths.append(str(dest))

        if not processable_paths:
            raise ValueError("No readable CSV or Excel data was found in the uploaded files.")

        schema_info = check_csv_schemas(processable_paths)
        compatible_paths = schema_info.get("compatible_paths") or processable_paths
        inspection = inspect_dataset_files(compatible_paths, selected_sheet=selected_sheet)
        inspection["extracted_filenames"] = [Path(p).name for p in compatible_paths]
        inspection["schema_compatibility"] = {
            "compatible": schema_info.get("compatible", True),
            "strategy": schema_info.get("strategy", "exact_match"),
            "files_with_differences": schema_info.get("files_with_differences", []),
            "skipped_files": schema_info.get("skipped_files", []),
        }
        processable_paths = compatible_paths
    except HTTPException:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Dataset validation failed: {exc}")

    if existing_ds and confirm_overwrite:
        db.delete(existing_ds)
        db.commit()

    ds = Dataset(
        name=clean_name,
        description=description.strip() if description else None,
        filenames_json=uploaded_filenames,
        file_paths_json=processable_paths,
        source_format=detected_format,
        total_files=len(uploaded_filenames),
        extracted_csv_count=extracted_csv_count,
        sheet_names_json=sheet_names,
        selected_sheet=selected_sheet,
        inspection_summary_json=inspection,
        file_size_bytes=total_size,
        row_count=int(inspection["row_count"]),
        column_count=int(inspection["column_count"]),
        status="uploaded",
        uploaded_by=current_user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _serialize_dataset(db, ds)


@router.post("/load-sample", response_model=DatasetResponse, status_code=status.HTTP_201_CREATED)
def load_sample_backblaze_dataset(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Create a Backblaze-schema sample CSV dataset for testing and exploration when
    external Backblaze CSVs are not yet available.
    """
    settings = get_settings()
    sample_dir = Path(settings.UPLOAD_DIR) / f"sample_{uuid4().hex[:8]}"
    sample_dir.mkdir(parents=True, exist_ok=True)
    csv_path = generate_backblaze_sample_csv(str(sample_dir / "backblaze_sample_30d.csv"))
    file_size = Path(csv_path).stat().st_size
    inspection = inspect_dataset_files([csv_path])

    ds = Dataset(
        name=f"Backblaze-Schema Sample Fleet ({uuid4().hex[:4]})",
        description=(
            "Generated Backblaze-format SMART sample dataset for pipeline verification and demonstration. "
            "Replace with official Backblaze Hard Drive Stats CSVs or ZIP archives for production analysis."
        ),
        filenames_json=["backblaze_sample_30d.csv"],
        file_paths_json=[csv_path],
        source_format="csv",
        total_files=1,
        extracted_csv_count=0,
        sheet_names_json=[],
        selected_sheet=None,
        inspection_summary_json=inspection,
        file_size_bytes=file_size,
        row_count=int(inspection["row_count"]),
        column_count=int(inspection["column_count"]),
        status="uploaded",
        uploaded_by=current_user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _serialize_dataset(db, ds)


@router.get("/{dataset_id}", response_model=DatasetResponse)
def get_dataset(
    dataset_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    return _serialize_dataset(db, ds)


@router.post("/{dataset_id}/select-sheet", response_model=DatasetResponse)
def select_excel_sheet(
    dataset_id: int,
    payload: SelectSheetRequest,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    if ds.source_format not in {"xlsx", "xls"}:
        raise HTTPException(status_code=400, detail="Sheet selection is only applicable to Excel datasets.")
    if payload.sheet_name not in (ds.sheet_names_json or []):
        raise HTTPException(status_code=400, detail=f"Sheet '{payload.sheet_name}' not found in workbook.")

    try:
        inspection = inspect_dataset_files(list(ds.file_paths_json), selected_sheet=payload.sheet_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to inspect sheet '{payload.sheet_name}': {exc}")

    ds.selected_sheet = payload.sheet_name
    ds.inspection_summary_json = inspection
    ds.row_count = int(inspection["row_count"])
    ds.column_count = int(inspection["column_count"])
    db.commit()
    db.refresh(ds)
    return _serialize_dataset(db, ds)


@router.get("/{dataset_id}/preview", response_model=DatasetPreviewResponse)
def preview_dataset(
    dataset_id: int,
    limit: int = Query(default=25, ge=1, le=100),
    sheet: Optional[str] = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds or not ds.file_paths_json:
        raise HTTPException(status_code=404, detail="Dataset or source files not found.")

    first_path = Path(ds.file_paths_json[0])
    if not first_path.exists():
        raise HTTPException(status_code=404, detail="Dataset file no longer exists on disk.")

    active_sheet = sheet or ds.selected_sheet
    df = read_tabular_file(first_path, selected_sheet=active_sheet, nrows=limit)
    df = df.where(pd.notna(df), None)
    return DatasetPreviewResponse(
        dataset_id=ds.id,
        selected_sheet=active_sheet,
        sheet_names=ds.sheet_names_json or [],
        columns=list(df.columns),
        rows=df.to_dict(orient="records"),
        total_preview_rows=len(df),
    )


@router.post("/{dataset_id}/preprocess", response_model=ProcessingRunResponse, status_code=status.HTTP_202_ACCEPTED)
def start_preprocessing(
    dataset_id: int,
    payload: Optional[PreprocessConfigRequest] = Body(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")

    if ds.status == "preprocessing":
        raise HTTPException(status_code=409, detail="Preprocessing is already running for this dataset.")

    setting = db.query(SystemSetting).filter(SystemSetting.key == "risk_thresholds").first()
    horizon_days = int(setting.value_json.get("prediction_horizon_days", 14)) if setting else 14

    cfg = payload or PreprocessConfigRequest()
    if cfg.selected_sheet and ds.source_format in {"xlsx", "xls"}:
        ds.selected_sheet = cfg.selected_sheet

    run = DatasetProcessingRun(
        dataset_id=ds.id,
        status="pending",
        progress_pct=0,
        current_stage="Queued for preprocessing",
    )
    db.add(run)
    ds.status = "preprocessing"
    db.commit()
    db.refresh(run)

    start_preprocessing_background(
        ds.id,
        run.id,
        prediction_horizon_days=horizon_days,
        missing_strategy=cfg.missing_strategy,
        missing_threshold=cfg.missing_threshold,
        drop_duplicates=cfg.drop_duplicates,
        selected_sheet=cfg.selected_sheet or ds.selected_sheet,
        chunk_size=cfg.chunk_size,
    )
    return run


@router.get("/{dataset_id}/processing-runs", response_model=List[ProcessingRunResponse])
def list_processing_runs(
    dataset_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    runs = (
        db.query(DatasetProcessingRun)
        .filter(DatasetProcessingRun.dataset_id == dataset_id)
        .order_by(DatasetProcessingRun.started_at.desc())
        .all()
    )
    return runs


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    db.delete(ds)
    db.commit()
