"""KPI calculations with safe division everywhere.

Definitions (also documented in the README):

* CTR              = clicks / impressions
* CPC              = spend / clicks
* CPM              = spend / impressions * 1000
* Conversion rate  = conversions / clicks
* CPA              = spend / conversions
* ROAS             = revenue / spend

Every ratio goes through :func:`safe_div`. A zero or missing denominator
returns ``None`` (rendered as "n/a" in the report); it never raises and it
never produces infinity.
"""

from __future__ import annotations

import pandas as pd

from .clean import NUMERIC_COLUMNS


def safe_div(numerator, denominator):
    """Return numerator / denominator as float, or None when it is undefined.

    None is returned when either operand is missing or when the denominator
    is zero. The report renders None as "n/a".
    """
    if numerator is None or denominator is None:
        return None
    if pd.isna(numerator) or pd.isna(denominator):
        return None
    if float(denominator) == 0.0:
        return None
    return float(numerator) / float(denominator)


def derive(totals: dict) -> dict:
    """Extend a dict of metric sums with every derived KPI."""
    out = dict(totals)
    cpm_unit = safe_div(totals["spend"], totals["impressions"])
    out.update(
        {
            "ctr": safe_div(totals["clicks"], totals["impressions"]),
            "cpc": safe_div(totals["spend"], totals["clicks"]),
            "cpm": None if cpm_unit is None else cpm_unit * 1000.0,
            "conversion_rate": safe_div(totals["conversions"], totals["clicks"]),
            "cpa": safe_div(totals["spend"], totals["conversions"]),
            "roas": safe_div(totals["revenue"], totals["spend"]),
        }
    )
    return out


def _sums(df: pd.DataFrame) -> dict:
    return {
        column: float(df[column].sum()) if column in ("spend", "revenue") else int(df[column].sum())
        for column in NUMERIC_COLUMNS
    }


def overall(df: pd.DataFrame) -> dict:
    """Totals and derived KPIs for the whole dataset."""
    return derive(_sums(df))


def by_channel(df: pd.DataFrame) -> list[dict]:
    """One KPI row per channel, sorted by spend descending (name breaks ties)."""
    rows = []
    for channel, group in df.groupby("channel"):
        totals = derive(_sums(group))
        totals["channel"] = channel
        rows.append(totals)
    rows.sort(key=lambda row: (-row["spend"], row["channel"]))
    return rows


def trend(df: pd.DataFrame, granularity: str = "weekly") -> list[dict]:
    """KPI rows per week (Monday start) or per month, in chronological order."""
    column = "week_start" if granularity == "weekly" else "month"
    rows = []
    for value, group in df.groupby(column):
        totals = derive(_sums(group))
        totals["period"] = value.strftime("%Y-%m-%d") if hasattr(value, "strftime") else str(value)
        rows.append(totals)
    rows.sort(key=lambda row: row["period"])
    return rows


def campaign_ranking(df: pd.DataFrame, min_spend: float = 0.0, size: int = 5) -> dict:
    """Top and bottom campaigns by ROAS.

    Campaigns below ``min_spend`` or with undefined ROAS are excluded, so a
    campaign with two dollars of spend cannot top the ranking. When fewer
    than ``size`` campaigns remain after the top list, the bottom list is
    empty rather than repeating entries.
    """
    rows = []
    for (campaign, channel), group in df.groupby(["campaign", "channel"]):
        totals = derive(_sums(group))
        totals["campaign"] = campaign
        totals["channel"] = channel
        rows.append(totals)

    eligible = [r for r in rows if r["spend"] >= min_spend and r["roas"] is not None]
    eligible.sort(key=lambda row: (-row["roas"], row["campaign"]))

    top = eligible[:size]
    bottom = list(reversed(eligible[size:]))[:size] if len(eligible) > size else []
    return {"top": top, "bottom": bottom, "excluded": len(rows) - len(eligible)}
