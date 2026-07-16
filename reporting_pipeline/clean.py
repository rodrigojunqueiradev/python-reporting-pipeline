"""Documented, rule-by-rule data cleaning.

This is the heart of the pipeline. Every rule follows the same contract:

* it fixes exactly one class of data problem, deterministically;
* it returns the modified DataFrame plus a structured log entry recording
  what was detected, how many rows were affected, the action taken and a
  small before/after sample;
* it can be switched off individually in ``config.yaml`` under
  ``cleaning.rules``.

Nothing is corrected silently. A rule that changes zero rows still reports
itself, so the cleaning log always tells the full story.

Execution order (fixed, because later rules depend on earlier ones):

1.  trim_whitespace            text hygiene first, so matching works
2.  standardize_dates          mixed date formats to one calendar type
3.  canonicalize_channels      label variants and typos to canonical names
4.  handle_missing_values      missing-value markers to an explicit policy
5.  strip_currency_symbols     "R$ 1.234,56" loses its currency dressing
6.  normalize_decimal_separators  decimal commas and thousands separators
7.  coerce_numeric_types       text becomes real numbers, at last
8.  remove_duplicates          exact copies and same-key conflicts
9.  fix_impossible_values      negative spend, clicks > impressions, ...
10. correct_digit_outliers     "extra digit" typos, e.g. one zero too many

The DataFrame keeps its original row index throughout, so every sample in
the log can be traced back to a physical row of the input file.
"""

from __future__ import annotations

import re
from datetime import datetime

import pandas as pd

NUMERIC_COLUMNS = ["impressions", "clicks", "spend", "conversions", "revenue"]
INTEGER_COLUMNS = ["impressions", "clicks", "conversions"]
MONEY_COLUMNS = ["spend", "revenue"]
KEY_COLUMNS = ["date", "channel", "campaign"]

# R$, $, euro and pound signs, non-breaking spaces and regular spaces.
CURRENCY_CHARS = r"[R$€£  ]"
# Digit-grouped integers such as 1,234 or 12,345,678.
THOUSANDS_ONLY = re.compile(r"-?\d{1,3}(,\d{3})+")
# Decimal-comma numbers such as 123,4 or 123,45.
DECIMAL_COMMA = re.compile(r"-?\d+,\d{1,2}")

SAMPLE_LIMIT = 5


def _new_entry(rule: str, title: str, problem: str, action: str) -> dict:
    return {
        "rule": rule,
        "title": title,
        "problem": problem,
        "action": action,
        "enabled": True,
        "rows_affected": 0,
        "samples": [],
    }


def _add_sample(entry: dict, row, column: str, before, after) -> None:
    if len(entry["samples"]) < SAMPLE_LIMIT:
        entry["samples"].append(
            {"row": int(row), "column": column, "before": str(before), "after": str(after)}
        )


def _show(value) -> str:
    """Render a cell for the log so that whitespace and emptiness are visible."""
    text = str(value)
    return f'"{text}"' if text != text.strip() or text == "" else text


def standardize_number_string(value: str) -> str:
    """Normalize one numeric string to plain dot-decimal notation.

    Handles the three real-world shapes deterministically:

    * both separators present: the one that appears last is the decimal
      separator ("1.234,56" -> "1234.56", "1,234.56" -> "1234.56");
    * only commas, grouped in threes: thousands separator ("12,345" -> "12345");
    * only one comma with one or two trailing digits: decimal comma
      ("123,45" -> "123.45").
    """
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            return value.replace(".", "").replace(",", ".")
        return value.replace(",", "")
    if "," in value:
        if THOUSANDS_ONLY.fullmatch(value):
            return value.replace(",", "")
        if DECIMAL_COMMA.fullmatch(value):
            return value.replace(",", ".")
    return value


# ---------------------------------------------------------------------------
# Rule 1: whitespace and casing
# ---------------------------------------------------------------------------

