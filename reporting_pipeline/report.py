"""Report generation: one self-contained HTML file plus a JSON cleaning log.

Charts are static matplotlib PNGs embedded as base64 data URIs, so the
report has zero external assets: no CDN, no JavaScript, no tracking. It can
be emailed, archived or opened from a USB stick and it will look the same.
"""

from __future__ import annotations

import base64
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless backend, must be set before importing pyplot

import matplotlib.pyplot as plt
from jinja2 import Environment, FileSystemLoader, select_autoescape
from matplotlib.ticker import FuncFormatter

from . import __version__, kpis

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"

# Chart chrome and series colors (validated categorical palette, light surface).
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
SECONDARY = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"
SERIES_SPEND = "#2a78d6"
SERIES_REVENUE = "#1baf7a"


# ---------------------------------------------------------------------------
# Formatting helpers (registered as Jinja2 filters)
# ---------------------------------------------------------------------------

def fmt_int(value) -> str:
    return "n/a" if value is None else f"{int(value):,}"


def fmt_money(value) -> str:
    return "n/a" if value is None else f"${value:,.2f}"


def fmt_pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.2f}%"


def fmt_x(value) -> str:
    return "n/a" if value is None else f"{value:.2f}x"


def _short_money(value: float) -> str:
    if value >= 1_000_000:
        return f"${value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"${value / 1_000:.1f}k"
    return f"${value:.0f}"


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------

def _new_axes(width: float = 8.6, height: float = 3.4):
    fig, ax = plt.subplots(figsize=(width, height), dpi=144)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    ax.set_axisbelow(True)
    return fig, ax


def _to_base64(fig) -> str:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=SURFACE, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _channel_chart(channels: list[dict]) -> str | None:
    if not channels:
        return None
    fig, ax = _new_axes()
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    labels = [row["channel"] for row in channels]
    positions = range(len(labels))
    width = 0.38
    for offset, key, color, label in (
        (-width / 2, "spend", SERIES_SPEND, "Spend"),
        (width / 2, "revenue", SERIES_REVENUE, "Revenue"),
    ):
        values = [row[key] for row in channels]
        ax.bar([p + offset for p in positions], values, width=width, color=color, label=label)
        for p, value in zip(positions, values):
            ax.annotate(
                _short_money(value),
                xy=(p + offset, value),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                fontsize=8,
                color=SECONDARY,
            )
    ax.set_xticks(list(positions), labels)
    for label in ax.get_xticklabels():
        label.set_color(SECONDARY)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _short_money(v)))
    ax.legend(frameon=False, fontsize=9, labelcolor=SECONDARY, loc="upper right")
    ax.margins(y=0.15)
    return _to_base64(fig)


def _trend_chart(rows: list[dict], granularity: str) -> str | None:
    if not rows:
        return None
    fig, ax = _new_axes()
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    positions = range(len(rows))
    if granularity == "weekly":
        labels = [datetime.strptime(r["period"], "%Y-%m-%d").strftime("%b %d") for r in rows]
    else:
        labels = [r["period"] for r in rows]
    for key, color, label in (
        ("spend", SERIES_SPEND, "Spend"),
        ("revenue", SERIES_REVENUE, "Revenue"),
    ):
        ax.plot(
            list(positions),
            [r[key] for r in rows],
            color=color,
            linewidth=2,
            marker="o",
            markersize=4,
            label=label,
        )
    ax.set_xticks(list(positions), labels, fontsize=8)
    for label in ax.get_xticklabels():
        label.set_color(SECONDARY)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _short_money(v)))
    ax.legend(frameon=False, fontsize=9, labelcolor=SECONDARY, loc="upper left")
    ax.margins(y=0.15)
    return _to_base64(fig)


