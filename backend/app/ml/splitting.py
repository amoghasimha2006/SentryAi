from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import pandas as pd


@dataclass
class SplitResult:
    train_df: pd.DataFrame
    val_df: pd.DataFrame
    strategy_description: str
    test_df: pd.DataFrame | None = None


def evaluation_split(df: pd.DataFrame, val_ratio: float) -> SplitResult:
    holdout = drive_aware_chronological_split(df, val_ratio=val_ratio)
    # Small cohorts use one holdout for model selection and explicitly label the evaluation accordingly.
    failure_drives = df.loc[df["target_will_fail"].eq(1), "serial_number"].nunique()
    healthy_drives = df["serial_number"].nunique() - failure_drives
    if failure_drives < 10 or healthy_drives < 10 or holdout.val_df.loc[
        holdout.val_df["target_will_fail"].eq(1), "serial_number"
    ].nunique() < 2:
        return holdout
    try:
        inner = drive_aware_chronological_split(holdout.train_df, val_ratio=val_ratio)
    except ValueError:
        return holdout
    return SplitResult(
        inner.train_df, inner.val_df,
        "Disjoint drive cohorts ordered by last labeled date within each outcome group. "
        "Validation selects thresholds and models. A separate latest-cohort test reports the metrics. "
        "Calendar periods may overlap.",
        test_df=holdout.val_df,
    )


def drive_aware_chronological_split(
    df: pd.DataFrame,
    target_col: str = "target_will_fail",
    val_ratio: float = 0.2,
) -> SplitResult:
    """
    Leakage-free drive-aware chronological validation split.

    Why this avoids data leakage:
    1. A naive random row-level split allows observations from the SAME drive on day t+1
       to appear in training while day t is in validation (or vice versa), inflating metrics.
    2. Here, drives are grouped by serial_number, ordered chronologically by each drive's
       last observed date, and partitioned so training and validation drives are 100% disjoint.
    3. To guarantee both splits contain failure examples for evaluation when failures exist,
       positive (failed) drives and healthy drives are each ordered chronologically by their
       last observed date and split at the (1 - val_ratio) boundary.
    """
    if "serial_number" not in df.columns or "date" not in df.columns:
        raise ValueError("DataFrame must contain 'serial_number' and 'date' columns for drive-aware splitting.")

    df = df.dropna(subset=[target_col])
    if not (df[target_col] == 1).any():
        raise ValueError("No positive failure-window labels. Upload telemetry recorded before confirmed failures.")
    if not (df[target_col] == 0).any():
        raise ValueError("No negative failure-window labels. Include healthy drives with complete follow-up.")

    drive_summary = (
        df.groupby("serial_number", as_index=False)
        .agg(last_date=("date", "max"), has_failure=(target_col, "max"))
        .sort_values(["last_date", "serial_number"])
        .reset_index(drop=True)
    )

    pos_drives = drive_summary[drive_summary["has_failure"] == 1]["serial_number"].tolist()
    neg_drives = drive_summary[drive_summary["has_failure"] == 0]["serial_number"].tolist()

    def _split_list(items: list[str]) -> Tuple[set[str], set[str]]:
        if len(items) <= 1:
            return set(items), set()
        n_val = max(1, int(round(len(items) * val_ratio)))
        n_val = min(n_val, len(items) - 1)
        return set(items[:-n_val]), set(items[-n_val:])

    train_pos, val_pos = _split_list(pos_drives)
    train_neg, val_neg = _split_list(neg_drives)

    train_serials = train_pos | train_neg
    val_serials = val_pos | val_neg

    train_df = df[df["serial_number"].isin(train_serials)].copy()
    val_df = df[df["serial_number"].isin(val_serials)].copy()

    if len(pos_drives) < 2 or train_df[target_col].nunique() != 2 or val_df[target_col].nunique() != 2:
        raise ValueError(
            "Grouped validation needs distinct failed drives and both outcome classes in each split. "
            "Upload telemetry with more failed and healthy drives."
        )
    strategy = (
        f"Disjoint drive cohorts, with the latest {val_ratio:.0%} of drives by last labeled date "
        "within each outcome group held out for validation. Calendar periods may overlap."
    )

    return SplitResult(train_df=train_df, val_df=val_df, strategy_description=strategy)
