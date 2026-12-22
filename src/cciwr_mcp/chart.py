"""Percentile-box chart of a point_projection result, rendered to PNG.

Drawn from the same result dict as the table, so chart and numbers always agree.
Uses matplotlib's object API (Figure, not pyplot): no global state, safe in the
worker threads the MCP SDK runs tools in.
"""

import io
import textwrap

from matplotlib.figure import Figure
from matplotlib.patches import Patch, Rectangle
from matplotlib.patheffects import Normal, Stroke

from cciwr_mcp import dataset as ds

# IPCC AR6 scenario hues (blue / orange / red), adjusted to pass colour-vision
# and lightness checks on white.
SCENARIO_COLOURS = {"ssp126": "#2E6FBA", "ssp370": "#E98A22", "ssp585": "#A8232A"}
TEXT = "#2b2b2b"
MUTED = "#6b6b6b"
GRID = "#e6e6e6"

AXIS_LIMIT = 100  # % change; the y axis always spans -100 to +100
BOX_WIDTH = 0.2
OFFSETS = {"ssp126": -0.26, "ssp370": 0.0, "ssp585": 0.26}


def _coord(value: float, pos: str, neg: str) -> str:
    return f"{abs(value):g}°{pos if value >= 0 else neg}"


def _agreement_label(agreement: dict) -> tuple[str, bool]:
    down, up = agreement["share_decrease"], agreement["share_increase"]
    text = f"{down:.0%}↓" if down >= up else f"{up:.0%}↑"
    return text, agreement["direction"] != "no robust direction"


def off_scale_labels(change_percent: dict) -> dict[int, str]:
    """Percentiles beyond the fixed axis, as text for the edge they are cut at.

    Returns {+AXIS_LIMIT: "P50 +124%\\nP90 +306%", -AXIS_LIMIT: ...}, only for
    edges that some percentile crosses.
    """
    labels = {}
    # All five percentiles on each edge: when the whole box is beyond the axis,
    # the label must still give the full P10-P90 range.
    order = ("p10", "p25", "p50", "p75", "p90")
    for edge, keys in ((AXIS_LIMIT, order), (-AXIS_LIMIT, order[::-1])):
        beyond = [k for k in keys if change_percent[k] * edge > AXIS_LIMIT * AXIS_LIMIT]
        if beyond:
            labels[edge] = "\n".join(f"{k.upper()} {change_percent[k]:+.0f}%" for k in beyond)
    return labels


BASE_HEIGHT = 5.4  # inches, for the full ensemble
SUBSET_NOTES = (ds.SINGLE_GHM_CAVEAT, ds.SINGLE_GCM_CAVEAT)


class NothingToPlot(ValueError):
    """No scenario/period has enough members: an empty chart would mislead."""


