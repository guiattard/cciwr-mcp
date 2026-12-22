"""Consensus map of one scenario/period over a region, rendered to PNG.

Panel 1: median change per cell, hatched where fewer than 80% of members agree
on the direction. Panel 2 (with a threshold): share of members beyond it, as in
the bottom map of the CCIWR Explorer. Coastlines come from the dataset's own land
mask, so no map library is needed. Object API only (no pyplot): thread-safe.
"""

import io
import textwrap

import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from cciwr_mcp import dataset as ds
from cciwr_mcp.region import box_label

# ColorBrewer BrBG, 7 classes, neutral middle class for -10..+10 %
CHANGE_BOUNDS = [-50, -30, -10, 10, 30, 50]
CHANGE_COLOURS = ["#8c510a", "#d8b365", "#f6e8c3", "#f5f5f5", "#c7eae5", "#5ab4ac", "#01665e"]
# Share of members beyond the threshold, 5 classes; the top class (80-100 %) is robust
SHARE_BOUNDS = [0, 20, 40, 60, 80, 100]
DECREASE_RAMP = ["#ffffd4", "#fed98e", "#fe9929", "#d95f0e", "#993404"]  # ColorBrewer YlOrBr
INCREASE_RAMP = ["#f0f9e8", "#bae4bc", "#7bccc4", "#43a2ca", "#0868ac"]  # ColorBrewer GnBu
INSUFFICIENT = "#bdbdbd"
COAST = "#6f6f6f"
HATCH = "#3d3d3d"
TEXT = "#2b2b2b"
MUTED = "#6b6b6b"
HALF = 0.25  # half a 0.5° cell
FIG_WIDTH = 9.0  # inches
# Displayed height/width ratio of a panel. Boxes outside this range (strips such as
# 50° x 0.5°) are stretched to it, with a note, rather than drawn as a hairline.
DISPLAY_RATIO = (1 / 8, 5.0)


def _deg(value: float, pos: str, neg: str) -> str:
    return f"{abs(value):g}°{pos if value > 0 else neg if value < 0 else ''}"


def _hatch(lat: np.ndarray, lon: np.ndarray, mask: np.ndarray, per_cell: int) -> LineCollection:
    """'/' hatching drawn cell by cell, so it follows the grid exactly.

    Lines x - y = c in each cell's unit square, with c spaced 1/per_cell apart:
    they join across neighbouring cells into continuous diagonals.
    """
    offsets = np.arange(-(per_cell - 1), per_cell) / per_cell
    segments = []
    for i, j in zip(*np.nonzero(mask)):
        x0, y0 = lon[j] - HALF, lat[i] - HALF
        for c in offsets:
            (u0, v0), (u1, v1) = ((c, 0), (1, 1 - c)) if c >= 0 else ((0, -c), (1 + c, 1))
            segments.append([(x0 + 2 * HALF * u0, y0 + 2 * HALF * v0), (x0 + 2 * HALF * u1, y0 + 2 * HALF * v1)])
    return LineCollection(segments, colors=HATCH, linewidths=0.45, alpha=0.8, zorder=3)


def _coastline(lat: np.ndarray, lon: np.ndarray, land: np.ndarray) -> LineCollection:
    """Cell edges between land and non-land cells: a coastline that follows the grid."""
    segments = []
    for i, j in zip(*np.nonzero(land[:-1] != land[1:])):  # between rows i and i+1
        y = lat[i] + HALF
        segments.append([(lon[j] - HALF, y), (lon[j] + HALF, y)])
    for i, j in zip(*np.nonzero(land[:, :-1] != land[:, 1:])):  # between columns j and j+1
        x = lon[j] + HALF
        segments.append([(x, lat[i] - HALF), (x, lat[i] + HALF)])
    return LineCollection(segments, colors=COAST, linewidths=0.6, zorder=4)


def _pct(value: float) -> str:
    """+12, -3, and 0 rather than -0."""
    return "0" if round(value) == 0 else f"{value:+.0f}"


def _wrap(text: str, width_in: float, fontsize: float) -> str:
    """Wrap text to a width in inches (average glyph about 0.55 em wide)."""
    return textwrap.fill(text, max(16, int(width_in * 72 / (fontsize * 0.55))))


