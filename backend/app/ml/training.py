from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import gc
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import joblib
from lightgbm import LGBMClassifier
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from app.ml.explainability import compute_global_shap_importance
from app.ml.memory import get_system_memory_info
from app.ml.splitting import drive_aware_chronological_split

logger = logging.getLogger(__name__)


@dataclass
class TrainedModelResult:
    algorithm: str
    display_name: str
    version_tag: str
    artifact_path: str
    metadata_path: str
    metrics: Dict[str, Any]
    feature_importance: List[Dict[str, Any]]
    global_shap: List[Dict[str, Any]]
    selected_features: List[str]
    validation_strategy: str
    prediction_horizon_days: int


def load_training_dataframe_from_parquet(
    parquet_path: str,
    selected_features: List[str],
    max_training_rows: Optional[int] = 500_000,
    random_state: int = 42,
) -> tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Stream a preprocessed Parquet file row-group by row-group and construct a
    memory-safe, failure-preserving training DataFrame.
    - Preserves 100% of positive (`target_will_fail == 1`) records whenever possible.
    - Samples healthy (`0`) records proportionally across chronological row groups.
    - Enforces a RAM safety check if `max_training_rows is None` (Full dataset).
    """
    pf = pq.ParquetFile(parquet_path)
    available_cols = set(pf.schema_arrow.names)
    target_col = "target_will_fail" if "target_will_fail" in available_cols else "failure"
    needed_cols = list(dict.fromkeys(["serial_number", "date", target_col] + [c for c in selected_features if c in available_cols]))

    total_rows = 0
    total_pos = 0
    for rg_idx in range(pf.num_row_groups):
        t = pf.read_row_group(rg_idx, columns=[target_col])
        arr = t.column(0).to_numpy()
        total_rows += len(arr)
        total_pos += int(np.sum(arr == 1))

    total_neg = max(0, total_rows - total_pos)
    mem = get_system_memory_info()

    if max_training_rows is None:
        est_gb = (total_rows * max(len(needed_cols), 10) * 4) / (1024 ** 3)
        if est_gb > mem["available_ram_gb"] * 0.75:
            raise ValueError(
                f"Full-dataset in-memory training ({total_rows:,} rows, ~{est_gb:.2f} GiB) exceeds "
                f"safe available RAM ({mem['available_ram_gb']} GiB). "
                "Select 100,000, 500,000, or 1,000,000 records (with 100% failed-drive preservation) "
                "to train safely on this machine."
            )

    if max_training_rows is None or total_rows <= max_training_rows:
        df = pd.read_parquet(parquet_path, columns=needed_cols)
        pos_cnt = int((df[target_col] == 1).sum())
        neg_cnt = int(len(df) - pos_cnt)
        return df, {
            "total_records": total_rows,
            "selected_training_records": len(df),
            "healthy_records": neg_cnt,
            "failed_records": pos_cnt,
            "failure_percentage": round(100.0 * pos_cnt / max(len(df), 1), 4),
            "strategy": "full_dataset",
        }

    # Failure-preserving stratified chronological sampling
    pos_cap = min(total_pos, int(max_training_rows * 0.5))
    pos_keep_ratio = float(pos_cap / max(total_pos, 1)) if total_pos > 0 else 1.0
    neg_budget = max(1, max_training_rows - pos_cap)
    neg_keep_ratio = min(1.0, float(neg_budget / max(total_neg, 1)))

    rng = np.random.default_rng(random_state)
    sampled_parts: List[pd.DataFrame] = []

    for rg_idx in range(pf.num_row_groups):
        rg_df = pf.read_row_group(rg_idx, columns=needed_cols).to_pandas()
        pos_mask = rg_df[target_col] == 1
        pos_df = rg_df[pos_mask]
        neg_df = rg_df[~pos_mask]

        if len(pos_df) > 0:
            if pos_keep_ratio < 1.0:
                n_p = max(1, int(round(len(pos_df) * pos_keep_ratio)))
                pos_df = pos_df.sample(n=min(n_p, len(pos_df)), random_state=random_state + rg_idx)
            sampled_parts.append(pos_df)

        if len(neg_df) > 0:
            n_n = max(1, int(round(len(neg_df) * neg_keep_ratio)))
            if n_n < len(neg_df):
                idx = rng.choice(len(neg_df), size=n_n, replace=False)
                idx.sort()
                neg_df = neg_df.iloc[idx]
            sampled_parts.append(neg_df)

    df_out = pd.concat(sampled_parts, ignore_index=True) if sampled_parts else pd.DataFrame(columns=needed_cols)
    pos_cnt = int((df_out[target_col] == 1).sum())
    neg_cnt = int(len(df_out) - pos_cnt)

    return df_out, {
        "total_records": total_rows,
        "selected_training_records": len(df_out),
        "healthy_records": neg_cnt,
        "failed_records": pos_cnt,
        "failure_percentage": round(100.0 * pos_cnt / max(len(df_out), 1), 4),
        "strategy": "failure_preserving_chronological_stratified",
    }


def _build_preprocessor(selected_features: List[str]) -> ColumnTransformer:
    categorical_cols = [c for c in ["model"] if c in selected_features]
    numeric_cols = [c for c in selected_features if c not in categorical_cols]

    transformers = []
    if categorical_cols:
        transformers.append(
            (
                "cat",
                Pipeline(
                    steps=[
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        (
                            "encoder",
                            OrdinalEncoder(
                                handle_unknown="use_encoded_value",
                                unknown_value=-1,
                                dtype=np.float32,
                            ),
                        ),
                    ]
                ),
                categorical_cols,
            )
        )
    if numeric_cols:
        transformers.append(
            (
                "num",
                SimpleImputer(strategy="median"),
                numeric_cols,
            )
        )

    return ColumnTransformer(transformers=transformers, remainder="drop")


def _get_ordered_feature_names(selected_features: List[str]) -> List[str]:
    categorical_cols = [c for c in ["model"] if c in selected_features]
    numeric_cols = [c for c in selected_features if c not in categorical_cols]
    return categorical_cols + numeric_cols


def _downsample_curve(x_vals: np.ndarray, y_vals: np.ndarray, max_points: int = 50) -> list[tuple[float, float]]:
    if len(x_vals) <= max_points:
        indices = np.arange(len(x_vals))
    else:
        indices = np.linspace(0, len(x_vals) - 1, max_points, dtype=int)
    return [(round(float(x_vals[i]), 4), round(float(y_vals[i]), 4)) for i in indices]


def _evaluate_binary_classifier(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> Dict[str, Any]:
    y_pred = (y_prob >= threshold).astype(int)

    acc = float(accuracy_score(y_true, y_pred))
    prec = float(precision_score(y_true, y_pred, zero_division=0))
    rec = float(recall_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))

    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    false_alarm_rate = float(fp / max(fp + tn, 1))

    has_both_classes = len(np.unique(y_true)) > 1
    if has_both_classes:
        roc_auc = float(roc_auc_score(y_true, y_prob))
        pr_auc = float(average_precision_score(y_true, y_prob))
        fpr, tpr, _ = roc_curve(y_true, y_prob)
        p_curve, r_curve, _ = precision_recall_curve(y_true, y_prob)
        roc_points = [{"fpr": x, "tpr": y} for x, y in _downsample_curve(fpr, tpr)]
        pr_points = [{"recall": x, "precision": y} for x, y in _downsample_curve(r_curve, p_curve)]
    else:
        roc_auc = 0.0
        pr_auc = 0.0
        roc_points = []
        pr_points = []

    return {
        "accuracy": round(acc, 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1_score": round(f1, 4),
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
        "false_alarm_rate": round(false_alarm_rate, 4),
        "validation_samples": int(len(y_true)),
        "validation_positives": int(np.sum(y_true == 1)),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "roc_curve": roc_points,
        "pr_curve": pr_points,
    }


def _extract_feature_importance(pipeline: Pipeline, ordered_features: List[str]) -> List[Dict[str, Any]]:
    estimator = pipeline.named_steps["classifier"]
    raw_imp = getattr(estimator, "feature_importances_", np.zeros(len(ordered_features)))
    total = float(np.sum(raw_imp)) or 1.0
    items = [
        {
            "feature": f,
            "importance": round(float(val), 6),
            "normalized_pct": round(100.0 * float(val) / total, 2),
        }
        for f, val in zip(ordered_features, raw_imp)
    ]
    items.sort(key=lambda x: x["importance"], reverse=True)
    return items


def train_and_evaluate_models(
    df: pd.DataFrame,
    selected_features: List[str],
    artifacts_dir: str,
    prediction_horizon_days: int = 14,
    validation_split_ratio: float = 0.2,
    lgbm_n_estimators: int = 200,
    rf_n_estimators: int = 150,
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    """
    Train LightGBM (primary) and Random Forest (baseline) with strict drive-aware chronological validation.
    Saves reusable .joblib and .json artifacts for both models.
    """
    def _progress(pct: int, stage: str) -> None:
        if progress_callback:
            progress_callback(pct, stage)

    _progress(12, "Feature preparation")
    target_col = "target_will_fail" if "target_will_fail" in df.columns else "failure"
    valid_features = [f for f in selected_features if f in df.columns]
    if not valid_features:
        raise ValueError("No valid features available for model training.")

    _progress(20, "Train-test splitting (drive-aware chronological)")
    split = drive_aware_chronological_split(df, target_col=target_col, val_ratio=validation_split_ratio)
    train_df = split.train_df
    val_df = split.val_df

    X_train = train_df[valid_features].copy()
    y_train = train_df[target_col].astype(int).to_numpy()
    X_val = val_df[valid_features].copy()
    y_val = val_df[target_col].astype(int).to_numpy()
    del train_df, val_df
    gc.collect()

    if len(np.unique(y_train)) < 2:
        raise ValueError(
            "Training split contains only one class (no failure or no healthy samples). "
            "Upload a dataset containing both healthy and failed drive observations."
        )

    pos_count = int(np.sum(y_train == 1))
    neg_count = int(np.sum(y_train == 0))
    scale_pos_weight = float(neg_count / max(pos_count, 1))
    ordered_features = _get_ordered_feature_names(valid_features)

    timestamp_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(artifacts_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. LightGBM Classifier (Primary)
    _progress(32, "Model training (LightGBM Classifier)")
    lgbm_pipeline = Pipeline(
        steps=[
            ("preprocessor", _build_preprocessor(valid_features)),
            (
                "classifier",
                LGBMClassifier(
                    n_estimators=lgbm_n_estimators,
                    learning_rate=0.05,
                    num_leaves=31,
                    subsample=0.85,
                    colsample_bytree=0.85,
                    scale_pos_weight=scale_pos_weight,
                    random_state=42,
                    n_jobs=-1,
                    verbose=-1,
                ),
            ),
        ]
    )
    lgbm_pipeline.fit(X_train, y_train)
    _progress(45, "Model evaluation (LightGBM)")
    lgbm_probs = lgbm_pipeline.predict_proba(X_val)[:, 1]
    lgbm_metrics = _evaluate_binary_classifier(y_val, lgbm_probs)
    lgbm_metrics["train_samples"] = int(len(y_train))
    lgbm_metrics["train_positives"] = pos_count

    _progress(52, "Feature importance & SHAP calculation (LightGBM)")
    lgbm_importance = _extract_feature_importance(lgbm_pipeline, ordered_features)
    lgbm_shap = compute_global_shap_importance(lgbm_pipeline, X_val, ordered_features)

    _progress(58, "Model saving (LightGBM)")
    lgbm_version = f"lgbm_{timestamp_tag}"
    lgbm_artifact_path = str(out_dir / f"{lgbm_version}.joblib")
    lgbm_meta_path = str(out_dir / f"{lgbm_version}.json")

    joblib.dump(
        {
            "pipeline": lgbm_pipeline,
            "algorithm": "lightgbm",
            "version_tag": lgbm_version,
            "selected_features": valid_features,
            "ordered_features": ordered_features,
            "prediction_horizon_days": prediction_horizon_days,
            "validation_strategy": split.strategy_description,
            "metrics": lgbm_metrics,
        },
        lgbm_artifact_path,
    )
    if not Path(lgbm_artifact_path).exists() or Path(lgbm_artifact_path).stat().st_size == 0:
        raise IOError(f"Failed to save LightGBM model artifact to {lgbm_artifact_path}")
    with open(lgbm_meta_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "algorithm": "lightgbm",
                "version_tag": lgbm_version,
                "metrics": lgbm_metrics,
                "selected_features": valid_features,
                "feature_importance": lgbm_importance[:25],
                "global_shap": lgbm_shap[:25],
                "validation_strategy": split.strategy_description,
                "prediction_horizon_days": prediction_horizon_days,
            },
            f,
            indent=2,
        )

    lgbm_result = TrainedModelResult(
        algorithm="lightgbm",
        display_name="LightGBM Classifier",
        version_tag=lgbm_version,
        artifact_path=lgbm_artifact_path,
        metadata_path=lgbm_meta_path,
        metrics=lgbm_metrics,
        feature_importance=lgbm_importance,
        global_shap=lgbm_shap,
        selected_features=valid_features,
        validation_strategy=split.strategy_description,
        prediction_horizon_days=prediction_horizon_days,
    )

    # 2. Random Forest Classifier (Baseline Comparison)
    _progress(66, "Model training (Random Forest Classifier)")
    rf_max_samples = 0.6 if len(X_train) > 100_000 else None
    rf_pipeline = Pipeline(
        steps=[
            ("preprocessor", _build_preprocessor(valid_features)),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=rf_n_estimators,
                    max_depth=12 if len(X_train) > 100_000 else 14,
                    min_samples_leaf=3,
                    max_samples=rf_max_samples,
                    class_weight="balanced",
                    random_state=42,
                    n_jobs=-1,
                ),
            ),
        ]
    )
    rf_pipeline.fit(X_train, y_train)
    _progress(78, "Model evaluation (Random Forest)")
    rf_probs = rf_pipeline.predict_proba(X_val)[:, 1]
    rf_metrics = _evaluate_binary_classifier(y_val, rf_probs)
    rf_metrics["train_samples"] = int(len(y_train))
    rf_metrics["train_positives"] = pos_count

    _progress(84, "Feature importance & SHAP calculation (Random Forest)")
    rf_importance = _extract_feature_importance(rf_pipeline, ordered_features)
    rf_shap = compute_global_shap_importance(rf_pipeline, X_val, ordered_features)

    _progress(89, "Model saving (Random Forest)")
    rf_version = f"rf_{timestamp_tag}"
    rf_artifact_path = str(out_dir / f"{rf_version}.joblib")
    rf_meta_path = str(out_dir / f"{rf_version}.json")

    joblib.dump(
        {
            "pipeline": rf_pipeline,
            "algorithm": "random_forest",
            "version_tag": rf_version,
            "selected_features": valid_features,
            "ordered_features": ordered_features,
            "prediction_horizon_days": prediction_horizon_days,
            "validation_strategy": split.strategy_description,
            "metrics": rf_metrics,
        },
        rf_artifact_path,
    )
    if not Path(rf_artifact_path).exists() or Path(rf_artifact_path).stat().st_size == 0:
        raise IOError(f"Failed to save Random Forest model artifact to {rf_artifact_path}")
    with open(rf_meta_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "algorithm": "random_forest",
                "version_tag": rf_version,
                "metrics": rf_metrics,
                "selected_features": valid_features,
                "feature_importance": rf_importance[:25],
                "global_shap": rf_shap[:25],
                "validation_strategy": split.strategy_description,
                "prediction_horizon_days": prediction_horizon_days,
            },
            f,
            indent=2,
        )

    rf_result = TrainedModelResult(
        algorithm="random_forest",
        display_name="Random Forest Classifier",
        version_tag=rf_version,
        artifact_path=rf_artifact_path,
        metadata_path=rf_meta_path,
        metrics=rf_metrics,
        feature_importance=rf_importance,
        global_shap=rf_shap,
        selected_features=valid_features,
        validation_strategy=split.strategy_description,
        prediction_horizon_days=prediction_horizon_days,
    )

    # Model selection prioritizes PR-AUC (rare-event precision-recall) + Recall
    lgbm_score = (lgbm_metrics["pr_auc"] * 0.6) + (lgbm_metrics["recall"] * 0.3) + (lgbm_metrics["roc_auc"] * 0.1)
    rf_score = (rf_metrics["pr_auc"] * 0.6) + (rf_metrics["recall"] * 0.3) + (rf_metrics["roc_auc"] * 0.1)

    recommended = "lightgbm" if lgbm_score >= rf_score else "random_forest"
    selection_rationale = (
        f"Selected {recommended.upper()} based on composite rare-event score "
        f"(60% PR-AUC, 30% Failure Recall, 10% ROC-AUC): "
        f"LightGBM PR-AUC={lgbm_metrics['pr_auc']:.4f}, Recall={lgbm_metrics['recall']:.4f}, "
        f"False-Alarm Rate={lgbm_metrics['false_alarm_rate']:.4f} vs "
        f"Random Forest PR-AUC={rf_metrics['pr_auc']:.4f}, Recall={rf_metrics['recall']:.4f}, "
        f"False-Alarm Rate={rf_metrics['false_alarm_rate']:.4f}."
    )

    _progress(100, "Model training and evaluation completed")
    return {
        "lightgbm": lgbm_result,
        "random_forest": rf_result,
        "recommended_algorithm": recommended,
        "comparison_summary": {
            "recommended_algorithm": recommended,
            "selection_rationale": selection_rationale,
            "validation_strategy": split.strategy_description,
            "lightgbm_metrics": lgbm_metrics,
            "random_forest_metrics": rf_metrics,
        },
    }