def percentile_box_png(result: dict) -> bytes:
    rows = result["results"]
    ok = [r for r in rows if not r["insufficient_members"]]
    if not ok:
        raise NothingToPlot(
            "No chart: no scenario or period has enough valid members at this location."
        )
    q, cell, base = result["query"], result["cell"], result["baseline"]
    subset = result.get("members_filter")

    # Layout in inches from the top or the bottom edge. A member subset adds a
    # header line and footer notes: the figure grows and nothing else moves, so
    # charts of the full ensemble are drawn exactly as before.
    subset_notes = [c for c in result["caveats"] if c in SUBSET_NOTES] if subset else []
    subset_lines = textwrap.wrap(subset["label"], 120) if subset else []
    extra_top = 0.2 * len(subset_lines)
    extra_bottom = 0.15 * len(subset_notes)
    height = BASE_HEIGHT + extra_top + extra_bottom

    def from_top(inches: float) -> float:
        return 1 - inches / height

    def from_bottom(inches: float) -> float:
        return (inches + extra_bottom) / height

    fig = Figure(figsize=(9, height), dpi=150)
    ax = fig.add_axes((0.08, from_bottom(0.2 * BASE_HEIGHT), 0.9, 0.555 * BASE_HEIGHT / height))

    # Fixed scale, so charts compare across places and variables. Marks beyond it
    # are clipped by the axes and their values written at the edge.
    ax.set_ylim(-AXIS_LIMIT, AXIS_LIMIT)
    ax.set_yticks(range(-AXIS_LIMIT, AXIS_LIMIT + 1, 20))
    off_scale = False

    for r in rows:
        x = ds.HORIZONS.index(r["horizon"]) + OFFSETS[r["ssp"]]
        colour = SCENARIO_COLOURS[r["ssp"]]
        if r["insufficient_members"]:
            ax.text(x, 0, "n/a", ha="center", va="bottom", fontsize=8, color=MUTED)
            continue
        c = r["change_percent"]
        # Nested percentile boxes: light P10-P90, darker P25-P75, median line.
        for low, high, alpha, zorder in (("p10", "p90", 0.18, 2), ("p25", "p75", 0.45, 3)):
            ax.add_patch(
                Rectangle(
                    (x - BOX_WIDTH / 2, c[low]), BOX_WIDTH, c[high] - c[low],
                    facecolor=colour, alpha=alpha, edgecolor="none", zorder=zorder,
                )
            )
        ax.add_patch(
            Rectangle(
                (x - BOX_WIDTH / 2, c["p10"]), BOX_WIDTH, c["p90"] - c["p10"],
                facecolor="none", edgecolor=colour, lw=0.9, zorder=3,
            )
        )
        ax.hlines(
            c["p50"], x - BOX_WIDTH / 2, x + BOX_WIDTH / 2, color=colour, lw=2.6, zorder=4,
            path_effects=[Stroke(linewidth=4.6, foreground="white"), Normal()],  # halo: visible on the dark box
        )
        # Agreement labels in a fixed row just above the plot: never hit a box.
        text, robust = _agreement_label(r["agreement"])
        ax.text(
            x, 1.02, text, transform=ax.get_xaxis_transform(), ha="center", va="bottom",
            fontsize=7.5, color=TEXT if robust else MUTED, fontweight="bold" if robust else "normal",
        )
        for edge, label in off_scale_labels(c).items():
            off_scale = True
            ax.text(
                x, edge - 2 if edge > 0 else edge + 2, label, ha="center", va="top" if edge > 0 else "bottom",
                fontsize=6.5, color=TEXT, zorder=5, linespacing=1.3,
                bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor=colour, lw=0.8),
            )

    ax.axhline(0, color="#8c8c8c", lw=0.9, zorder=1)
    ax.set_xticks(range(len(ds.HORIZONS)), [ds.HORIZON_PERIODS[h] for h in ds.HORIZONS])
    ax.set_xlim(-0.55, len(ds.HORIZONS) - 0.45)
    ax.set_ylabel("Change vs 1985-2014 (%)", color=TEXT, fontsize=9)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:+.0f}" if v else "0")
    ax.grid(axis="y", color=GRID, lw=0.8, zorder=0)
    ax.tick_params(colors=MUTED, labelcolor=TEXT, labelsize=8.5)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bdbdbd")

    # Title, subtitle, legend
    title = (
        f"{result['variable']['description']} ({q['variable']}, {q['season']}), "
        f"grid cell {_coord(cell['lat'], 'N', 'S')}, {_coord(cell['lon'], 'E', 'W')}"
    )
    fig.text(0.02, from_top(0.045 * BASE_HEIGHT), title, fontsize=12, fontweight="bold", color=TEXT, va="top")
    n_min, n_max = min(r["n_valid"] for r in ok), max(r["n_valid"] for r in ok)
    n_range = f"{n_min}" if n_min == n_max else f"{n_min} to {n_max}"
    members = f"{n_range} of {ok[0]['n_possible']} members"
    season = "" if q["season"] == "yearly" else f"Season {q['season']}: {result['season_description']}. "
    baseline = f"Baseline 1985-2014: median {base['median']} {base['units']}." if base["n_members"] else ""
    subset_line = "".join(f"\n{line}" for line in subset_lines)
    fig.text(
        0.02, from_top(0.095 * BASE_HEIGHT),
        f"{season}{baseline}\nLight box: P10-P90, dark box: P25-P75, line: median, across {members}.{subset_line}",
        fontsize=8.5, color=MUTED, va="top", linespacing=1.5,
    )
    fig.legend(
        handles=[
            Patch(facecolor=SCENARIO_COLOURS[s], alpha=0.6, edgecolor=SCENARIO_COLOURS[s], label=ds.SSP_LABELS[s])
            for s in ds.SSPS
        ],
        loc="upper left", bbox_to_anchor=(0.015, from_top(0.16 * BASE_HEIGHT + extra_top)), ncol=3, frameon=False,
        fontsize=8.5, handlelength=1.2, columnspacing=1.6, labelcolor=TEXT,
    )

    # Footer: how to read it, missing data, source
    notes = [
        "Percentiles show the spread of ensemble members (hydrological x climate model combinations), "
        "not probabilities.",
        "↓/↑: share of members projecting a decrease/increase; bold = robust (at least 80% agree), "
        "grey = no robust direction.",
    ]
    if len(ok) < len(rows):
        notes.append("n/a: too few members after excluding near-zero baselines; no percentiles shown.")
    if off_scale:
        notes.append(
            f"Axis fixed at -{AXIS_LIMIT}% to +{AXIS_LIMIT}%: marks beyond it are cut off; their values are written at the edge."
        )
    notes += subset_notes
    notes.append("Source: CCIWR (Earth Blox), Döll et al. 2026, Geosci. Commun., doi:10.5194/gc-9-473-2026")
    fig.text(0.02, from_bottom(0.105 * BASE_HEIGHT), "\n".join(notes), fontsize=7, color=MUTED, va="top", linespacing=1.5)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    return buf.getvalue()
