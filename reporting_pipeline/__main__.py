"""Command line interface: one command from raw CSV to finished report.

Usage:
    python -m reporting_pipeline --input data/raw.csv --config config.yaml --output report.html
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from . import clean, ingest, quality, report, transform
from .ingest import SchemaError


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m reporting_pipeline",
        description="Turn a messy marketing CSV into a self-contained HTML report.",
    )
    parser.add_argument("--input", required=True, help="Path to the raw CSV or Excel file.")
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to the YAML configuration file (default: config.yaml).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Path of the HTML report (default: output.report_path from the config).",
    )
    parser.add_argument(
        "--stakeholder-output",
        default=None,
        help=(
            "Path of the stakeholder edition of the report "
            "(default: output.stakeholder_report_path from the config)."
        ),
    )
    parser.add_argument(
        "--cleaning-log",
        default=None,
        help="Path of the cleaning log JSON (default: output.cleaning_log_path from the config).",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"Error: config file not found: {config_path}", file=sys.stderr)
        return 1
    with open(config_path, encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    try:
        df = ingest.load(args.input, config)
    except (SchemaError, FileNotFoundError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print(f"Loaded {len(df)} rows and {len(df.columns)} columns from {args.input}")

    diagnosis = quality.diagnose(df, config)
    flagged = sum(finding["count"] for finding in diagnosis)
    print(f"Diagnosis: {len(diagnosis)} checks flagged {flagged} suspect values")

    rows_in = len(df)
    df, entries = clean.run(df, config)
    rows_out = len(df)
    rules_changed = sum(1 for entry in entries if entry["rows_affected"])
    print(
        f"Cleaning: {rules_changed} of {len(entries)} rules changed data "
        f"({rows_in} rows in, {rows_out} rows out)"
    )

    df = transform.prepare(df, config)

    output_config = config.get("output") or {}
    report_path = Path(args.output or output_config.get("report_path", "report.html"))
    stakeholder_path = Path(
        args.stakeholder_output
        or output_config.get("stakeholder_report_path", "stakeholder_report.html")
    )
    log_path = Path(args.cleaning_log or output_config.get("cleaning_log_path", "cleaning_log.json"))

    report.render(
        df, diagnosis, entries, rows_in, rows_out, config, report_path, log_path, stakeholder_path
    )
    print(f"Report written to {report_path} (documentation edition)")
    print(f"Report written to {stakeholder_path} (stakeholder edition)")
    print(f"Cleaning log written to {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
