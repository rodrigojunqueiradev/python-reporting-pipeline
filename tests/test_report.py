"""The two report editions: same numbers, different audiences.

The documentation edition carries the full data cleaning section; the
stakeholder edition omits it and carries a one-line footer note whose
counts must match the cleaning log.
"""

import json

import pytest

from conftest import ROOT


@pytest.fixture(scope="module")
def documentation_html() -> str:
    with open(ROOT / "examples" / "report.html", encoding="utf-8") as handle:
        return handle.read()


@pytest.fixture(scope="module")
def stakeholder_html() -> str:
    with open(ROOT / "examples" / "stakeholder_report.html", encoding="utf-8") as handle:
        return handle.read()


@pytest.fixture(scope="module")
def cleaning_log() -> dict:
    with open(ROOT / "examples" / "cleaning_log.json", encoding="utf-8") as handle:
        return json.load(handle)


def test_stakeholder_report_omits_cleaning_section(stakeholder_html, cleaning_log):
    assert 'id="data-cleaning"' not in stakeholder_html
    assert "What was wrong" not in stakeholder_html
    for entry in cleaning_log["rules"]:
        assert entry["title"] not in stakeholder_html, entry["rule"]
    assert "Stakeholder edition" in stakeholder_html
    assert "Documentation edition" not in stakeholder_html


def test_stakeholder_footer_note_counts_match_cleaning_log(stakeholder_html, cleaning_log):
    rows_adjusted = sum(entry["rows_affected"] for entry in cleaning_log["rules"])
    rules_applied = sum(1 for entry in cleaning_log["rules"] if entry["rows_affected"])
    assert "Data was validated and cleaned before analysis" in stakeholder_html
    assert f"{rows_adjusted:,} rows adjusted" in stakeholder_html
    assert f"{rules_applied:,} cleaning rules" in stakeholder_html
    assert "companion" in stakeholder_html


def test_documentation_report_contains_cleaning_section(documentation_html, cleaning_log):
    assert 'id="data-cleaning"' in documentation_html
    assert "Documentation edition" in documentation_html
    for entry in cleaning_log["rules"]:
        assert entry["title"] in documentation_html, entry["rule"]


def test_editions_share_the_same_numbers_and_charts(documentation_html, stakeholder_html):
    import re

    def charts(html):
        return re.findall(r'base64,([A-Za-z0-9+/=]+)', html)

    # Same three charts, byte for byte: both editions render from one state.
    assert charts(documentation_html) == charts(stakeholder_html)
    assert len(charts(stakeholder_html)) == 3