def _panel(ax, lat, lon, land, sufficient, values, cmap, norm, title: str, aspect: float, size: tuple) -> object:
    edges_lon = np.append(lon - HALF, lon[-1] + HALF)
    edges_lat = np.append(lat - HALF, lat[-1] + HALF)
    ax.pcolormesh(
        edges_lon, edges_lat, np.where(land & ~sufficient, 1.0, np.nan),
        cmap=ListedColormap([INSUFFICIENT]), vmin=0, vmax=1, zorder=1,
    )
    mesh = ax.pcolormesh(edges_lon, edges_lat, np.ma.masked_invalid(values), cmap=cmap, norm=norm, zorder=2)
    ax.add_collection(_coastline(lat, lon, land))
    ax.set_xlim(edges_lon[0], edges_lon[-1])
    ax.set_ylim(edges_lat[0], edges_lat[-1])
    ax.set_aspect(aspect)
    width_in, height_in = size
    # About one tick label per 0.8 inch across, one per half inch up, so labels never collide
    ax.xaxis.set_major_locator(MaxNLocator(nbins=max(2, int(width_in / 0.8)), steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=max(2, int(height_in / 0.5)), steps=[1, 2, 2.5, 5, 10]))
    ax.xaxis.set_major_formatter(lambda v, _: _deg(v, "E", "W"))
    ax.yaxis.set_major_formatter(lambda v, _: _deg(v, "N", "S"))
    ax.tick_params(labelsize=7.5, colors=MUTED, labelcolor=TEXT)
    for spine in ax.spines.values():
        spine.set_color("#bdbdbd")
    ax.set_title(_wrap(title, width_in + 0.6, 9.5), loc="left", fontsize=9.5, color=TEXT)
    return mesh