def trim_whitespace(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    entry = _new_entry(
        "trim_whitespace",
        "Trim whitespace and normalize casing",
        "Cells contained leading or trailing spaces, repeated internal spaces, "
        "or inconsistent casing in campaign names.",
        "Stripped surrounding whitespace in every column, collapsed repeated "
        "internal spaces, and converted campaign names to title case.",
    )
    df = df.copy()
    changed_rows: set[int] = set()
    for column in df.columns:
        original = df[column]
        cleaned = original.str.strip().str.replace(r"\s+", " ", regex=True)
        if column == "campaign":
            cleaned = cleaned.str.title()
        mask = cleaned != original
        for row in df.index[mask]:
            _add_sample(entry, row, column, _show(original.loc[row]), cleaned.loc[row])
        changed_rows.update(int(r) for r in df.index[mask])
        df[column] = cleaned
    entry["rows_affected"] = len(changed_rows)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 2: dates
# ---------------------------------------------------------------------------

def standardize_dates(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    formats: list[str] = config["cleaning"]["date_formats"]
    entry = _new_entry(
        "standardize_dates",
        "Standardize date formats",
        "The date column mixed several formats (ISO, day/month/year, "
        "textual like '5 Jan 2026').",
        "Parsed every value against the accepted formats from config.yaml, "
        "in order, and converted the column to a real calendar date. Rows "
        "whose date matches no accepted format are dropped and logged.",
    )

    def parse(value: str):
        for fmt in formats:
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
        return None

    df = df.copy()
    original = df["date"]
    parsed = original.map(parse)
    unparseable = parsed.isna()
    iso = parsed.map(lambda d: d.strftime("%Y-%m-%d") if d is not None else None)
    changed = (~unparseable) & (iso != original)
    for row in df.index[changed]:
        _add_sample(entry, row, "date", original.loc[row], iso.loc[row])
    for row in df.index[unparseable]:
        _add_sample(entry, row, "date", _show(original.loc[row]), "row dropped (unparseable date)")

    df["date"] = parsed
    if unparseable.any():
        df = df.loc[~unparseable]
    df["date"] = pd.to_datetime(df["date"])
    entry["rows_affected"] = int(changed.sum()) + int(unparseable.sum())
    return df, entry


# ---------------------------------------------------------------------------
# Rule 3: channel labels
# ---------------------------------------------------------------------------

def canonicalize_channels(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    canonical: list[str] = config["channels"]["canonical"]
    aliases = {
        str(key).strip().lower(): value
        for key, value in (config["channels"].get("aliases") or {}).items()
    }
    unknown_action = config["cleaning"].get("unknown_channel_action", "keep")
    lookup = {name.lower(): name for name in canonical}
    entry = _new_entry(
        "canonicalize_channels",
        "Canonicalize channel names",
        "The same channel appeared under several labels (case variants, "
        "underscores, typos such as 'Gogle Ads').",
        "Normalized labels (lowercase, trimmed, underscores as spaces), then "
        "matched them against the canonical channel list and the alias map "
        f"from config.yaml. Unknown labels are set to '{unknown_action}'.",
    )

    def resolve(value: str):
        normalized = re.sub(r"\s+", " ", value.strip().lower().replace("_", " "))
        if normalized in lookup:
            return lookup[normalized]
        if normalized in aliases:
            return aliases[normalized]
        return None

    df = df.copy()
    original = df["channel"]
    resolved = original.map(resolve)
    unknown = resolved.isna()
    changed = (~unknown) & (resolved != original)
    for row in df.index[changed]:
        _add_sample(entry, row, "channel", original.loc[row], resolved.loc[row])
    for row in df.index[unknown]:
        after = "row dropped (unknown channel)" if unknown_action == "drop" else "kept as-is (unknown channel)"
        _add_sample(entry, row, "channel", _show(original.loc[row]), after)

    df["channel"] = resolved.where(~unknown, original)
    if unknown_action == "drop" and unknown.any():
        df = df.loc[~unknown]
    entry["rows_affected"] = int(changed.sum()) + int(unknown.sum())
    return df, entry


# ---------------------------------------------------------------------------
# Rule 4: missing values
# ---------------------------------------------------------------------------

def handle_missing_values(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    markers = {str(m).strip().lower() for m in config["cleaning"]["missing_markers"]}
    markers.add("")
    fill = config["cleaning"].get("missing_numeric_fill", 0)
    entry = _new_entry(
        "handle_missing_values",
        "Handle missing values",
        "Missing data arrived in several disguises: empty cells, 'N/A', "
        "a lone hyphen, the word 'null'.",
        f"Metric cells matching a missing-value marker were set to {fill} "
        "(read as 'no activity recorded'). Rows missing a channel or "
        "campaign identifier are dropped, because they cannot be attributed.",
    )

    def is_marker(value) -> bool:
        return isinstance(value, str) and value.strip().lower() in markers

    df = df.copy()
    affected: set[int] = set()
    for column in NUMERIC_COLUMNS:
        mask = df[column].map(is_marker)
        for row in df.index[mask]:
            _add_sample(entry, row, column, _show(df.loc[row, column]), str(fill))
        affected.update(int(r) for r in df.index[mask])
        df.loc[mask, column] = str(fill)

    drop_mask = df["channel"].map(is_marker) | df["campaign"].map(is_marker)
    for row in df.index[drop_mask]:
        _add_sample(entry, row, "channel/campaign", _show(df.loc[row, "channel"]), "row dropped (no identifier)")
    affected.update(int(r) for r in df.index[drop_mask])
    if drop_mask.any():
        df = df.loc[~drop_mask]

    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 5: currency symbols
# ---------------------------------------------------------------------------

def strip_currency_symbols(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    entry = _new_entry(
        "strip_currency_symbols",
        "Strip currency formatting",
        "Money columns mixed plain numbers with formatted amounts such as "
        "'R$ 1.234,56' and '$1,234.56'.",
        "Removed currency signs and spacing from spend and revenue, leaving "
        "the digits and separators for the next rule to normalize.",
    )
    df = df.copy()
    affected: set[int] = set()
    for column in MONEY_COLUMNS:
        original = df[column]
        cleaned = original.str.replace(CURRENCY_CHARS, "", regex=True)
        mask = cleaned != original
        for row in df.index[mask]:
            _add_sample(entry, row, column, original.loc[row], cleaned.loc[row])
        affected.update(int(r) for r in df.index[mask])
        df[column] = cleaned
    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 6: decimal and thousands separators
# ---------------------------------------------------------------------------

def normalize_decimal_separators(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    entry = _new_entry(
        "normalize_decimal_separators",
        "Normalize decimal separators",
        "Money columns mixed decimal commas ('123,45'), dot decimals "
        "('123.45') and thousands-separated amounts ('1.234,56', '1,234.56').",
        "Rewrote every amount to plain dot-decimal notation. When both "
        "separators are present, the one appearing last is the decimal "
        "separator; comma-grouped digits are thousands; a single comma with "
        "one or two trailing digits is a decimal comma.",
    )
    df = df.copy()
    affected: set[int] = set()
    for column in MONEY_COLUMNS:
        original = df[column]
        cleaned = original.map(standardize_number_string)
        mask = cleaned != original
        for row in df.index[mask]:
            _add_sample(entry, row, column, original.loc[row], cleaned.loc[row])
        affected.update(int(r) for r in df.index[mask])
        df[column] = cleaned
    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 7: numeric coercion
# ---------------------------------------------------------------------------

def coerce_numeric_types(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    fill = config["cleaning"].get("missing_numeric_fill", 0)
    entry = _new_entry(
        "coerce_numeric_types",
        "Convert text to real numbers",
        "Count columns were stored as text, some with thousands separators "
        "('12,345'), so no arithmetic was possible on them.",
        "Removed digit grouping from count columns and converted all five "
        "metric columns to numeric types. Any value that still fails to "
        f"parse is logged and replaced with {fill}.",
    )
    df = df.copy()
    affected: set[int] = set()

    for column in INTEGER_COLUMNS:
        original = df[column]
        degrouped = original.map(
            lambda v: v.replace(",", "") if isinstance(v, str) and THOUSANDS_ONLY.fullmatch(v) else v
        )
        mask = degrouped != original
        for row in df.index[mask]:
            _add_sample(entry, row, column, original.loc[row], degrouped.loc[row])
        affected.update(int(r) for r in df.index[mask])
        df[column] = degrouped

    for column in NUMERIC_COLUMNS:
        numeric = pd.to_numeric(df[column], errors="coerce")
        failures = numeric.isna()
        for row in df.index[failures]:
            _add_sample(entry, row, column, _show(df.loc[row, column]), f"unparseable, set to {fill}")
        affected.update(int(r) for r in df.index[failures])
        numeric = numeric.fillna(fill)
        if column in INTEGER_COLUMNS:
            numeric = numeric.round().astype("int64")
        else:
            numeric = numeric.astype("float64")
        df[column] = numeric

    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 8: duplicates
# ---------------------------------------------------------------------------

def remove_duplicates(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    entry = _new_entry(
        "remove_duplicates",
        "Remove duplicate rows",
        "The file contained exact duplicate rows and near-duplicates: the "
        "same (date, channel, campaign) key reported twice with slightly "
        "different numbers.",
        "Dropped exact copies, then kept only the first occurrence of each "
        "(date, channel, campaign) key. First occurrence wins because it is "
        "the earliest record in the export, and the choice is deterministic.",
    )
    exact = df.duplicated(keep="first")
    for row in df.index[exact]:
        _add_sample(entry, row, "(all columns)", "exact copy of an earlier row", "row dropped")
    df = df.loc[~exact]

    near = df.duplicated(subset=KEY_COLUMNS, keep="first")
    for row in df.index[near]:
        _add_sample(
            entry,
            row,
            "(date, channel, campaign)",
            "same key as an earlier row, different values",
            "row dropped (first occurrence kept)",
        )
    df = df.loc[~near]

    entry["rows_affected"] = int(exact.sum()) + int(near.sum())
    return df, entry


# ---------------------------------------------------------------------------
# Rule 9: impossible values
# ---------------------------------------------------------------------------

def fix_impossible_values(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    entry = _new_entry(
        "fix_impossible_values",
        "Fix impossible values",
        "Some rows violated basic funnel logic: negative spend, more clicks "
        "than impressions, more conversions than clicks.",
        "Negative spend is treated as a sign-entry error and made positive. "
        "Clicks are capped at impressions and conversions are capped at "
        "clicks, the most conservative consistent correction.",
    )
    df = df.copy()
    affected: set[int] = set()

    negative = df["spend"] < 0
    for row in df.index[negative]:
        _add_sample(entry, row, "spend", df.loc[row, "spend"], abs(df.loc[row, "spend"]))
    affected.update(int(r) for r in df.index[negative])
    df.loc[negative, "spend"] = df.loc[negative, "spend"].abs()

    clicks_over = df["clicks"] > df["impressions"]
    for row in df.index[clicks_over]:
        _add_sample(entry, row, "clicks", df.loc[row, "clicks"], df.loc[row, "impressions"])
    affected.update(int(r) for r in df.index[clicks_over])
    df.loc[clicks_over, "clicks"] = df.loc[clicks_over, "impressions"]

    conversions_over = df["conversions"] > df["clicks"]
    for row in df.index[conversions_over]:
        _add_sample(entry, row, "conversions", df.loc[row, "conversions"], df.loc[row, "clicks"])
    affected.update(int(r) for r in df.index[conversions_over])
    df.loc[conversions_over, "conversions"] = df.loc[conversions_over, "clicks"]

    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Rule 10: digit-typo outliers
# ---------------------------------------------------------------------------

def correct_digit_outliers(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict]:
    columns = config["cleaning"].get("outlier_columns", ["impressions"])
    min_ratio = float(config["cleaning"].get("outlier_min_ratio", 8.0))
    max_corrected = float(config["cleaning"].get("outlier_max_corrected_ratio", 2.0))
    entry = _new_entry(
        "correct_digit_outliers",
        "Correct extra-digit outliers",
        "A value can be an order of magnitude too large because someone "
        "typed one zero too many.",
        "A value is corrected (divided by ten) only when it is at least "
        f"{min_ratio:g}x the median of its own campaign AND dividing it by "
        f"ten lands within {max_corrected:g}x of that median. Anything less "
        "clear-cut is left untouched: the rule prefers false negatives over "
        "silent data mangling.",
    )
    df = df.copy()
    affected: set[int] = set()
    for column in columns:
        median = df.groupby("campaign")[column].transform("median")
        ratio = df[column] / median.where(median > 0)
        mask = (ratio >= min_ratio) & ((ratio / 10.0) <= max_corrected)
        corrected = (df.loc[mask, column] / 10.0).round().astype(df[column].dtype)
        for row in df.index[mask]:
            _add_sample(entry, row, column, df.loc[row, column], corrected.loc[row])
        affected.update(int(r) for r in df.index[mask])
        df.loc[mask, column] = corrected
    entry["rows_affected"] = len(affected)
    return df, entry


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

RULES: list[tuple[str, object]] = [
    ("trim_whitespace", trim_whitespace),
    ("standardize_dates", standardize_dates),
    ("canonicalize_channels", canonicalize_channels),
    ("handle_missing_values", handle_missing_values),
    ("strip_currency_symbols", strip_currency_symbols),
    ("normalize_decimal_separators", normalize_decimal_separators),
    ("coerce_numeric_types", coerce_numeric_types),
    ("remove_duplicates", remove_duplicates),
    ("fix_impossible_values", fix_impossible_values),
    ("correct_digit_outliers", correct_digit_outliers),
]


def run(df: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, list[dict]]:
    """Apply every enabled cleaning rule in order and collect the log entries."""
    toggles = config["cleaning"].get("rules", {})
    entries: list[dict] = []
    for name, rule in RULES:
        if not toggles.get(name, True):
            entry = _new_entry(name, name.replace("_", " ").capitalize(), "", "")
            entry["enabled"] = False
            entry["action"] = "Rule disabled in config.yaml; no changes applied."
            entries.append(entry)
            continue
        df, entry = rule(df, config)
        entries.append(entry)
    return df, entries
