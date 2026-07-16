"""Shared fixtures: the committed example dataset and its manifest are the
ground truth for the cleaning tests."""

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reporting_pipeline import clean, ingest  # noqa: E402  (path set above)


@pytest.fixture(scope="session")
def config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@pytest.fixture(scope="session")
def manifest() -> dict:
    with open(ROOT / "examples" / "data_manifest.json", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="session")
def raw_df(config):
    return ingest.load(ROOT / "examples" / "raw_marketing_data.csv", config)


@pytest.fixture(scope="session")
def cleaned(raw_df, config):
    """The fully cleaned frame (original row index preserved) plus the log by rule."""
    df, entries = clean.run(raw_df, config)
    return df, {entry["rule"]: entry for entry in entries}
