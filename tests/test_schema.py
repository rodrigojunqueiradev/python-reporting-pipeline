"""Schema validation at ingestion time."""

import pandas as pd
import pytest

from reporting_pipeline import ingest
from reporting_pipeline.ingest import SchemaError

from conftest import ROOT


def test_example_file_matches_schema(raw_df, config):
    assert list(raw_df.columns) == list(config["columns"].keys())
    assert len(raw_df) > 0
    # Ingestion must never guess types: every column arrives as text.
    for column in raw_df.columns:
        assert pd.api.types.is_string_dtype(raw_df[column]), column


def test_missing_column_raises_clear_error(tmp_path, config):
    path = tmp_path / "broken.csv"
    path.write_text(
        "date,channel,campaign,impressions,clicks,spend,conversions\n"
        "2026-01-01,Email,Promo Blast,100,10,5.00,1\n",
        encoding="utf-8",
    )
    with pytest.raises(SchemaError) as excinfo:
        ingest.load(path, config)
    message = str(excinfo.value)
    assert "revenue" in message
    assert "config.yaml" in message


def test_column_mapping_renames_source_columns(tmp_path, config):
    path = tmp_path / "renamed.csv"
    path.write_text(
        "Day,channel,campaign,impressions,clicks,spend,conversions,revenue\n"
        "2026-01-01,Email,Promo Blast,100,10,5.00,1,50.00\n",
        encoding="utf-8",
    )
    remapped = {**config, "columns": {**config["columns"], "date": "Day"}}
    df = ingest.load(path, remapped)
    assert list(df.columns) == list(config["columns"].keys())
    assert df.loc[0, "date"] == "2026-01-01"


def test_extra_columns_are_dropped(tmp_path, config):
    path = tmp_path / "extra.csv"
    path.write_text(
        "date,channel,campaign,impressions,clicks,spend,conversions,revenue,notes\n"
        "2026-01-01,Email,Promo Blast,100,10,5.00,1,50.00,hello\n",
        encoding="utf-8",
    )
    df = ingest.load(path, config)
    assert "notes" not in df.columns
    assert list(df.columns) == list(config["columns"].keys())


def test_unsupported_format_raises(tmp_path, config):
    path = tmp_path / "data.parquet"
    path.write_text("not really parquet", encoding="utf-8")
    with pytest.raises(ValueError):
        ingest.load(path, config)


def test_missing_file_raises(config):
    with pytest.raises(FileNotFoundError):
        ingest.load(ROOT / "examples" / "does_not_exist.csv", config)
