from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ProcessingRunResponse(BaseModel):
    id: int
    dataset_id: int
    status: str
    progress_pct: int
    current_stage: Optional[str] = None
    total_records: int
    total_columns: int
    missing_values_count: int
    duplicate_records: int
    failure_records: int
    normal_records: int
    unique_drives: int
    date_range_start: Optional[date] = None
    date_range_end: Optional[date] = None
    selected_features_json: List[str] = []
    removed_features_json: List[Dict[str, Any]] = []
    outlier_summary_json: Dict[str, Any] = {}
    imbalance_summary_json: Dict[str, Any] = {}
    final_training_rows: int
    processed_file_path: Optional[str] = None
    report_json: Dict[str, Any] = {}
    error_message: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class DatasetResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    filenames_json: List[str] = []
    source_format: str = "csv"
    total_files: int
    extracted_csv_count: int = 0
    sheet_names_json: List[str] = []
    selected_sheet: Optional[str] = None
    inspection_summary_json: Dict[str, Any] = {}
    file_size_bytes: int
    row_count: int
    column_count: int
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    latest_processing_run: Optional[ProcessingRunResponse] = None
    training_run_count: int = 0
    latest_training_status: Optional[str] = None
    latest_training_at: Optional[datetime] = None
    saved_algorithms: List[str] = []
    reused_dataset: bool = False

    model_config = {"from_attributes": True}


class DatasetPreviewResponse(BaseModel):
    dataset_id: int
    selected_sheet: Optional[str] = None
    sheet_names: List[str] = []
    columns: List[str]
    rows: List[Dict[str, Any]]
    total_preview_rows: int
    offset: int = 0
    has_more: bool = False


class SelectSheetRequest(BaseModel):
    sheet_name: str = Field(..., min_length=1, max_length=120)


class PreprocessConfigRequest(BaseModel):
    missing_strategy: str = Field(default="median", pattern="^(causal_ffill|median|zero|drop_rows)$")
    missing_threshold: float = Field(default=0.60, ge=0.1, le=0.95)
    drop_duplicates: bool = True
    selected_sheet: Optional[str] = None
    chunk_size: Optional[int] = Field(default=100_000, ge=10_000, le=500_000)
