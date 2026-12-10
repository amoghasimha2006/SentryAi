from dataclasses import dataclass

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.models import Dataset, DatasetProcessingRun, ModelVersion, Prediction, ProcessingObservation, SmartObservation, TrainingRun
from app.db.session import get_db


@dataclass(frozen=True)
class ResultScope:
    dataset: Dataset | None = None
    run: TrainingRun | None = None
    model: ModelVersion | None = None
    processing_run: DatasetProcessingRun | None = None

    @property
    def observation_type(self):
        if self.processing_run and (self.processing_run.report_json or {}).get("observation_snapshot_version"):
            return ProcessingObservation
        return SmartObservation

    def observation_filters(self):
        if self.observation_type is ProcessingObservation:
            return (ProcessingObservation.processing_run_id == self.processing_run.id,)
        if self.dataset:
            return (SmartObservation.dataset_id == self.dataset.id,)
        return ()

    def predictions(self, query):
        if self.dataset is None:
            return query.filter(Prediction.model_version_id.in_(
                query.session.query(ModelVersion.id).filter(ModelVersion.is_active.is_(True))
            ))
        return query.filter(
            Prediction.dataset_id == self.dataset.id,
            Prediction.model_version_id == (self.model.id if self.model else -1),
        )


def get_result_scope(
    dataset_id: int | None = None,
    training_run_id: int | None = None,
    model_version_id: int | None = None,
    db: Session = Depends(get_db),
) -> ResultScope:
    if dataset_id is None:
        if training_run_id is not None or model_version_id is not None:
            raise HTTPException(400, "Select a dataset before selecting a run or model.")
        return ResultScope()
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "Dataset not found.")
    runs = db.query(TrainingRun).filter_by(dataset_id=dataset_id)
    if training_run_id is not None:
        run = runs.filter_by(id=training_run_id).first()
        if run is None:
            raise HTTPException(404, "Training run does not belong to this dataset.")
    else:
        run = runs.order_by(TrainingRun.id.desc()).first()
    processing_run = db.get(DatasetProcessingRun, run.processing_run_id) if run and run.processing_run_id else (
        db.query(DatasetProcessingRun).filter_by(dataset_id=dataset_id, status="completed")
        .order_by(DatasetProcessingRun.id.desc()).first()
    )
    if run is None or run.status not in {"completed", "partially_failed"}:
        if model_version_id is not None:
            raise HTTPException(404, "No published model exists for this training run.")
        return ResultScope(dataset, run, processing_run=processing_run)

    models = db.query(ModelVersion).filter(
        ModelVersion.id.in_([run.lgbm_model_version_id, run.rf_model_version_id]),
        ModelVersion.dataset_id == dataset_id, ModelVersion.status == "trained",
    ).all()
    if model_version_id is not None:
        selected = next((model for model in models if model.id == model_version_id), None)
        if selected is None:
            raise HTTPException(404, "Model does not belong to this training run.")
    else:
        selected = next((model for model in models if model.is_active), None) or next(
            (model for model in models if model.algorithm == run.recommended_algorithm), None
        )
    return ResultScope(dataset, run, selected, processing_run)
