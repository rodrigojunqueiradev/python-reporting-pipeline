"""Data quality diagnostics: detect and catalogue problems without fixing anything.

This step runs on the raw, all-text DataFrame straight after ingestion. It
produces an inventory of findings (check name, description, affected count,
examples) that is embedded in the cleaning log, so the client can see what
the pipeline found before any correction was applied.
"""

from __future__ import annotations

import re

import pandas as pd

from .clean import (
    CURRENCY_CHARS,
    INTEGER_COLUMNS,
    KEY_COLUMNS,
    NUMERIC_COLUMNS,
    THOUSANDS_ONLY,
    standardize_number_string,
)

DATE_SHAPES = {
    "ISO (YYYY-MM-DD)": re.compile(r"\d{4}-\d{2}-\d{2}"),
    "day/month/year": re.compile(r"\d{1,2}/\d{1,2}/\d{4}"),
    "textual (D Mon YYYY)": re.compile(r"\d{1,2} [A-Za-z]{3,} \d{4}"),
}
PLAIN_NUMBER = re.compile(r"-?\d+(\.\d+)?")
EXAMPLE_LIMIT = 5


def _finding(check: str, description: str, count: int, examples: list) -> dict:
    return {
        "check": check,
        "description": description,
        "count": int(count),
        "examples": [str(e) for e in examples[:EXAMPLE_LIMIT]],
    }


def _tentative_numeric(series: pd.Series) -> pd.Series:
    """Best-effort numeric parse used only for diagnosis, never for output."""
    normalized = series.map(
        lambda v: standardize_number_string(re.sub(CURRENCY_CHARS, "", v.strip()))
        if isinstance(v, str)
        else v
    )
    return pd.to_numeric(normalized, errors="coerce")


def diagnose(df: pd.DataFrame, config: dict) -> list[dict]:
    """Return the inventory of detected problems on the raw text data."""
    findings: list[dict] = []
    markers = {str(m).strip().lower() for m in config["cleaning"]["missing_markers"]}
    markers.add("")

    def is_marker(value) -> bool:
        return isinstance(value, str) and value.strip().lower() in markers

    # 1. Mixed date formats.
    shape_counts: dict[str, int] = {}
    unknown_dates: list[str] = []
    for value in df["date"]:
        text = str(value).strip()
        for shape, pattern in DATE_SHAPES.items():
            if pattern.fullmatch(text):
                shape_counts[shape] = shape_counts.get(shape, 0) + 1
                break
        else:
            unknown_dates.append(text)
    non_iso = sum(count for shape, count in shape_counts.items() if shape != "ISO (YYYY-MM-DD)")
    if len(shape_counts) > 1 or unknown_dates:
        summary = ", ".join(f"{shape}: {count}" for shape, count in sorted(shape_counts.items()))
        findings.append(
            _finding(
                "mixed_date_formats",
                f"The date column mixes formats ({summary}).",
                non_iso + len(unknown_dates),
                unknown_dates or [s for s in shape_counts if s != "ISO (YYYY-MM-DD)"],
            )
        )

    # 2. Non-canonical channel labels.
    canonical = set(config["channels"]["canonical"])
    off_label = df["channel"][~df["channel"].isin(sorted(canonical))]
    if len(off_label):
        findings.append(
            _finding(
                "non_canonical_channels",
                "Channel labels that do not exactly match the canonical list.",
                len(off_label),
                sorted(set(off_label)),
            )
        )

    # 3. Whitespace and casing problems in identifier columns.
    messy_examples: list[str] = []
    messy_count = 0
    for column in ("channel", "campaign"):
        for value in df[column]:
            text = str(value)
            collapsed = re.sub(r"\s+", " ", text.strip())
            if text != collapsed or (column == "campaign" and collapsed != collapsed.title()):
                messy_count += 1
                messy_examples.append(text)
    if messy_count:
        findings.append(
            _finding(
                "whitespace_and_casing",
                "Identifier cells with stray whitespace or inconsistent casing.",
                messy_count,
                messy_examples,
            )
        )

    # 4. Missing-value markers.
    missing_count = 0
    missing_examples: list[str] = []
    for column in NUMERIC_COLUMNS + KEY_COLUMNS:
        mask = df[column].map(is_marker)
        missing_count += int(mask.sum())
        missing_examples.extend(f"{column}: {v!r}" for v in df[column][mask])
    if missing_count:
        findings.append(
            _finding(
                "missing_value_markers",
                "Cells holding a missing-value marker (empty, N/A, hyphen, null).",
                missing_count,
                missing_examples,
            )
        )

    # 5. Numeric columns stored as unparseable text.
    text_count = 0
    text_examples: list[str] = []
    for column in NUMERIC_COLUMNS:
        for value in df[column]:
            text = str(value).strip()
            if is_marker(text):
                continue
            if not PLAIN_NUMBER.fullmatch(text):
                text_count += 1
                text_examples.append(f"{column}: {text}")
    if text_count:
        findings.append(
            _finding(
                "numbers_stored_as_text",
                "Numeric cells that cannot be parsed as plain numbers "
                "(currency signs, decimal commas, digit grouping).",
                text_count,
                text_examples,
            )
        )

    # 6. Duplicates: exact rows and repeated keys.
    exact = int(df.duplicated(keep="first").sum())
    if exact:
        findings.append(
            _finding("exact_duplicate_rows", "Rows that are exact copies of an earlier row.", exact, [])
        )
    key_columns = config.get("quality", {}).get("duplicate_key_columns", KEY_COLUMNS)
    keyed = int(df.duplicated(subset=key_columns, keep="first").sum()) - exact
    if keyed > 0:
        findings.append(
            _finding(
                "conflicting_duplicate_keys",
                "Rows repeating an earlier (date, channel, campaign) key with different values.",
                keyed,
                [],
            )
        )

    # 7. Impossible values (checked on a tentative numeric parse).
    impressions = _tentative_numeric(df["impressions"])
    clicks = _tentative_numeric(df["clicks"])
    conversions = _tentative_numeric(df["conversions"])
    spend = _tentative_numeric(df["spend"])
    negative_spend = int((spend < 0).sum())
    clicks_over = int((clicks > impressions).sum())
    conversions_over = int((conversions > clicks).sum())
    impossible = negative_spend + clicks_over + conversions_over
    if impossible:
        findings.append(
            _finding(
                "impossible_values",
                f"Funnel logic violations: {negative_spend} negative spend, "
                f"{clicks_over} clicks above impressions, "
                f"{conversions_over} conversions above clicks.",
                impossible,
                [],
            )
        )

    # 8. Suspected extra-digit outliers.
    min_ratio = float(config["cleaning"].get("outlier_min_ratio", 8.0))
    frame = pd.DataFrame({"campaign": df["campaign"], "value": impressions})
    median = frame.groupby("campaign")["value"].transform("median")
    ratio = frame["value"] / median.where(median > 0)
    outliers = int((ratio >= min_ratio).sum())
    if outliers:
        findings.append(
            _finding(
                "suspected_digit_outliers",
                f"Impressions at least {min_ratio:g}x their campaign median, "
                "consistent with an extra typed digit.",
                outliers,
                [f"{int(v):,}" for v in frame["value"][ratio >= min_ratio]],
            )
        )

    return findings
