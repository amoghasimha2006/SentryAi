from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
import hashlib
from pathlib import Path
from weakref import WeakValueDictionary
import logging
import shutil
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile, status
import pandas as pd
from sqlalchemy import or_, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.models import Dataset, DatasetProcessingRun, ModelVersion, Prediction, SystemSetting, TrainingRun, User
from app.db.session import get_db
from app.ml.ingestion import (
    check_csv_schemas,
    extract_zip_safely,
    get_excel_sheet_names,
    inspect_dataset_files,
    read_tabular_file,
)
from app.ml.memory import get_system_memory_info
from app.ml.fingerprints import dataset_digest, file_digest, payload_digest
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
logger = logging.getLogger(__name__)
_zip_upload_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

ALLOWED_DATASET_EXTENSIONS = (".csv", ".csv.gz", ".xlsx", ".xls", ".zip")


def _serialize_dataset(db: Session, ds: Dataset, reused: bool = False) -> DatasetResponse:
    latest_run = (
        db.query(DatasetProcessingRun)
        .filter(DatasetProcessingRun.dataset_id == ds.id)
        .order_by(DatasetProcessingRun.started_at.desc())
        .first()
    )
    training = db.query(TrainingRun).filter_by(dataset_id=ds.id)
    latest_training = training.order_by(TrainingRun.id.desc()).first()
    saved = training.filter(TrainingRun.status.in_(["completed", "partially_failed"])).order_by(TrainingRun.id.desc()).first()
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
        training_run_count=training.count(),
        latest_training_status=latest_training.status if latest_training else None,
        latest_training_at=latest_training.started_at if latest_training else None,
        saved_algorithms=(
            [name for name, model in (("LightGBM", saved.lgbm_model_version_id), ("Random Forest", saved.rf_model_version_id))
             if model is not None] if saved else []
        ),
        reused_dataset=reused,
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
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one dataset file (.csv, .xlsx, .xls, .zip) must be uploaded.")

    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Dataset name is required.")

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
    raw_digests: list[str] = []
    staged_paths: list[Path] = []

    async with AsyncExitStack() as locks:
        try:
            for number, up in enumerate(files):
                fname = Path(up.filename or "dataset.csv").name
                if not _is_allowed_dataset_file(fname):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Unsupported file type '{fname}'. "
                            "Dataset upload accepts .csv, .csv.gz, .xlsx, .xls, and .zip."
                        ),
                    )

                dest = original_dir / str(number) / fname
                dest.parent.mkdir()
                file_hash = hashlib.sha256()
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
                        file_hash.update(chunk)

                raw_digests.append(file_hash.hexdigest())
                uploaded_filenames.append(fname)
                staged_paths.append(dest)

            raw_hash = payload_digest(raw_digests)
            if all(path.suffix.lower() == ".zip" for path in staged_paths):
                # Hold this lock until registration commits, including on the first import.
                lock = _zip_upload_locks.setdefault(raw_hash, asyncio.Lock())
                await locks.enter_async_context(lock)
                existing = db.query(Dataset).filter(
                    Dataset.raw_file_hash == raw_hash, Dataset.source_format == "zip", Dataset.status != "failed",
                ).first()
                if existing and existing.file_paths_json and all(Path(path).is_file() for path in existing.file_paths_json):
                    shutil.rmtree(batch_dir, ignore_errors=True)
                    return _serialize_dataset(db, existing, reused=True)
                db.rollback()

            for number, dest in enumerate(staged_paths):
                fname = dest.name
                lower = fname.lower()

                if lower.endswith(".zip"):
                    detected_format = "zip"
                    csvs = await run_in_threadpool(extract_zip_safely, dest, extracted_dir / str(number))
                    extracted_csv_count += len(csvs)
                    processable_paths.extend(csvs)
                elif lower.endswith(".xlsx") or lower.endswith(".xls"):
                    detected_format = "xlsx" if lower.endswith(".xlsx") else "xls"
                    sheets = await run_in_threadpool(get_excel_sheet_names, dest)
                    if not sheets:
                        raise ValueError(f"Excel file '{fname}' contains no worksheets.")
                    sheet_names = sheets
                    selected_sheet = sheets[0]
                    processable_paths.append(str(dest))
                else:
                    processable_paths.append(str(dest))

            if not processable_paths:
                raise ValueError("No readable CSV or Excel data was found in the uploaded files.")

            existing = db.query(Dataset).filter(Dataset.raw_file_hash == raw_hash, Dataset.status != "failed").first()
            if existing and existing.selected_sheet == selected_sheet and all(
                Path(path).is_file() for path in existing.file_paths_json
            ):
                shutil.rmtree(batch_dir, ignore_errors=True)
                return _serialize_dataset(db, existing, reused=True)
            db.rollback()
            schema_info = await run_in_threadpool(check_csv_schemas, processable_paths)
            for path in processable_paths:
                header = await run_in_threadpool(read_tabular_file, Path(path), selected_sheet=selected_sheet, nrows=0)
                columns = header.columns
                missing = sorted({"date", "serial_number", "failure"} - set(columns))
                if missing:
                    raise ValueError(f"Missing required Backblaze columns: {', '.join(missing)}.")
            if selected_sheet is None:
                # CSV inspection and canonical hashing are independent reads.
                # Wait for both workers before handling an error or removing the staged files.
                inspection, canonical = await asyncio.gather(
                    run_in_threadpool(inspect_dataset_files, processable_paths),
                    run_in_threadpool(dataset_digest, processable_paths, None),
                    return_exceptions=True,
                )
                if isinstance(inspection, BaseException):
                    raise inspection
            else:
                inspection = await run_in_threadpool(inspect_dataset_files, processable_paths, selected_sheet=selected_sheet)
                canonical = await run_in_threadpool(dataset_digest, processable_paths, selected_sheet)
            if not inspection["row_count"]:
                raise ValueError("The dataset contains no records.")
            if isinstance(canonical, BaseException):
                raise canonical
            inspection["extracted_filenames"] = [Path(p).name for p in processable_paths]
            inspection["schema_compatibility"] = {
                "compatible": schema_info.get("compatible", True),
                "strategy": schema_info.get("strategy", "exact_match"),
                "files_with_differences": schema_info.get("files_with_differences", []),
                "skipped_files": schema_info.get("skipped_files", []),
            }
        except HTTPException:
            shutil.rmtree(batch_dir, ignore_errors=True)
            raise
        except Exception as exc:
            logger.exception("Dataset upload validation failed")
            message = str(exc) if str(exc).startswith(("Missing required", "The dataset contains")) else (
                "The ZIP archive is invalid or contains unsupported entries."
                if detected_format == "zip" else "The file could not be parsed. Check the worksheet and column formatting."
            )
            failed = Dataset(
                name=clean_name, status="failed", filenames_json=uploaded_filenames,
                file_paths_json=processable_paths, source_format=detected_format,
                file_size_bytes=total_size, uploaded_by=current_user.id, error_message=message,
            )
            db.add(failed)
            db.commit()
            raise HTTPException(status_code=400, detail={
                "code": "DATASET_VALIDATION_FAILED", "message": message, "stage": "validation",
                "dataset_id": failed.id, "training_run_id": None, "timestamp": failed.created_at.isoformat(),
                "suggested_action": "Check the required fields and upload a corrected dataset.",
            }) from exc

        existing = db.query(Dataset).filter(Dataset.canonical_fingerprint == canonical).first()
        if existing:
            if not existing.file_paths_json or any(not Path(path).is_file() for path in existing.file_paths_json):
                existing.file_paths_json = processable_paths
                existing.selected_sheet = selected_sheet
                existing.sheet_names_json = sheet_names
                existing.source_format = detected_format
                existing.raw_file_hash = raw_hash
                db.commit()
            else:
                shutil.rmtree(batch_dir, ignore_errors=True)
            return _serialize_dataset(db, existing, reused=True)

        ds = Dataset(
            name=clean_name,
            description=description.strip() if description else None,
            filenames_json=uploaded_filenames,
            raw_file_hash=raw_hash,
            canonical_fingerprint=canonical,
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
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.query(Dataset).filter(Dataset.canonical_fingerprint == canonical).first()
            if existing is None:
                raise
            shutil.rmtree(batch_dir, ignore_errors=True)
            return _serialize_dataset(db, existing, reused=True)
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
    csv_path = generate_backblaze_sample_csv(
        str(sample_dir / "backblaze_sample_30d.csv"), unconfirmed_degradation_drives=4
    )
    file_size = Path(csv_path).stat().st_size
    inspection = inspect_dataset_files([csv_path])
    canonical = dataset_digest([csv_path], None)
    existing = db.query(Dataset).filter_by(canonical_fingerprint=canonical).first()
    if existing:
        shutil.rmtree(sample_dir, ignore_errors=True)
        return _serialize_dataset(db, existing, reused=True)

    ds = Dataset(
        name=f"Backblaze-Schema Sample Fleet ({uuid4().hex[:4]})",
        description=(
            "Generated Backblaze-format SMART sample dataset for pipeline verification and demonstration. "
            "Replace with official Backblaze Hard Drive Stats CSVs or ZIP archives for production analysis."
        ),
        filenames_json=["backblaze_sample_30d.csv"],
        raw_file_hash=payload_digest([file_digest(csv_path)]),
        canonical_fingerprint=canonical,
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
    if payload.sheet_name == ds.selected_sheet:
        return _serialize_dataset(db, ds)
    if db.query(DatasetProcessingRun.id).filter_by(dataset_id=ds.id).first():
        raise HTTPException(status_code=409, detail="Upload the worksheet separately to preserve this dataset's processing history.")

    try:
        inspection = inspect_dataset_files(list(ds.file_paths_json), selected_sheet=payload.sheet_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to inspect sheet '{payload.sheet_name}': {exc}")

    canonical = dataset_digest(list(ds.file_paths_json), payload.sheet_name)
    equivalent = db.query(Dataset).filter(Dataset.canonical_fingerprint == canonical, Dataset.id != ds.id).first()
    if equivalent:
        return _serialize_dataset(db, equivalent)
    ds.canonical_fingerprint = canonical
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
    offset: int = Query(default=0, ge=0),
    sheet: Optional[str] = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = db.query(Dataset).filter(Dataset.id == dataset_id).first()
    if not ds or not ds.file_paths_json:
        raise HTTPException(status_code=404, detail="Dataset or source files not found.")

    paths = [Path(path) for path in ds.file_paths_json]
    if any(not path.is_file() for path in paths):
        raise HTTPException(status_code=404, detail="Dataset file no longer exists on disk.")

    active_sheet = sheet or ds.selected_sheet
    remaining_offset = offset
    remaining_rows = limit + 1
    parts = []
    columns = []
    for path in paths:
        if path.suffix.lower() in {".xlsx", ".xls"}:
            batches = [pd.read_excel(
                path, sheet_name=active_sheet or 0, nrows=remaining_rows,
                skiprows=lambda row: 0 < row <= remaining_offset,
            )]
            remaining_offset = 0
        else:
            batches = pd.read_csv(path, chunksize=10_000)
        for batch in batches:
            if not columns:
                columns = batch.columns.tolist()
            skipped = min(remaining_offset, len(batch))
            remaining_offset -= skipped
            part = batch.iloc[skipped : skipped + remaining_rows]
            if len(part):
                parts.append(part)
                remaining_rows -= len(part)
            if remaining_rows == 0:
                break
        if remaining_rows == 0:
            break
    df = pd.concat(parts, ignore_index=True).iloc[:limit] if parts else pd.DataFrame(columns=columns)
    df = df.astype(object).where(pd.notna(df), None)
    return DatasetPreviewResponse(
        dataset_id=ds.id,
        selected_sheet=active_sheet,
        sheet_names=ds.sheet_names_json or [],
        columns=list(df.columns),
        rows=df.to_dict(orient="records"),
        total_preview_rows=len(df),
        offset=offset,
        has_more=remaining_rows == 0,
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
    if cfg.selected_sheet and cfg.selected_sheet != ds.selected_sheet:
        raise HTTPException(status_code=409, detail="Select and validate the worksheet before preprocessing.")

    run = DatasetProcessingRun(
        dataset_id=ds.id,
        status="queued",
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
    confirm: bool = Query(default=False),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not confirm:
        raise HTTPException(status_code=400, detail="Confirm dataset deletion before continuing.")
    dataset = db.query(Dataset).filter(Dataset.id == dataset_id)
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        dataset = dataset.with_for_update()
    ds = dataset.first()
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    if db.query(DatasetProcessingRun.id).filter(
        DatasetProcessingRun.dataset_id == dataset_id, DatasetProcessingRun.status.in_(["queued", "running"])
    ).first():
        raise HTTPException(status_code=409, detail="Wait for preprocessing to finish before deleting this dataset.")
    runs = db.query(TrainingRun.id).filter_by(dataset_id=dataset_id)
    if runs.filter(TrainingRun.status.in_(["queued", "running"])).first():
        raise HTTPException(status_code=409, detail="Wait for model training to finish before deleting this dataset.")
    has_training_results = runs.filter(or_(
        TrainingRun.status != "failed",
        TrainingRun.lgbm_model_version_id.is_not(None),
        TrainingRun.rf_model_version_id.is_not(None),
    )).first()
    if (
        has_training_results
        or db.query(ModelVersion.id).filter_by(dataset_id=dataset_id).first()
        or db.query(Prediction.id).filter_by(dataset_id=dataset_id).first()
    ):
        raise HTTPException(status_code=409, detail="This dataset has saved training results or predictions and cannot be removed.")
    db.delete(ds)
    db.commit()