def _roas_chart(top_rows: list[dict]) -> str | None:
    rows = [r for r in top_rows if r["roas"] is not None]
    if not rows:
        return None
    rows = list(reversed(rows))  # best campaign on top
    fig, ax = _new_axes(height=0.6 * len(rows) + 1.2)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set_visible(True)
    ax.spines["left"].set_color(BASELINE)
    positions = range(len(rows))
    ax.barh(list(positions), [r["roas"] for r in rows], height=0.55, color=SERIES_SPEND)
    ax.set_yticks(list(positions), [r["campaign"] for r in rows], fontsize=9)
    for label in ax.get_yticklabels():
        label.set_color(SECONDARY)
    for p, row in zip(positions, rows):
        ax.annotate(
            fmt_x(row["roas"]),
            xy=(row["roas"], p),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=8,
            color=SECONDARY,
        )
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}x"))
    ax.margins(x=0.12)
    return _to_base64(fig)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _highlights(totals: dict, channels: list[dict], ranking: dict) -> list[str]:
    lines = []
    if totals["roas"] is not None:
        lines.append(
            f"Overall the account returned {fmt_x(totals['roas'])} on "
            f"{fmt_money(totals['spend'])} of spend."
        )
    with_roas = [c for c in channels if c["roas"] is not None]
    if with_roas:
        best = max(with_roas, key=lambda c: c["roas"])
        lines.append(f"Best channel by ROAS: {best['channel']} at {fmt_x(best['roas'])}.")
    if ranking["top"]:
        leader = ranking["top"][0]
        lines.append(
            f"Best campaign: {leader['campaign']} ({leader['channel']}) at {fmt_x(leader['roas'])}."
        )
    return lines


def render(
    df,
    diagnosis: list[dict],
    cleaning_entries: list[dict],
    rows_in: int,
    rows_out: int,
    config: dict,
    report_path: str | Path,
    cleaning_log_path: str | Path,
    stakeholder_report_path: str | Path | None = None,
) -> None:
    """Render both report editions and persist the cleaning log JSON.

    Both editions come from the same template and the same computed state
    (same KPIs, same charts, same timestamp); they differ only in whether
    the data cleaning section is included:

    * documentation edition (``report_path``): full cleaning log section;
    * stakeholder edition (``stakeholder_report_path``): no cleaning
      section, just a one-line footer note pointing to the companion
      documentation report.
    """
    output_config = config.get("output") or {}
    generated_at = output_config.get("fixed_timestamp") or datetime.now(timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    totals = kpis.overall(df)
    channels = kpis.by_channel(df)
    granularity = (config.get("period") or {}).get("trend_granularity", "weekly")
    trend_rows = kpis.trend(df, granularity)
    kpi_config = config.get("kpis") or {}
    ranking = kpis.campaign_ranking(
        df,
        min_spend=float(kpi_config.get("min_spend_for_ranking", 0.0)),
        size=int(kpi_config.get("ranking_size", 5)),
    )

    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "j2"]),
    )
    env.filters.update(
        {"fmt_int": fmt_int, "fmt_money": fmt_money, "fmt_pct": fmt_pct, "fmt_x": fmt_x}
    )
    template = env.get_template("report.html.j2")

    context = dict(
        title="Marketing Performance Report",
        version=__version__,
        generated_at=generated_at,
        period={
            "start": df["date"].min().strftime("%Y-%m-%d"),
            "end": df["date"].max().strftime("%Y-%m-%d"),
            "days": int(df["date"].nunique()),
        },
        totals=totals,
        highlights=_highlights(totals, channels, ranking),
        cleaning={
            "rows_in": rows_in,
            "rows_out": rows_out,
            "rules_changed": sum(1 for e in cleaning_entries if e["rows_affected"]),
            "entries": cleaning_entries,
        },
        diagnosis=diagnosis,
        channels=channels,
        trend_rows=trend_rows,
        granularity=granularity,
        ranking=ranking,
        min_spend=float(kpi_config.get("min_spend_for_ranking", 0.0)),
        charts={
            "channel": _channel_chart(channels),
            "trend": _trend_chart(trend_rows, granularity),
            "roas": _roas_chart(ranking["top"]),
        },
        cleaning_note={
            "rows_adjusted": sum(entry["rows_affected"] for entry in cleaning_entries),
            "rules_applied": sum(1 for entry in cleaning_entries if entry["rows_affected"]),
        },
    )

    editions = [
        (report_path, True, "Documentation edition"),
    ]
    if stakeholder_report_path is not None:
        editions.append((stakeholder_report_path, False, "Stakeholder edition"))

    for path, include_cleaning, label in editions:
        html = template.render(
            **context, include_cleaning_section=include_cleaning, edition_label=label
        )
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(html)

    log = {
        "generated_at": generated_at,
        "pipeline_version": __version__,
        "input_rows": rows_in,
        "output_rows": rows_out,
        "diagnosis": diagnosis,
        "rules": cleaning_entries,
    }
    cleaning_log_path = Path(cleaning_log_path)
    cleaning_log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cleaning_log_path, "w", encoding="utf-8") as handle:
        json.dump(log, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
