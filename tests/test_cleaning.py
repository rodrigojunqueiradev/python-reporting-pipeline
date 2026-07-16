"""One test per cleaning rule, using the generator manifest as ground truth.

The manifest maps every planted inconsistency to its raw row index, the dirty
value and the expected clean value. The cleaned DataFrame keeps the original
row index, so each expectation can be checked directly.
"""

import pandas as pd
import pytest


def records(manifest, issue):
    return manifest["issues"][issue]["records"]


def test_standardize_dates(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "mixed_date_formats")
    for record in expected:
        assert df.loc[record["row"], "date"] == pd.Timestamp(record["clean"])
    assert log["standardize_dates"]["rows_affected"] == len(expected)


def test_canonicalize_channels(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "inconsistent_channel_names")
    for record in expected:
        assert df.loc[record["row"], "channel"] == record["clean"]
    assert log["canonicalize_channels"]["rows_affected"] == len(expected)
    # No stray labels survive anywhere, not just in the planted rows.
    assert set(df["channel"]) <= {"Google Ads", "Meta", "LinkedIn", "Email"}


def test_trim_whitespace_and_case(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "whitespace_and_case")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == record["clean"]
    assert log["trim_whitespace"]["rows_affected"] == len(expected)


def test_normalize_decimal_separators(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "mixed_decimal_separators")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == pytest.approx(record["clean"], abs=0.005)
    assert log["normalize_decimal_separators"]["rows_affected"] >= len(expected)


def test_strip_currency_formatting(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "currency_formatting")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == pytest.approx(record["clean"], abs=0.005)
    assert log["strip_currency_symbols"]["rows_affected"] > 0


def test_handle_missing_values(cleaned, manifest, config):
    df, log = cleaned
    expected = records(manifest, "missing_values")
    fill = config["cleaning"]["missing_numeric_fill"]
    for record in expected:
        assert df.loc[record["row"], record["column"]] == fill
    assert log["handle_missing_values"]["rows_affected"] == len(expected)


def test_remove_duplicates(cleaned, manifest, raw_df):
    df, log = cleaned
    expected = records(manifest, "duplicates")
    for record in expected:
        # The appended duplicate is gone; its source row survived.
        assert record["row"] not in df.index
        assert record["duplicate_of"] in df.index
    assert log["remove_duplicates"]["rows_affected"] == len(expected)
    assert not df.duplicated(subset=["date", "channel", "campaign"]).any()
    assert len(df) == len(raw_df) - len(expected)


def test_fix_impossible_values(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "impossible_values")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == pytest.approx(record["clean"], abs=0.005)
    assert log["fix_impossible_values"]["rows_affected"] == len(expected)
    # The invariants hold globally after cleaning.
    assert (df["spend"] >= 0).all()
    assert (df["clicks"] <= df["impressions"]).all()
    assert (df["conversions"] <= df["clicks"]).all()


def test_correct_digit_outliers(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "digit_typo_outlier")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == record["clean"]
    assert log["correct_digit_outliers"]["rows_affected"] == len(expected)


def test_coerce_numeric_types(cleaned, manifest):
    df, log = cleaned
    expected = records(manifest, "numbers_as_text")
    for record in expected:
        assert df.loc[record["row"], record["column"]] == record["clean"]
    assert log["coerce_numeric_types"]["rows_affected"] == len(expected)
    for column in ("impressions", "clicks", "conversions"):
        assert pd.api.types.is_integer_dtype(df[column]), column
    for column in ("spend", "revenue"):
        assert pd.api.types.is_float_dtype(df[column]), column


def test_rules_can_be_disabled(raw_df, config):
    from reporting_pipeline import clean

    toggled = {
        **config,
        "cleaning": {
            **config["cleaning"],
            "rules": {**config["cleaning"]["rules"], "remove_duplicates": False},
        },
    }
    df, entries = clean.run(raw_df, toggled)
    by_rule = {entry["rule"]: entry for entry in entries}
    assert by_rule["remove_duplicates"]["enabled"] is False
    assert by_rule["remove_duplicates"]["rows_affected"] == 0
    # With deduplication off, the planted duplicates survive.
    assert df.duplicated(subset=["date", "channel", "campaign"]).any()
