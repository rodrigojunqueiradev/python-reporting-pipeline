"""Deterministic transformations: derived columns, filtering and aggregation."""

from __future__ import annotations

import pandas as pd

from .clean import NUMERIC_COLUMNS


def prepare(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Add derived period columns, apply the optional reporting window and sort.

    The output is sorted by (date, channel, campaign) with a fresh index, so
    every downstream aggregation sees rows in the same order on every run.
    """
    df = df.copy()

    period = config.get("period") or {}
    start = period.get("start")
    end = period.get("end")
    if start:
        df = df.loc[df["date"] >= pd.Timestamp(start)]
    if end:
        df = df.loc[df["date"] <= pd.Timestamp(end)]

    df["week_start"] = df["date"] - pd.to_timedelta(df["date"].dt.weekday, unit="D")
    df["month"] = df["date"].dt.strftime("%Y-%m")

    return df.sort_values(["date", "channel", "campaign"]).reset_index(drop=True)


def aggregate(df: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Sum the five metric columns grouped by the given keys, sorted by key."""
    grouped = df.groupby(by, as_index=False)[NUMERIC_COLUMNS].sum()
    return grouped.sort_values(by).reset_index(drop=True)