def consensus_map_png(result: dict, maps: dict) -> bytes:
    row = result["results"][0]
    cells = maps[(row["ssp"], row["horizon"])]
    grid = maps["grid"]

    # Plot with latitude ascending
    order = np.argsort(grid["lat"])
    lat, lon, land = grid["lat"][order], grid["lon"], grid["land"][order]
    cells = {k: v[order] for k, v in cells.items()}

    rule = result["threshold_rule"]
    n_panels = 2 if rule else 1
    width_deg = np.ptp(lon) + 2 * HALF
    height_deg = np.ptp(lat) + 2 * HALF
    cos_mid = np.cos(np.deg2rad(lat.mean()))
    true_ratio = height_deg / (width_deg * cos_mid)  # equal distances at mid-latitude
    ratio = float(np.clip(true_ratio, *DISPLAY_RATIO))
    stretch = max(ratio / true_ratio, true_ratio / ratio)  # 1 when drawn to scale
    aspect = ratio / true_ratio / cos_mid
    stacked = n_panels == 1 or ratio <= 0.6  # clearly wide regions: panels one above the other
    tall = ratio > 1.3  # tall regions: vertical colour bar, readable whatever the map width

    panel_h = min((8.2 if stacked else 4.0) * ratio, 6.5)
    panel_w = panel_h / ratio
    colourbar = 0.1 if tall else 0.75
    bar_kw = (
        dict(orientation="vertical", shrink=0.6, aspect=30, pad=0.03)
        if tall
        else dict(orientation="horizontal", shrink=0.7, aspect=40, pad=0.02)
    )

    # Header text, wrapped to the figure width; its height follows the number of lines
    q = result["query"]
    title = _wrap(f"{result['variable']['description']} ({q['variable']}, {q['season']}), region {box_label(q)}", FIG_WIDTH - 0.4, 11.5)
    g = row["regional"]
    if g["insufficient_members"]:
        regional = "Regional change: too few members for percentiles."
    else:
        c, a = g["change_percent"], g["agreement"]
        regional = (
            f"Regional change (per-member totals over the box): median {_pct(c['p50'])}% "
            f"(P10 {_pct(c['p10'])}% to P90 {_pct(c['p90'])}%); {a['share_decrease']:.0%} of members "
            f"project a decrease, {a['share_increase']:.0%} an increase."
        )
    when = f"{row['scenario_label']}, {row['period']} vs 1985-2014."
    if q["season"] != "yearly":
        when += f" Season {q['season']}: {result['season_description']}."
    subset = result.get("members_filter")
    lines = (when, regional, subset["label"]) if subset else (when, regional)
    subtitle = "\n".join(_wrap(line, FIG_WIDTH - 0.4, 8.5) for line in lines)
    title_h = 0.24 * (title.count("\n") + 1)
    subtitle_h = 0.2 * (subtitle.count("\n") + 1)
    header = 0.15 + title_h + 0.1 + subtitle_h + 0.25

    notes = [
        "Members are hydrological x climate model combinations; shares and percentiles describe the ensemble, not probabilities.",
        "Source: CCIWR (Earth Blox), Döll et al. 2026, Geosci. Commun., doi:10.5194/gc-9-473-2026",
    ]
    if subset:  # what the subset leaves out, before the source
        notes[1:1] = [c for c in result["caveats"] if c in (ds.SINGLE_GHM_CAVEAT, ds.SINGLE_GCM_CAVEAT)]
    if stretch > 1.05:
        direction = "north-south" if ratio > true_ratio else "east-west"
        notes.insert(0, f"Not to scale: the map is stretched {stretch:.0f}x {direction} so that a narrow box stays readable.")
    footer = 0.85 + 0.16 * len(notes)

    maps_h = n_panels * (panel_h + colourbar) if stacked else panel_h + colourbar
    height = header + maps_h + footer
    fig = Figure(figsize=(FIG_WIDTH, height), dpi=150, layout="compressed")
    fig.get_layout_engine().set(rect=(0.01, footer / height, 0.98, maps_h / height))
    axes = fig.subplots(n_panels if stacked else 1, 1 if stacked else n_panels, squeeze=False).ravel()

    # Panel 1: median change, hatched where members disagree on the direction
    change_cmap = ListedColormap(CHANGE_COLOURS)
    mesh = _panel(
        axes[0], lat, lon, land, cells["sufficient"], cells["median"], change_cmap,
        BoundaryNorm(CHANGE_BOUNDS, ncolors=len(CHANGE_COLOURS), extend="both"),
        "Median change across members (%)", aspect, (panel_w, panel_h),
    )
    not_robust = cells["sufficient"] & (np.nan_to_num(cells["share_decrease"]) < ds.ROBUST_AGREEMENT) & (
        np.nan_to_num(cells["share_increase"]) < ds.ROBUST_AGREEMENT
    )
    per_cell = int(np.clip(round(60 / len(lon)), 1, 4))
    axes[0].add_collection(_hatch(lat, lon, not_robust, per_cell))
    bar = fig.colorbar(mesh, ax=axes[0], **bar_kw)
    bar.set_ticks(CHANGE_BOUNDS, labels=[f"{b:+d}" for b in CHANGE_BOUNDS])
    bar.ax.tick_params(labelsize=7.5, colors=MUTED, labelcolor=TEXT)

    # Panel 2: share of members beyond the threshold
    if rule:
        ramp = DECREASE_RAMP if result["query"]["threshold_percent"] < 0 else INCREASE_RAMP
        mesh2 = _panel(
            axes[1], lat, lon, land, cells["sufficient"], cells["share_beyond"] * 100, ListedColormap(ramp),
            BoundaryNorm(SHARE_BOUNDS, ncolors=len(ramp)), f"Share of members with {rule} (%)",
            aspect, (panel_w, panel_h),
        )
        bar2 = fig.colorbar(mesh2, ax=axes[1], **bar_kw)
        bar2.set_ticks(SHARE_BOUNDS)
        bar2.ax.tick_params(labelsize=7.5, colors=MUTED, labelcolor=TEXT)

    # Header
    fig.text(0.02, 1 - 0.15 / height, title, fontsize=11.5, fontweight="bold", color=TEXT, va="top", linespacing=1.3)
    fig.text(
        0.02, 1 - (0.15 + title_h + 0.1) / height, subtitle, fontsize=8.5, color=MUTED, va="top", linespacing=1.5,
    )

    # Footer: key for grey and hatching, then how to read it and the source
    fig.legend(
        handles=[
            Patch(facecolor=INSUFFICIENT, label="Too few members (near-zero baseline or missing models)"),
            Patch(facecolor="white", edgecolor=HATCH, hatch="////", label=f"No robust direction (fewer than {ds.ROBUST_AGREEMENT:.0%} of members agree)"),
        ],
        loc="upper left", bbox_to_anchor=(0.015, (footer - 0.05) / height), ncol=2, frameon=False,
        fontsize=7.5, handlelength=1.6, columnspacing=1.5, labelcolor=TEXT,
    )
    fig.text(0.02, (footer - 0.42) / height, "\n".join(notes), fontsize=7, color=MUTED, va="top", linespacing=1.5)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    return buf.getvalue()
