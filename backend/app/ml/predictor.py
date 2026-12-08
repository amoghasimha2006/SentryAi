from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import joblib
import numpy as np
import pandas as pd

from app.ml.explainability import compute_local_shap_contributions


def classify_risk(risk_score: float, medium_min: float = 35.0, high_min: float = 70.0) -> str:
    if risk_score >= high_min:
        return "HIGH"
    if risk_score >= medium_min:
        return "MEDIUM"
    return "LOW"


def load_model_bundle(artifact_path: str) -> Dict[str, Any]:
    path = Path(artifact_path)
    if not path.exists():
        raise FileNotFoundError(f"Model artifact not found: {artifact_path}")
    return joblib.load(path)


def score_latest_drive_observations(
    artifact_path: str,
    df_processed: pd.DataFrame,
    medium_min: float = 35.0,
    high_min: float = 70.0,
) -> List[Dict[str, Any]]:
    """
    Score the latest available observation for each unique drive using the saved model artifact.
    Computes failure_probability, risk_score (0-100), risk_category, and local SHAP attributions.
    """
    bundle = load_model_bundle(artifact_path)
    pipeline = bundle["pipeline"]
    selected_features: List[str] = bundle["selected_features"]
    ordered_features: List[str] = bundle.get("ordered_features", selected_features)
    horizon_days: int = int(bundle.get("prediction_horizon_days", 14))

    if len(df_processed) == 0:
        return []

    # Avoid unnecessary full-dataset sort if df_processed already has 1 row per drive
    if df_processed["serial_number"].is_unique:
        latest_df = df_processed.reset_index(drop=True)
    else:
        latest_df = (
            df_processed.sort_values(["serial_number", "date"])
            .groupby("serial_number", as_index=False)
            .tail(1)
            .reset_index(drop=True)
        )

    n_drives = len(latest_df)
    X = pd.DataFrame(index=latest_df.index)
    for col in selected_features:
        if col in latest_df.columns:
            X[col] = latest_df[col]
        else:
            X[col] = np.nan

    # Score probabilities in bounded chunks to keep memory low
    probs = np.empty(n_drives, dtype=np.float32)
    pred_chunk = 25_000
    for start in range(0, n_drives, pred_chunk):
        end = min(start + pred_chunk, n_drives)
        probs[start:end] = pipeline.predict_proba(X.iloc[start:end])[:, 1]

    probs = np.clip(probs, 0.0, 1.0)
    risk_scores = np.round(probs * 100.0, 2)

    # Compute expensive TreeExplainer local SHAP only for small fleets (<=500)
    # or elevated-risk drives (MEDIUM/HIGH, capped at top 5,000 highest-risk drives).
    if n_drives <= 500:
        shap_indices = np.arange(n_drives)
    else:
        elevated_mask = risk_scores >= medium_min
        elevated_idx = np.flatnonzero(elevated_mask)
        if len(elevated_idx) > 5000:
            order = np.argsort(-risk_scores[elevated_idx])[:5000]
            shap_indices = elevated_idx[order]
        else:
            shap_indices = elevated_idx

    exp_by_idx: Dict[int, Dict[str, Any]] = {}
    if len(shap_indices) > 0:
        shap_chunk = 1000
        for start in range(0, len(shap_indices), shap_chunk):
            batch_idx = shap_indices[start : start + shap_chunk]
            batch_exps = compute_local_shap_contributions(
                pipeline, X.iloc[batch_idx], ordered_features, top_k=6
            )
            for row_i, exp_val in zip(batch_idx, batch_exps):
                exp_by_idx[int(row_i)] = exp_val

    # Lightweight global fallback explanation for LOW-risk drives
    estimator = pipeline.named_steps.get("classifier") if hasattr(pipeline, "named_steps") else None
    imp = getattr(estimator, "feature_importances_", None)
    if imp is not None and len(imp) == len(ordered_features):
        top_global_idx = np.argsort(-np.asarray(imp))[:6]
        total_imp = float(np.sum(imp)) or 1.0
        default_top_features = [
            {
                "feature": ordered_features[int(i)],
                "shap_value": round(float(imp[int(i)]) / total_imp, 5),
                "abs_shap": round(float(imp[int(i)]) / total_imp, 5),
                "direction": "increases_risk",
                "observed_value": None,
            }
            for i in top_global_idx
        ]
    else:
        default_top_features = [
            {"feature": f, "shap_value": 0.0, "abs_shap": 0.0, "direction": "increases_risk", "observed_value": None}
            for f in ordered_features[:6]
        ]
    default_exp = {
        "top_features": default_top_features,
        "shap_map": {f["feature"]: f["shap_value"] for f in default_top_features},
    }

    serial_arr = latest_df["serial_number"].astype(str).to_numpy()
    date_arr = pd.to_datetime(latest_df["date"]).dt.date.to_numpy()

    results: List[Dict[str, Any]] = []
    for idx in range(n_drives):
        prob = float(probs[idx])
        risk_score = float(risk_scores[idx])
        risk_cat = classify_risk(risk_score, medium_min=medium_min, high_min=high_min)
        exp = exp_by_idx.get(idx, default_exp)

        top_names = [f["feature"] for f in exp["top_features"][:3]]
        top_str = ", ".join(top_names) if top_names else "available SMART telemetry"

        if risk_cat == "HIGH":
            summary = (
                f"Estimated failure risk score is {risk_score:.1f}/100 ({prob:.1%} probability within "
                f"{horizon_days}-day historical horizon). Key contributing indicators: {top_str}. "
                "This is a probabilistic estimate from historical observations, not a guaranteed failure."
            )
        elif risk_cat == "MEDIUM":
            summary = (
                f"Elevated risk score of {risk_score:.1f}/100 ({prob:.1%} probability within "
                f"{horizon_days}-day horizon). Primary drivers: {top_str}. Closer observation recommended."
            )
        else:
            summary = (
                f"Low estimated risk score of {risk_score:.1f}/100 ({prob:.1%} probability within "
                f"{horizon_days}-day horizon). Top evaluated attributes: {top_str}."
            )

        results.append(
            {
                "serial_number": serial_arr[idx],
                "prediction_date": date_arr[idx],
                "failure_probability": round(prob, 6),
                "risk_score": risk_score,
                "risk_category": risk_cat,
                "prediction_horizon_days": horizon_days,
                "top_contributing_features": exp["top_features"],
                "shap_values": exp["shap_map"],
                "explanation_text": summary,
            }
        )

    return results
