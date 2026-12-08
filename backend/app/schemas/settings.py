from pydantic import BaseModel, Field, model_validator


class RiskThresholdsUpdate(BaseModel):
    medium_min: float = Field(..., ge=5.0, le=90.0)
    high_min: float = Field(..., ge=10.0, le=99.0)
    prediction_horizon_days: int = Field(..., ge=1, le=90)

    @model_validator(mode="after")
    def validate_order(self) -> "RiskThresholdsUpdate":
        if self.medium_min >= self.high_min:
            raise ValueError("medium_min must be strictly less than high_min.")
        return self


class AlertPolicyUpdate(BaseModel):
    auto_generate_on_high_risk: bool
    deduplicate_unchanged: bool
