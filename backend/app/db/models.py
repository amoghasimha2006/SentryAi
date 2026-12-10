from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="engineer", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    filenames_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    raw_file_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    canonical_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    file_paths_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    source_format: Mapped[str] = mapped_column(String(16), default="csv", nullable=False)
    total_files: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    extracted_csv_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sheet_names_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    selected_sheet: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    inspection_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    column_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", nullable=False, index=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    processing_runs = relationship("DatasetProcessingRun", back_populates="dataset", cascade="all, delete-orphan")


class DatasetProcessingRun(Base):
    __tablename__ = "dataset_processing_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_stage: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    total_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_columns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    missing_values_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failure_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    normal_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unique_drives: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    date_range_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    date_range_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    selected_features_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    removed_features_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    outlier_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    imbalance_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    final_training_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    report_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    dataset = relationship("Dataset", back_populates="processing_runs")


class Drive(Base):
    __tablename__ = "drives"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    serial_number: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    model: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    capacity_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    datacenter: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cluster_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pod_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pod_slot_num: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    first_observed_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    last_observed_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    observed_failure: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    failure_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    latest_dataset_id: Mapped[Optional[int]] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    observations = relationship("SmartObservation", back_populates="drive", cascade="all, delete-orphan")
    predictions = relationship("Prediction", back_populates="drive", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="drive", cascade="all, delete-orphan")
    recommendations = relationship("MaintenanceRecommendation", back_populates="drive", cascade="all, delete-orphan")


class ObservationColumns:
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    drive_id: Mapped[int] = mapped_column(ForeignKey("drives.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    observed_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    failure: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Key commonly monitored SMART raw counters for fast indexing/filtering
    smart_5_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_9_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_187_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_188_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_194_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_197_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smart_198_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Complete dictionary of observed SMART normalized/raw attributes
    smart_attributes_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    drive_metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class SmartObservation(ObservationColumns, Base):
    __tablename__ = "smart_observations"

    drive = relationship("Drive", back_populates="observations")

    __table_args__ = (
        UniqueConstraint("drive_id", "observed_date", "dataset_id", name="uq_drive_date_dataset"),
        Index("ix_smart_obs_drive_date", "drive_id", "observed_date"),
    )


class ProcessingObservation(ObservationColumns, Base):
    __tablename__ = "processing_observations"

    processing_run_id: Mapped[int] = mapped_column(
        ForeignKey("dataset_processing_runs.id", ondelete="CASCADE"), nullable=False
    )
    __table_args__ = (
        UniqueConstraint("processing_run_id", "drive_id", "observed_date", name="uq_processing_drive_date"),
    )


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_tag: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    dataset_id: Mapped[Optional[int]] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True)
    processing_run_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("dataset_processing_runs.id", ondelete="SET NULL"), nullable=True
    )
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    artifact_checksum: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="trained", nullable=False)
    selected_features_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    feature_importance_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    global_shap_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    metrics_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    validation_strategy: Mapped[str] = mapped_column(String(255), nullable=False)
    prediction_horizon_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TrainingRun(Base):
    __tablename__ = "training_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    processing_run_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("dataset_processing_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_stage: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    config_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    active_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    diagnostics_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    lgbm_model_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True
    )
    rf_model_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL"), nullable=True
    )
    recommended_algorithm: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    comparison_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    drive_id: Mapped[int] = mapped_column(ForeignKey("drives.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[Optional[int]] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True)
    prediction_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    failure_probability: Mapped[float] = mapped_column(Float, nullable=False)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    risk_category: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    prediction_horizon_days: Mapped[int] = mapped_column(Integer, default=14, nullable=False)
    top_contributing_features_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    shap_values_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False)
    observation_metadata_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    drive = relationship("Drive", back_populates="predictions")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    drive_id: Mapped[int] = mapped_column(ForeignKey("drives.id", ondelete="CASCADE"), nullable=False, index=True)
    prediction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("predictions.id", ondelete="SET NULL"), nullable=True
    )
    serial_number: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_category: Mapped[str] = mapped_column(String(16), nullable=False)
    top_attributes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    drive = relationship("Drive", back_populates="alerts")


class MaintenanceRecommendation(Base):
    __tablename__ = "maintenance_recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    drive_id: Mapped[int] = mapped_column(ForeignKey("drives.id", ondelete="CASCADE"), nullable=False, index=True)
    prediction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("predictions.id", ondelete="SET NULL"), nullable=True
    )
    priority: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    action_summary: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    triggered_attributes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    drive = relationship("Drive", back_populates="recommendations")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    key: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    value_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    updated_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
