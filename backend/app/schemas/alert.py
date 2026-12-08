from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class AlertResponse(BaseModel):
    id: int
    drive_id: int
    prediction_id: Optional[int] = None
    serial_number: str
    risk_score: float
    risk_category: str
    top_attributes_json: List[Dict[str, Any]] = []
    recommended_action: str
    status: str
    is_demo: bool
    generated_at: datetime
    resolved_at: Optional[datetime] = None
    resolution_note: Optional[str] = None

    model_config = {"from_attributes": True}


class AlertResolveRequest(BaseModel):
    status: str = Field(..., pattern="^(acknowledged|resolved|active)$")
    resolution_note: Optional[str] = Field(default=None, max_length=500)


class RecommendationResponse(BaseModel):
    id: int
    drive_id: int
    serial_number: Optional[str] = None
    drive_model: Optional[str] = None
    risk_score: Optional[float] = None
    prediction_id: Optional[int] = None
    priority: str
    title: str
    action_summary: str
    rationale: str
    triggered_attributes_json: List[Dict[str, Any]] = []
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RecommendationStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(open|in_progress|completed|dismissed)$")
