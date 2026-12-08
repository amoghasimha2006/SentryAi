from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class SmartObservationResponse(BaseModel):
    id: int
    observed_date: date
    failure: int
    smart_5_raw: Optional[float] = None
    smart_9_raw: Optional[float] = None
    smart_187_raw: Optional[float] = None
    smart_188_raw: Optional[float] = None
    smart_194_raw: Optional[float] = None
    smart_197_raw: Optional[float] = None
    smart_198_raw: Optional[float] = None
    smart_attributes_json: Dict[str, Any] = {}

    model_config = {"from_attributes": True}


class PredictionResponse(BaseModel):
    id: int
    drive_id: int
    model_version_id: int
    prediction_date: date
    failure_probability: float
    risk_score: float
    risk_category: str
    prediction_horizon_days: int
    top_contributing_features_json: List[Dict[str, Any]] = []
    shap_values_json: Dict[str, Any] = {}
    explanation_text: str
    created_at: datetime

    model_config = {"from_attributes": True}


class DriveSummaryResponse(BaseModel):
    id: int
    serial_number: str
    model: str
    capacity_bytes: Optional[int] = None
    datacenter: Optional[str] = None
    cluster_id: Optional[str] = None
    pod_id: Optional[str] = None
    pod_slot_num: Optional[int] = None
    first_observed_date: Optional[date] = None
    last_observed_date: Optional[date] = None
    observed_failure: bool
    failure_date: Optional[date] = None
    risk_score: Optional[float] = None
    failure_probability: Optional[float] = None
    risk_category: Optional[str] = None
    prediction_horizon_days: Optional[int] = None
    top_contributing_features: List[Dict[str, Any]] = []
    recommended_action: Optional[str] = None


class DriveListResponse(BaseModel):
    items: List[DriveSummaryResponse]
    total: int
    page: int
    page_size: int


class DriveDetailResponse(BaseModel):
    drive: DriveSummaryResponse
    latest_prediction: Optional[PredictionResponse] = None
    observations: List[SmartObservationResponse] = []
    recommendations: List[Dict[str, Any]] = []
    alerts: List[Dict[str, Any]] = []
    limitations_note: str
