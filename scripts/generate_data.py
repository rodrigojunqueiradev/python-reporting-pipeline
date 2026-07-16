"""Generate a deliberately messy, fully synthetic marketing dataset.

The generator first builds a clean dataset (about 90 days of daily
performance for 12 campaigns across 4 channels), then plants ten documented
classes of real-world dirt into disjoint sets of rows:

 1. mixed date formats (ISO, day/month/year, '5 Jan 2026')
 2. inconsistent channel labels, including the typo 'Gogle Ads'
 3. stray whitespace and inconsistent casing
 4. decimal commas in money columns
 5. currency formatting with thousands separators (R$ 1.234,56 / $1,234.56)
 6. missing values in several disguises (empty, N/A, hyphen, null)
 7. exact and near duplicates
 8. impossible values (negative spend, clicks > impressions, ...)
 9. an extra-digit typo outlier (impressions with one zero too many)
10. numeric columns stored as text via digit grouping ('12,345')

Alongside the CSV it writes a JSON manifest that maps every planted
inconsistency to the exact rows affected, with the dirty value and the
expected clean value. The manifest is the ground truth for the test suite.

Everything is seeded (default 42) and deterministic: same seed, same bytes.
No real data and no personal data are involved at any point.

Usage:
    python scripts/generate_data.py --outdir data [--seed 42]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from datetime import date, timedelta
from pathlib import Path

COLUMNS = ["date", "channel", "campaign", "impressions", "clicks", "spend", "conversions", "revenue"]
START_DATE = date(2026, 1, 1)
DAYS = 90
ACTIVITY_PROBABILITY = 0.35  # chance that a campaign reports on a given day

# Locale-independent month abbreviations for the textual date format.
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

CHANNEL_PROFILES = {
    "Google Ads": {"impressions": (2000, 40000), "ctr": (0.020, 0.060), "cpc": (0.80, 2.50), "conversion_rate": (0.020, 0.080), "order_value": (40, 120)},
    "Meta": {"impressions": (3000, 60000), "ctr": (0.010, 0.040), "cpc": (0.40, 1.50), "conversion_rate": (0.015, 0.060), "order_value": (30, 90)},
    "LinkedIn": {"impressions": (1000, 9000), "ctr": (0.008, 0.025), "cpc": (2.00, 6.00), "conversion_rate": (0.020, 0.100), "order_value": (150, 500)},
    "Email": {"impressions": (1500, 15000), "ctr": (0.015, 0.050), "cpc": (0.05, 0.20), "conversion_rate": (0.030, 0.120), "order_value": (35, 100)},
}

CAMPAIGNS = {
    "Google Ads": ["Brand Search", "Generic Search", "Shopping Feed"],
    "Meta": ["Prospecting Broad", "Retargeting Warm", "Lookalike Audience"],
    "LinkedIn": ["Sponsored Content", "Lead Gen Forms", "Industry Awareness"],
    "Email": ["Weekly Newsletter", "Promo Blast", "Winback Series"],
}


def build_clean_rows(rng: random.Random) -> list[dict]:
    """Build the clean, typed dataset: one row per (date, channel, campaign)."""
    rows = []
    for day_offset in range(DAYS):
        day = START_DATE + timedelta(days=day_offset)
        for channel, profile in CHANNEL_PROFILES.items():
            for campaign in CAMPAIGNS[channel]:
                if rng.random() > ACTIVITY_PROBABILITY:
                    continue
                impressions = rng.randint(*profile["impressions"])
                clicks = max(1, int(impressions * rng.uniform(*profile["ctr"])))
                spend = round(clicks * rng.uniform(*profile["cpc"]), 2)
                conversions = int(clicks * rng.uniform(*profile["conversion_rate"]))
                revenue = round(conversions * rng.uniform(*profile["order_value"]), 2)
                rows.append(
                    {
                        "date": day,
                        "channel": channel,
                        "campaign": campaign,
                        "impressions": impressions,
                        "clicks": clicks,
                        "spend": spend,
                        "conversions": conversions,
                        "revenue": revenue,
                    }
                )
    return rows


def to_text(row: dict) -> dict:
    """Serialize a clean row to the tidy string form used in the CSV."""
    return {
        "date": row["date"].isoformat(),
        "channel": row["channel"],
        "campaign": row["campaign"],
        "impressions": str(row["impressions"]),
        "clicks": str(row["clicks"]),
        "spend": f"{row['spend']:.2f}",
        "conversions": str(row["conversions"]),
        "revenue": f"{row['revenue']:.2f}",
    }


def brazilian_currency(value: float) -> str:
    """Format 1234.56 as 'R$ 1.234,56'."""
    grouped = f"{value:,.2f}"  # 1,234.56
    swapped = grouped.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"R$ {swapped}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the synthetic messy marketing dataset.")
    parser.add_argument("--outdir", default="data", help="Output directory (default: data).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    rows = build_clean_rows(rng)

    pool = list(range(len(rows)))
    rng.shuffle(pool)

    def take(count: int, predicate=None) -> list[int]:
        taken, remaining = [], []
        for index in pool:
            if len(taken) < count and (predicate is None or predicate(index)):
                taken.append(index)
            else:
                remaining.append(index)
        if len(taken) < count:
            raise RuntimeError("Not enough rows left to plant an inconsistency.")
        pool[:] = remaining
        return taken

    issues: dict[str, dict] = {}

    # ---- Surgery on the clean data (before serialization) ----------------

    # The digit-typo outlier only makes sense if the true value sits near its
    # campaign median, so plant the median first and multiply by ten later.
    outlier_row = take(1)[0]
    campaign_name = rows[outlier_row]["campaign"]
    median_impressions = int(
        statistics.median(
            r["impressions"] for i, r in enumerate(rows) if r["campaign"] == campaign_name and i != outlier_row
        )
    )
    rows[outlier_row]["impressions"] = median_impressions
    rows[outlier_row]["clicks"] = min(rows[outlier_row]["clicks"], median_impressions)
    rows[outlier_row]["conversions"] = min(rows[outlier_row]["conversions"], rows[outlier_row]["clicks"])

    # Currency-formatted rows get amounts above 1000 so the thousands
    # separator actually appears.
    currency_spend_rows = take(5)
    currency_revenue_rows = take(5)
    for index in currency_spend_rows:
        rows[index]["spend"] = round(rows[index]["spend"] + rng.uniform(1000, 9000), 2)
    for index in currency_revenue_rows:
        rows[index]["revenue"] = round(rows[index]["revenue"] + rng.uniform(1000, 9000), 2)

    raw = [to_text(row) for row in rows]

    # ---- 1. Mixed date formats -------------------------------------------

    date_rows = take(12)
    records = []
    for position, index in enumerate(date_rows):
        day = rows[index]["date"]
        if position < 6:
            dirty = day.strftime("%d/%m/%Y")
        else:
            dirty = f"{day.day} {MONTHS[day.month - 1]} {day.year}"
        raw[index]["date"] = dirty
        records.append({"row": index, "column": "date", "dirty": dirty, "clean": day.isoformat()})
    issues["mixed_date_formats"] = {
        "description": "Dates written in three different formats in the same column.",
        "cleaning_rule": "standardize_dates",
        "records": records,
    }

    # ---- 2. Inconsistent channel labels -----------------------------------

    google_rows = take(9, lambda i: rows[i]["channel"] == "Google Ads")
    variants = ["google ads", "GOOGLE_ADS", "Gogle Ads"]
    records = []
    for position, index in enumerate(google_rows):
        dirty = variants[position % 3]
        raw[index]["channel"] = dirty
        records.append({"row": index, "column": "channel", "dirty": dirty, "clean": "Google Ads"})
    issues["inconsistent_channel_names"] = {
        "description": "The same channel labelled four different ways, including a typo.",
        "cleaning_rule": "canonicalize_channels",
        "records": records,
    }

    # ---- 3. Whitespace and casing ------------------------------------------

    whitespace_rows = take(8)
    records = []
    channel_mutations = [
        lambda v: f"  {v}",
        lambda v: f"{v}   ",
        lambda v: f" {v} ",
        lambda v: f"  {v}  ",
    ]
    for position, index in enumerate(whitespace_rows[:4]):
        clean_value = rows[index]["channel"]
        dirty = channel_mutations[position](clean_value)
        raw[index]["channel"] = dirty
        records.append({"row": index, "column": "channel", "dirty": dirty, "clean": clean_value})
    campaign_mutations = [
        lambda v: v.upper(),
        lambda v: f"  {v.upper()}  ",
        lambda v: v.lower(),
        lambda v: v.replace(" ", "  "),
    ]
    for position, index in enumerate(whitespace_rows[4:]):
        clean_value = rows[index]["campaign"]
        dirty = campaign_mutations[position](clean_value)
        raw[index]["campaign"] = dirty
        records.append({"row": index, "column": "campaign", "dirty": dirty, "clean": clean_value})
    issues["whitespace_and_case"] = {
        "description": "Stray spaces and inconsistent casing in channel and campaign labels.",
        "cleaning_rule": "trim_whitespace",
        "records": records,
    }

    # ---- 4. Decimal commas -------------------------------------------------

    decimal_spend_rows = take(5)
    decimal_revenue_rows = take(5)
    records = []
    for index in decimal_spend_rows:
        dirty = f"{rows[index]['spend']:.2f}".replace(".", ",")
        raw[index]["spend"] = dirty
        records.append({"row": index, "column": "spend", "dirty": dirty, "clean": rows[index]["spend"]})
    for index in decimal_revenue_rows:
        dirty = f"{rows[index]['revenue']:.2f}".replace(".", ",")
        raw[index]["revenue"] = dirty
        records.append({"row": index, "column": "revenue", "dirty": dirty, "clean": rows[index]["revenue"]})
    issues["mixed_decimal_separators"] = {
        "description": "Money written with a decimal comma instead of a decimal point.",
        "cleaning_rule": "normalize_decimal_separators",
        "records": records,
    }

    # ---- 5. Currency formatting with thousands separators ------------------

    records = []
    for index in currency_spend_rows:
        dirty = brazilian_currency(rows[index]["spend"])
        raw[index]["spend"] = dirty
        records.append({"row": index, "column": "spend", "dirty": dirty, "clean": rows[index]["spend"]})
    for position, index in enumerate(currency_revenue_rows):
        grouped = f"{rows[index]['revenue']:,.2f}"
        dirty = f"${grouped}" if position < 2 else grouped
        raw[index]["revenue"] = dirty
        records.append({"row": index, "column": "revenue", "dirty": dirty, "clean": rows[index]["revenue"]})
    issues["currency_formatting"] = {
        "description": "Money dressed up as 'R$ 1.234,56' or '$1,234.56' instead of a plain number.",
        "cleaning_rule": "strip_currency_symbols",
        "records": records,
    }

    # ---- 6. Missing values in several disguises ----------------------------

    markers = ["", "N/A", "-", "null"]
    missing_conversion_rows = take(6)
    missing_revenue_rows = take(6)
    records = []
    for position, index in enumerate(missing_conversion_rows):
        dirty = markers[position % 4]
        raw[index]["conversions"] = dirty
        records.append({"row": index, "column": "conversions", "dirty": dirty, "clean": 0})
    for position, index in enumerate(missing_revenue_rows):
        dirty = markers[position % 4]
        raw[index]["revenue"] = dirty
        records.append({"row": index, "column": "revenue", "dirty": dirty, "clean": 0})
    issues["missing_values"] = {
        "description": "Missing metrics written as empty cells, 'N/A', '-' or 'null'.",
        "cleaning_rule": "handle_missing_values",
        "records": records,
    }

    # ---- 8. Impossible values ----------------------------------------------

    negative_spend_rows = take(3)
    clicks_over_rows = take(3)
    conversions_over_rows = take(3)
    records = []
    for index in negative_spend_rows:
        dirty = f"-{rows[index]['spend']:.2f}"
        raw[index]["spend"] = dirty
        records.append({"row": index, "column": "spend", "dirty": dirty, "clean": rows[index]["spend"]})
    for index in clicks_over_rows:
        dirty = str(rows[index]["impressions"] * 2)
        raw[index]["clicks"] = dirty
        records.append({"row": index, "column": "clicks", "dirty": dirty, "clean": rows[index]["impressions"]})
    for index in conversions_over_rows:
        dirty = str(rows[index]["clicks"] * 3)
        raw[index]["conversions"] = dirty
        records.append({"row": index, "column": "conversions", "dirty": dirty, "clean": rows[index]["clicks"]})
    issues["impossible_values"] = {
        "description": "Negative spend, clicks above impressions, conversions above clicks.",
        "cleaning_rule": "fix_impossible_values",
        "records": records,
    }

    # ---- 9. Extra-digit typo outlier ----------------------------------------

    dirty_impressions = rows[outlier_row]["impressions"] * 10
    raw[outlier_row]["impressions"] = str(dirty_impressions)
    issues["digit_typo_outlier"] = {
        "description": "One impressions value typed with an extra zero.",
        "cleaning_rule": "correct_digit_outliers",
        "records": [
            {
                "row": outlier_row,
                "column": "impressions",
                "dirty": str(dirty_impressions),
                "clean": rows[outlier_row]["impressions"],
            }
        ],
    }

    # ---- 10. Numbers stored as text via digit grouping ----------------------

    grouped_rows = take(8, lambda i: rows[i]["impressions"] >= 1000)
    records = []
    for index in grouped_rows:
        dirty = f"{rows[index]['impressions']:,}"
        raw[index]["impressions"] = dirty
        records.append(
            {"row": index, "column": "impressions", "dirty": dirty, "clean": rows[index]["impressions"]}
        )
    issues["numbers_as_text"] = {
        "description": "Counts written with thousands separators, forcing a text dtype.",
        "cleaning_rule": "coerce_numeric_types",
        "records": records,
    }

    # ---- 7. Exact and near duplicates (appended at the end of the file) -----

    duplicate_sources = take(6)
    records = []
    appended = []
    for position, source in enumerate(duplicate_sources):
        copy_row = dict(raw[source])
        if position < 3:
            kind = "exact"
        else:
            kind = "near"
            copy_row["spend"] = f"{round(rows[source]['spend'] * 1.1, 2):.2f}"
        appended_index = len(raw) + len(appended)
        records.append(
            {
                "row": appended_index,
                "duplicate_of": source,
                "kind": kind,
                "column": "spend" if kind == "near" else None,
                "dirty": copy_row["spend"] if kind == "near" else None,
                "clean": "row dropped, first occurrence kept",
            }
        )
        appended.append(copy_row)
    raw.extend(appended)
    issues["duplicates"] = {
        "description": "Exact copies and same-key rows with slightly different spend.",
        "cleaning_rule": "remove_duplicates",
        "records": records,
    }

    # ---- Write outputs -------------------------------------------------------

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    csv_path = outdir / "raw_marketing_data.csv"
    manifest_path = outdir / "data_manifest.json"

    with open(csv_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(raw)

    manifest = {
        "seed": args.seed,
        "generated_by": "scripts/generate_data.py",
        "start_date": START_DATE.isoformat(),
        "days": DAYS,
        "rows_clean": len(rows),
        "rows_raw": len(raw),
        "columns": COLUMNS,
        "issues": issues,
    }
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    planted = sum(len(issue["records"]) for issue in issues.values())
    print(f"Wrote {len(raw)} rows to {csv_path}")
    print(f"Wrote manifest with {planted} planted inconsistencies to {manifest_path}")


if __name__ == "__main__":
    main()
