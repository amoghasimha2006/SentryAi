from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator


class TrainingStartRequest(BaseModel):
    dataset_id: int
    force_retrain: bool = False
    prediction_horizon_days: int = Field(default=14, ge=1, le=90)
    validation_split_ratio: float = Field(default=0.2, ge=0.1, le=0.4)
    max_training_rows: Optional[int] = Field(default=500_000, ge=1_000, le=30_000_000)
    auto_activate_best: bool = True
    run_predictions_after: bool = True
    lgbm_n_estimators: int = Field(default=200, ge=50, le=1000)
    rf_n_estimators: int = Field(default=150, ge=50, le=500)


class ModelVersionResponse(BaseModel):
    id: int
    name: str
    algorithm: str
    version_tag: str
    dataset_id: Optional[int] = None
    processing_run_id: Optional[int] = None
    is_active: bool
    status: str
    selected_features_json: List[str] = []
    feature_importance_json: List[Dict[str, Any]] = []
    global_shap_json: List[Dict[str, Any]] = []
    metrics_json: Dict[str, Any] = {}
    validation_strategy: str
    prediction_horizon_days: int
    created_at: datetime

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def hide_legacy_explanations(self):
        if "evaluation_set" not in self.metrics_json:
            self.global_shap_json = []
        return self


class TrainingRunResponse(BaseModel):
    id: int
    dataset_id: int
    processing_run_id: Optional[int] = None
    status: str
    progress_pct: int
    current_stage: Optional[str] = None
    config_json: Dict[str, Any] = {}
    lgbm_model_version_id: Optional[int] = None
    rf_model_version_id: Optional[int] = None
    recommended_algorithm: Optional[str] = None
    comparison_summary_json: Dict[str, Any] = {}
    error_message: Optional[str] = None
    diagnostics: List[Dict[str, Any]] = []
    cache_hit: bool = False
    started_at: datetime
    completed_at: Optional[datetime] = None
    lgbm_model: Optional[ModelVersionResponse] = None
    rf_model: Optional[ModelVersionResponse] = None

    model_config = {"from_attributes": True}
