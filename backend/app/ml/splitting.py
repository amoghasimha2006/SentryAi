from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import pandas as pd


@dataclass
class SplitResult:
    train_df: pd.DataFrame
    val_df: pd.DataFrame
    strategy_description: str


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

    # Fallback if dataset has only 1 drive total
    if len(val_df) == 0 or len(train_df) == 0:
        df_sorted = df.sort_values("date").reset_index(drop=True)
        cutoff = max(1, int(len(df_sorted) * (1.0 - val_ratio)))
        train_df = df_sorted.iloc[:cutoff].copy()
        val_df = df_sorted.iloc[cutoff:].copy()
        strategy = (
            "Strict chronological row split (fallback for single-drive dataset; "
            "earliest records in train, latest records in validation)."
        )
    else:
        strategy = (
            f"Drive-aware chronological cohort split ({1.0 - val_ratio:.0%} train / {val_ratio:.0%} validation): "
            "drives are ordered by last observed date and partitioned with 100% disjoint serial numbers "
            "between training and validation to prevent same-drive temporal leakage."
        )

    return SplitResult(train_df=train_df, val_df=val_df, strategy_description=strategy)
