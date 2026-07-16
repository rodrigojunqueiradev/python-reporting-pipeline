"""KPI math on known inputs, including every division-by-zero case."""

import pandas as pd
import pytest

from reporting_pipeline import kpis


def frame(rows):
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df["week_start"] = df["date"] - pd.to_timedelta(df["date"].dt.weekday, unit="D")
    df["month"] = df["date"].dt.strftime("%Y-%m")
    return df


BASE_ROW = {
    "date": "2026-01-05",
    "channel": "Email",
    "campaign": "Promo Blast",
    "impressions": 10000,
    "clicks": 200,
    "spend": 100.0,
    "conversions": 10,
    "revenue": 400.0,
}


def test_safe_div_normal_case():
    assert kpis.safe_div(10, 4) == 2.5


def test_safe_div_zero_denominator_returns_none():
    assert kpis.safe_div(10, 0) is None
    assert kpis.safe_div(0, 0) is None


def test_safe_div_missing_operands_return_none():
    assert kpis.safe_div(None, 5) is None
    assert kpis.safe_div(5, None) is None
    assert kpis.safe_div(float("nan"), 5) is None
    assert kpis.safe_div(5, float("nan")) is None


def test_overall_kpis_known_values():
    totals = kpis.overall(frame([BASE_ROW]))
    assert totals["impressions"] == 10000
    assert totals["ctr"] == pytest.approx(0.02)            # 200 / 10000
    assert totals["cpc"] == pytest.approx(0.50)            # 100 / 200
    assert totals["cpm"] == pytest.approx(10.0)            # 100 / 10000 * 1000
    assert totals["conversion_rate"] == pytest.approx(0.05)  # 10 / 200
    assert totals["cpa"] == pytest.approx(10.0)            # 100 / 10
    assert totals["roas"] == pytest.approx(4.0)            # 400 / 100


def test_overall_kpis_zero_denominators_never_break():
    dead_row = {**BASE_ROW, "impressions": 0, "clicks": 0, "spend": 0.0, "conversions": 0, "revenue": 0.0}
    totals = kpis.overall(frame([dead_row]))
    assert totals["ctr"] is None
    assert totals["cpc"] is None
    assert totals["cpm"] is None
    assert totals["conversion_rate"] is None
    assert totals["cpa"] is None
    assert totals["roas"] is None


def test_by_channel_sorted_by_spend():
    rows = [
        {**BASE_ROW, "channel": "Email", "spend": 50.0},
        {**BASE_ROW, "channel": "Meta", "spend": 500.0, "revenue": 250.0},
    ]
    result = kpis.by_channel(frame(rows))
    assert [row["channel"] for row in result] == ["Meta", "Email"]
    assert result[0]["roas"] == pytest.approx(0.5)


def test_weekly_trend_groups_by_monday_week():
    rows = [
        {**BASE_ROW, "date": "2026-01-05", "spend": 10.0},   # Monday
        {**BASE_ROW, "date": "2026-01-07", "spend": 20.0},   # same week
        {**BASE_ROW, "date": "2026-01-12", "spend": 40.0},   # next week
    ]
    result = kpis.trend(frame(rows), "weekly")
    assert [row["period"] for row in result] == ["2026-01-05", "2026-01-12"]
    assert result[0]["spend"] == pytest.approx(30.0)
    assert result[1]["spend"] == pytest.approx(40.0)


def test_campaign_ranking_orders_and_filters():
    rows = [
        {**BASE_ROW, "campaign": "Winner", "spend": 100.0, "revenue": 500.0},
        {**BASE_ROW, "campaign": "Middle", "spend": 100.0, "revenue": 300.0},
        {**BASE_ROW, "campaign": "Loser", "spend": 100.0, "revenue": 100.0},
        # Below the spend threshold: a huge ROAS on pocket change must not rank.
        {**BASE_ROW, "campaign": "Tiny", "spend": 1.0, "revenue": 90.0},
        # Zero spend: ROAS undefined, must be excluded rather than crash.
        {**BASE_ROW, "campaign": "Freebie", "spend": 0.0, "revenue": 50.0},
    ]
    ranking = kpis.campaign_ranking(frame(rows), min_spend=50.0, size=1)
    assert [row["campaign"] for row in ranking["top"]] == ["Winner"]
    assert [row["campaign"] for row in ranking["bottom"]] == ["Loser"]
    assert ranking["excluded"] == 2


def test_campaign_ranking_small_pool_has_no_bottom():
    ranking = kpis.campaign_ranking(frame([BASE_ROW]), min_spend=0.0, size=5)
    assert [row["campaign"] for row in ranking["top"]] == ["Promo Blast"]
    assert ranking["bottom"] == []
