"""Two full runs with the same seed and a fixed timestamp are byte-identical."""

import subprocess
import sys

from conftest import ROOT


def run(command, **kwargs):
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, **kwargs
    )
    assert result.returncode == 0, result.stderr
    return result


def test_generator_is_deterministic(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for outdir in (first, second):
        run([sys.executable, "scripts/generate_data.py", "--outdir", str(outdir)])
    for name in ("raw_marketing_data.csv", "data_manifest.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_full_pipeline_is_deterministic(tmp_path):
    data_dir = tmp_path / "data"
    run([sys.executable, "scripts/generate_data.py", "--outdir", str(data_dir)])

    outputs = []
    for label in ("first", "second"):
        outdir = tmp_path / label
        run(
            [
                sys.executable,
                "-m",
                "reporting_pipeline",
                "--input",
                str(data_dir / "raw_marketing_data.csv"),
                "--config",
                "config.yaml",
                "--output",
                str(outdir / "report.html"),
                "--stakeholder-output",
                str(outdir / "stakeholder_report.html"),
                "--cleaning-log",
                str(outdir / "cleaning_log.json"),
            ]
        )
        outputs.append(outdir)

    first, second = outputs
    # config.yaml pins output.fixed_timestamp, so the comparison is exact.
    for name in ("report.html", "stakeholder_report.html", "cleaning_log.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name
