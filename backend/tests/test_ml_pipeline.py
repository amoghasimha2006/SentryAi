from pathlib import Path
import pandas as pd

from app.ml.preprocessing import preprocess_backblaze_dataset
from app.ml.predictor import score_latest_drive_observations
from app.ml.sample_data import generate_backblaze_sample_csv
from app.ml.splitting import drive_aware_chronological_split
from app.ml.training import train_and_evaluate_models


def test_full_ml_pipeline_no_leakage(tmp_path: Path):
    csv_path = generate_backblaze_sample_csv(
        str(tmp_path / "sample.csv"),
        num_drives=60,
        num_days=20,
        failure_drive_count=12,
        seed=7,
    )
    parquet_path = str(tmp_path / "processed.parquet")

    prep = preprocess_backblaze_dataset(
        file_paths=[csv_path],
        output_parquet_path=parquet_path,
        prediction_horizon_days=14,
    )
    assert prep.report["final_training_rows"] > 0
    assert prep.report["unique_drives"] == 60
    assert prep.report["failure_records"] == 12
    assert len(prep.selected_features) >= 8

    # Verify drive-aware chronological split has 0 overlapping serial numbers
    split = drive_aware_chronological_split(prep.dataframe, val_ratio=0.25)
    train_serials = set(split.train_df["serial_number"].unique())
    val_serials = set(split.val_df["serial_number"].unique())
    assert len(train_serials & val_serials) == 0
    assert len(val_serials) > 0

    # Train LightGBM + Random Forest
    outcome = train_and_evaluate_models(
        df=prep.dataframe,
        selected_features=prep.selected_features,
        artifacts_dir=str(tmp_path / "artifacts"),
        prediction_horizon_days=14,
        validation_split_ratio=0.25,
        lgbm_n_estimators=50,
        rf_n_estimators=50,
    )

    lgbm = outcome["lightgbm"]
    rf = outcome["random_forest"]
    assert Path(lgbm.artifact_path).exists()
    assert Path(rf.artifact_path).exists()
    assert 0.0 <= lgbm.metrics["roc_auc"] <= 1.0
    assert 0.0 <= lgbm.metrics["pr_auc"] <= 1.0
    assert len(lgbm.global_shap) > 0

    # Score latest observations
    scored = score_latest_drive_observations(lgbm.artifact_path, prep.dataframe)
    assert len(scored) == 60
    for item in scored:
        assert 0.0 <= item["risk_score"] <= 100.0
        assert item["risk_category"] in {"LOW", "MEDIUM", "HIGH"}
        assert len(item["top_contributing_features"]) > 0
