from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import gc
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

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
    precision_recall_curve,
    roc_auc_score,
    roc_curve,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from app.ml.explainability import compute_global_shap_importance
from app.ml.memory import get_system_memory_info
from app.ml.preprocessing import future_failure_labels
from app.ml.splitting import evaluation_split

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
    prediction_horizon_days: int = 14,
    validation_split_ratio: float = 0.2,
) -> tuple[pd.DataFrame, Dict[str, Any]]:
    parquet = pq.ParquetFile(parquet_path)
    metadata_columns = ["serial_number", "date", "failure_date", "last_observed_date"]
    available = set(parquet.schema_arrow.names)
    if not set(metadata_columns) <= available:
        raise ValueError("Reprocess this dataset to generate the updated failure-window labels.")
    columns = list(dict.fromkeys(metadata_columns + [c for c in selected_features if c in available]))

    def labeled_batches(read_columns):
        for batch in parquet.iter_batches(batch_size=50_000, columns=read_columns):
            frame = batch.to_pandas()
            frame["target_will_fail"] = future_failure_labels(
                frame["date"], frame["failure_date"], frame["last_observed_date"], prediction_horizon_days
            )
            yield frame.dropna(subset=["target_will_fail"])

    # Aggregate each cohort before loading model features or sampling any rows.
    summary = pd.DataFrame(columns=["serial_number", "date", "target_will_fail", "samples"])
    for frame in labeled_batches(metadata_columns):
        frame["samples"] = 1
        summary = (
            pd.concat([summary, frame[["serial_number", "date", "target_will_fail", "samples"]]])
            .groupby(["serial_number", "target_will_fail"], as_index=False)
            .agg(date=("date", "max"), samples=("samples", "sum"))
        )
    split = evaluation_split(summary, validation_split_ratio)
    val_drives = set(split.val_df["serial_number"])
    test_drives = set(split.test_df["serial_number"]) if split.test_df is not None else set()
    positive_train = int(split.train_df.loc[split.train_df.target_will_fail == 1, "samples"].sum())
    negative_train = int(split.train_df.loc[split.train_df.target_will_fail == 0, "samples"].sum())
    validation_rows = int(split.val_df["samples"].sum())
    test_rows = int(split.test_df["samples"].sum()) if split.test_df is not None else 0
    negative_budget = negative_train
    if max_training_rows is not None:
        negative_budget = min(negative_train, max_training_rows - positive_train)
        if negative_budget < 1:
            raise ValueError("Increase the training row limit to retain all failures and healthy examples.")

    estimated_bytes = (positive_train + negative_budget + validation_rows + test_rows) * (160 + 16 * len(columns))
    if estimated_bytes > get_system_memory_info()["available_ram_gb"] * 1024**3 * 0.4:
        raise MemoryError("The training and untouched validation sets exceed available RAM. Use a smaller dataset or training row limit.")

    rng = np.random.default_rng(random_state)
    remaining_rows, remaining_budget = negative_train, negative_budget
    parts = []
    for frame in labeled_batches(columns):
        validation = frame["serial_number"].isin(val_drives)
        test = frame["serial_number"].isin(test_drives)
        negatives = frame.loc[~(validation | test) & frame["target_will_fail"].eq(0)]
        size = len(negatives)
        if size:
            count = int(rng.hypergeometric(size, remaining_rows - size, remaining_budget)) if remaining_budget else 0
            selected = rng.choice(size, size=count, replace=False)
            parts.append(negatives.iloc[selected].assign(_validation=False, _test=False))
            remaining_rows -= size
            remaining_budget -= count
        parts.append(frame.loc[validation | test | frame["target_will_fail"].eq(1)].assign(
            _validation=validation, _test=test,
        ))

    result = pd.concat(parts, ignore_index=True)
    result.attrs["validation_strategy"] = split.strategy_description
    return result, {
        "total_records": parquet.metadata.num_rows,
        "selected_training_records": positive_train + negative_budget,
        "validation_records": validation_rows,
        "test_records": test_rows,
        "healthy_records": negative_budget,
        "failed_records": positive_train,
        "strategy": "grouped_split_then_training_only_sampling",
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
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    specificity = tn / (fp + tn) if fp + tn else None
    false_alarm_rate = 1 - specificity if specificity is not None else None
    balanced = (recall + specificity) / 2 if recall is not None and specificity is not None else None

    has_both_classes = len(np.unique(y_true)) > 1
    if has_both_classes:
        roc_auc = float(roc_auc_score(y_true, y_prob))
        pr_auc = float(average_precision_score(y_true, y_prob))
        fpr, tpr, _ = roc_curve(y_true, y_prob)
        p_curve, r_curve, _ = precision_recall_curve(y_true, y_prob)
        roc_points = [{"fpr": x, "tpr": y} for x, y in _downsample_curve(fpr, tpr)]
        pr_points = [{"recall": x, "precision": y} for x, y in _downsample_curve(r_curve, p_curve)]
    else:
        roc_auc = None
        pr_auc = None
        roc_points = []
        pr_points = []

    def rounded(value: float | None) -> float | None:
        return round(value, 4) if value is not None else None

    return {
        "accuracy": round(acc, 4),
        "precision": rounded(precision),
        "recall": rounded(recall),
        "f1_score": rounded(f1),
        "roc_auc": rounded(roc_auc),
        "pr_auc": rounded(pr_auc),
        "average_precision": rounded(pr_auc),
        "false_alarm_rate": rounded(false_alarm_rate),
        "specificity": rounded(specificity),
        "balanced_accuracy": rounded(balanced),
        "majority_baseline_accuracy": round(max(tn + fp, fn + tp) / len(y_true), 4),
        "decision_threshold": threshold,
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
    missing_threshold: float = 0.60,
) -> Dict[str, Any]:
    """
    Train LightGBM (primary) and Random Forest (baseline) with strict drive-aware chronological validation.
    Saves reusable .joblib and .json artifacts for both models.
    """
    def _progress(pct: int, stage: str) -> None:
        if progress_callback:
            progress_callback(pct, stage)

    _progress(12, "Feature preparation")
    target_col = "target_will_fail"
    if target_col not in df:
        raise ValueError("Preprocess the dataset to construct future failure-window labels.")

    _progress(20, "Train-test splitting (drive-aware chronological)")
    if "_validation" in df:
        train_df = df.loc[~(df["_validation"] | df["_test"])]
        val_df = df.loc[df["_validation"]]
        test_df = df.loc[df["_test"]]
        validation_strategy = df.attrs["validation_strategy"]
    else:
        split = evaluation_split(df, validation_split_ratio)
        train_df, val_df = split.train_df, split.val_df
        test_df = split.test_df
        validation_strategy = split.strategy_description

    valid_features = [
        feature for feature in selected_features
        if (feature in {"model", "capacity_bytes"} or feature.startswith("smart_"))
        and feature in train_df
        and train_df[feature].nunique(dropna=True) > 1
        and train_df[feature].isna().mean() <= missing_threshold
    ]
    if not valid_features:
        raise ValueError("No varying SMART, capacity, or model features in the training cohort.")
    validation_drives = int(val_df["serial_number"].nunique())
    has_test = test_df is not None and not test_df.empty
    evaluation_df = test_df if has_test else val_df

    X_train = train_df[valid_features].copy()
    y_train = train_df[target_col].astype(int).to_numpy()
    X_val = val_df[valid_features].copy()
    y_val = val_df[target_col].astype(int).to_numpy()
    X_eval = evaluation_df[valid_features] if has_test else X_val
    y_eval = evaluation_df[target_col].astype(int).to_numpy() if has_test else y_val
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

    timestamp_tag = f"{datetime.now(timezone.utc):%Y%m%d_%H%M%S}_{uuid4().hex[:12]}"
    out_dir = Path(artifacts_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    threshold_grid = np.linspace(0.05, 0.95, 19)
    classifiers = {
        "lightgbm": ("lgbm", "LightGBM Classifier", LGBMClassifier(
            n_estimators=lgbm_n_estimators, learning_rate=0.05, num_leaves=31,
            subsample=0.85, colsample_bytree=0.85, scale_pos_weight=scale_pos_weight,
            random_state=42, n_jobs=4, verbose=-1,
        )),
        "random_forest": ("rf", "Random Forest Classifier", RandomForestClassifier(
            n_estimators=rf_n_estimators, max_depth=12 if len(X_train) > 100_000 else 14,
            min_samples_leaf=3, max_samples=0.6 if len(X_train) > 100_000 else None,
            class_weight="balanced", random_state=42, n_jobs=4,
        )),
    }
    results = {}
    errors = []
    for position, (algorithm, (prefix, display_name, estimator)) in enumerate(classifiers.items()):
        stage = "training"
        try:
            _progress(32 + 30 * position, f"Training {display_name}")
            pipeline = Pipeline([
                ("preprocessor", _build_preprocessor(valid_features)),
                ("classifier", estimator),
            ])
            pipeline.fit(X_train, y_train)

            stage = "evaluation"
            _progress(44 + 30 * position, f"Evaluating {display_name}")
            scores = pipeline.predict_proba(X_val)[:, 1]
            candidates = []
            for threshold in threshold_grid:
                flagged = scores >= threshold
                tp = int(np.sum(flagged & (y_val == 1)))
                fp = int(np.sum(flagged & (y_val == 0)))
                fn = int(np.sum(~flagged & (y_val == 1)))
                f1 = 2 * tp / max(2 * tp + fp + fn, 1)
                candidates.append((f1, -fp, float(threshold)))
            high = max(candidates)[2]
            medium = high
            for threshold in threshold_grid[threshold_grid < high]:
                if np.sum((scores >= threshold) & (y_val == 1)) >= 0.9 * np.sum(y_val == 1):
                    medium = float(threshold)
            if medium == high:
                # Tie means the validation set did not support a separate medium cutoff.
                lower_thresholds = threshold_grid[threshold_grid < high]
                if lower_thresholds.size:
                    medium = float(lower_thresholds[-1])

            selection_metrics = _evaluate_binary_classifier(y_val, scores, high)
            metrics = _evaluate_binary_classifier(y_eval, pipeline.predict_proba(X_eval)[:, 1], high) if has_test else selection_metrics.copy()
            metrics.update({
                "train_samples": len(y_train), "train_positives": pos_count,
                "validation_drives": validation_drives,
                "evaluation_set": "held_out_test" if has_test else "selection_validation",
                "evaluation_drives": int(evaluation_df["serial_number"].nunique()),
                "selection_average_precision": selection_metrics["average_precision"],
                "selection_recall": selection_metrics["recall"],
                "risk_thresholds": {"medium_min": round(100 * medium, 3), "high_min": round(100 * high, 3)},
                "threshold_policy": "High maximizes validation F1, breaking ties by fewer false positives. "
                "Medium uses the closest lower grid threshold with at least 90% recall when available.",
                "validation_warning": (
                    "High accuracy may reflect class imbalance because failure recall is below 50%."
                    if metrics["accuracy"] >= 0.9 and metrics["recall"] < 0.5 else None
                ),
            })
            importance = _extract_feature_importance(pipeline, ordered_features)
            global_shap = compute_global_shap_importance(pipeline, X_val, ordered_features)
            if not global_shap:
                errors.append({"code": "SHAP_UNAVAILABLE", "stage": "explanation", "algorithm": algorithm,
                               "message": f"Global SHAP is unavailable for {display_name}.",
                               "suggested_action": "Review backend logs and installed SHAP dependencies."})

            stage = "serialization"
            _progress(55 + 30 * position, f"Saving {display_name}")
            tag = f"{prefix}_{timestamp_tag}"
            artifact = out_dir / f"{tag}.joblib"
            metadata = out_dir / f"{tag}.json"
            bundle = {
                "algorithm": algorithm, "version_tag": tag, "selected_features": valid_features,
                "ordered_features": ordered_features, "prediction_horizon_days": prediction_horizon_days,
                "validation_strategy": validation_strategy, "metrics": metrics,
            }
            joblib.dump({**bundle, "pipeline": pipeline}, artifact)
            with metadata.open("w", encoding="utf-8") as output:
                json.dump({**bundle, "feature_importance": importance, "global_shap": global_shap}, output, indent=2)
            results[algorithm] = TrainedModelResult(
                algorithm, display_name, tag, str(artifact), str(metadata), metrics, importance, global_shap,
                valid_features, validation_strategy, prediction_horizon_days,
            )
        except Exception:
            logger.exception("%s failed during %s", display_name, stage)
            errors.append({
                "code": f"MODEL_{stage.upper()}_FAILED", "stage": stage, "algorithm": algorithm,
                "message": f"{display_name} could not finish {stage}.",
                "suggested_action": "Retry with fewer training rows and review the backend logs if the error persists.",
            })

    recommended = max(results, key=lambda name: (
        results[name].metrics["selection_average_precision"], results[name].metrics["selection_recall"]
    ), default=None)
    return {
        **results,
        "errors": errors,
        "recommended_algorithm": recommended,
        "comparison_summary": {
            "recommended_algorithm": recommended,
            "selection_rationale": "Models are ranked by validation average precision, then failure recall.",
            "validation_strategy": validation_strategy,
            **{f"{result.version_tag.split('_')[0]}_metrics": result.metrics for result in results.values()},
        },
    }
