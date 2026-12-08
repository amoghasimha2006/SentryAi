from __future__ import annotations

import logging
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

logger = logging.getLogger(__name__)


def _extract_positive_shap(shap_values: Any) -> np.ndarray:
    """Normalize SHAP output across LightGBM / RandomForest / shap versions to 2D (n_samples, n_features)."""
    if isinstance(shap_values, list):
        # Binary classification list [class_0, class_1]
        arr = np.asarray(shap_values[1] if len(shap_values) > 1 else shap_values[0])
    else:
        arr = np.asarray(shap_values)
        if arr.ndim == 3:
            # Shape (n_samples, n_features, n_classes)
            arr = arr[:, :, 1] if arr.shape[2] > 1 else arr[:, :, 0]
    return arr


def compute_global_shap_importance(
    pipeline: Pipeline,
    X_sample: pd.DataFrame,
    feature_names: List[str],
    max_rows: int = 120,
) -> List[Dict[str, Any]]:
    """Compute global mean |SHAP| feature importance using TreeExplainer."""
    if len(X_sample) == 0:
        return []

    sample = X_sample.iloc[:max_rows].copy()
    preprocessor = pipeline.named_steps["preprocessor"]
    estimator = pipeline.named_steps["classifier"]

    X_transformed = preprocessor.transform(sample)
    if hasattr(X_transformed, "toarray"):
        X_transformed = X_transformed.toarray()

    try:
        import shap

        # TreeExplainer on large RandomForests can be slow; limit sample or use tree_path_dependent
        if estimator.__class__.__name__ == "RandomForestClassifier":
            X_transformed = X_transformed[:60]
        explainer = shap.TreeExplainer(estimator)
        raw_shap = explainer.shap_values(X_transformed, check_additivity=False)
        shap_2d = _extract_positive_shap(raw_shap)
        mean_abs = np.mean(np.abs(shap_2d), axis=0)
    except Exception as exc:
        logger.warning("SHAP TreeExplainer fallback to model feature_importances_: %s", exc)
        if hasattr(estimator, "feature_importances_"):
            mean_abs = np.asarray(estimator.feature_importances_, dtype=float)
        else:
            mean_abs = np.zeros(len(feature_names), dtype=float)

    total = float(np.sum(mean_abs)) or 1.0
    items = []
    for fname, val in zip(feature_names, mean_abs):
        items.append(
            {
                "feature": fname,
                "mean_abs_shap": round(float(val), 6),
                "normalized_pct": round(100.0 * float(val) / total, 2),
            }
        )
    items.sort(key=lambda x: x["mean_abs_shap"], reverse=True)
    return items


def compute_local_shap_contributions(
    pipeline: Pipeline,
    X_rows: pd.DataFrame,
    feature_names: List[str],
    top_k: int = 6,
) -> List[Dict[str, Any]]:
    """
    Compute per-row SHAP explanations for drive predictions.
    Returns a list (one per row in X_rows) of {top_features: [...], shap_map: {...}}.
    """
    if len(X_rows) == 0:
        return []

    preprocessor = pipeline.named_steps["preprocessor"]
    estimator = pipeline.named_steps["classifier"]
    X_transformed = preprocessor.transform(X_rows)
    if hasattr(X_transformed, "toarray"):
        X_transformed = X_transformed.toarray()

    try:
        import shap

        explainer = shap.TreeExplainer(estimator)
        raw_shap = explainer.shap_values(X_transformed, check_additivity=False)
        shap_2d = _extract_positive_shap(raw_shap)
    except Exception as exc:
        logger.warning("Local SHAP fallback to feature importance * normalized value: %s", exc)
        imp = getattr(estimator, "feature_importances_", np.ones(len(feature_names)))
        shap_2d = np.tile(imp, (len(X_rows), 1))

    # Vectorized top-K extraction: avoid O(N * F) Python loops and .iloc overhead
    n_rows = len(X_rows)
    n_feats = len(feature_names)
    top_n = min(max(top_k, 12), n_feats)
    abs_shap = np.abs(shap_2d)
    # argpartition + sort on only top_n indices per row
    if n_feats > top_n:
        part_idx = np.argpartition(-abs_shap, top_n - 1, axis=1)[:, :top_n]
    else:
        part_idx = np.broadcast_to(np.arange(n_feats), (n_rows, n_feats))

    # Extract raw feature columns as arrays once
    col_arrays = {fname: X_rows[fname].to_numpy() if fname in X_rows.columns else None for fname in feature_names}

    results: List[Dict[str, Any]] = []
    for idx in range(n_rows):
        row_shap = shap_2d[idx]
        cand_indices = part_idx[idx]
        # Sort just the top_n candidates descending by |SHAP|
        sorted_cand = cand_indices[np.argsort(-np.abs(row_shap[cand_indices]))]

        pairs = []
        for f_idx in sorted_cand:
            fname = feature_names[int(f_idx)]
            sv = float(row_shap[int(f_idx)])
            arr = col_arrays.get(fname)
            raw_val = arr[idx] if arr is not None else None
            if raw_val is None or pd.isna(raw_val):
                val_display = None
            elif isinstance(raw_val, str):
                val_display = raw_val
            else:
                val_display = round(float(raw_val), 4)
            pairs.append(
                {
                    "feature": fname,
                    "shap_value": round(sv, 5),
                    "abs_shap": round(abs(sv), 5),
                    "direction": "increases_risk" if sv >= 0 else "decreases_risk",
                    "observed_value": val_display,
                }
            )
        results.append(
            {
                "top_features": pairs[:top_k],
                "shap_map": {p["feature"]: p["shap_value"] for p in pairs[:12]},
            }
        )
    return results
