"""Ingestion: read the raw file with every column as text and validate the schema.

All columns are read as strings on purpose. Marketing exports routinely mix
currency symbols, decimal commas and missing-value markers inside numeric
columns; letting the reader guess types would corrupt values before the
cleaning step ever sees them. The pipeline owns every type conversion.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd


class SchemaError(Exception):
    """Raised when the input file does not match the configured schema."""


def load(path: str | Path, config: dict) -> pd.DataFrame:
    """Read a CSV or Excel file as all-text and rename columns to canonical names.

    The ``columns`` section of the config maps canonical names (keys) to the
    column names expected in the input file (values). Extra columns in the
    input are dropped; missing columns raise :class:`SchemaError` with a
    message that names exactly what was not found.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".csv":
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    elif suffix in (".xlsx", ".xls"):
        try:
            df = pd.read_excel(path, dtype=str, keep_default_na=False)
        except ImportError as error:
            raise ValueError(
                "Reading Excel files requires the optional 'openpyxl' package "
                "(pip install openpyxl). Alternatively, export the sheet as CSV."
            ) from error
    else:
        raise ValueError(
            f"Unsupported input format '{suffix}'. Expected a .csv or .xlsx file."
        )

    column_map: dict[str, str] = config["columns"]
    missing = [source for source in column_map.values() if source not in df.columns]
    if missing:
        raise SchemaError(
            "Input file does not match the configured schema. "
            f"Missing columns: {', '.join(sorted(missing))}. "
            f"Columns found in the file: {', '.join(df.columns)}. "
            "Check the 'columns' section of config.yaml."
        )

    source_order = list(column_map.values())
    rename = {source: canonical for canonical, source in column_map.items()}
    df = df[source_order].rename(columns=rename)

    # Guarantee plain string cells everywhere, including empty ones, so the
    # cleaning rules never have to reason about NaN at the text stage.
    df = df.fillna("")
    return df
