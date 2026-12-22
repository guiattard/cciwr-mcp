"""region_summary and region_map: the ensemble over a latitude/longitude box.

Two kinds of numbers, both built with the same member rules as a point:
  - the regional change: per member, area-weighted future total / baseline total - 1,
    then percentiles and agreement across members;
  - area shares: the share of the box's land area where members robustly agree
    (cell by cell), and, with a threshold, where they go beyond it.
"""

import math

import numpy as np
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp import store
from cciwr_mcp.ensemble import (
    beyond_threshold,
    cell_statistics,
    summarise_baseline,
    summarise_members,
    valid_member_mask,
)
from cciwr_mcp.point import QueryError, members_filter_line, select_members, store_members, with_members_filter


def validate(
    south: float, north: float, west: float, east: float, variable: str, season: str,
    threshold_percent: float | None,
) -> None:
    if variable not in ds.VARIABLES:
        raise QueryError(f"Unknown variable {variable!r}. Choose one of: {', '.join(ds.VARIABLES)}.")
    if season not in ds.SEASONS:
        raise QueryError(f"Unknown season {season!r}. Choose one of: {', '.join(ds.SEASONS)}.")
    if not (-90 <= south < north <= 90):
        raise QueryError(f"Need -90 <= south < north <= 90, got south={south}, north={north}.")
    if not (-180 <= west < east <= 180):
        raise QueryError(
            f"Need -180 <= west < east <= 180, got west={west}, east={east}. "
            "Boxes crossing the 180° meridian are not supported."
        )
    max_lat, max_lon = ds.MAX_REGION_DEG
    tolerance = 1e-9  # 50.0 - (-0.1) ... decimal edges are not exact in binary
    if north - south > max_lat + tolerance or east - west > max_lon + tolerance:
        raise QueryError(
            f"Box too large ({north - south:g}° x {east - west:g}°); the maximum is "
            f"{max_lat:g}° of latitude x {max_lon:g}° of longitude. A single regional "
            "figure over a larger area mixes opposite changes: split it into smaller boxes."
        )
    if threshold_percent is not None and (
        not math.isfinite(threshold_percent) or threshold_percent == 0 or threshold_percent <= -100
    ):
        raise QueryError("threshold_percent must be negative (above -100) for a decrease, or positive for an increase.")


def region_projection(
    south: float, north: float, west: float, east: float, variable: str,
    season: str = "yearly", threshold_percent: float | None = None,
    combos: list[tuple[str, int]] | None = None, ghms=None, gcms=None,
) -> tuple[dict, dict]:
    """Read the box and summarise it. Returns (result, maps): result is
    JSON-serialisable; maps holds the per-cell arrays for drawing."""
    validate(south, north, west, east, variable, season, threshold_percent)
    subset = select_members(variable, ghms, gcms)
    future, baseline = store.read_region(
        variable, season, south, north, west, east, combos=combos, **store_members(subset)
    )
    query = dict(south=south, north=north, west=west, east=east, variable=variable,
                 season=season, threshold_percent=threshold_percent)
    return summarise_region(future, baseline, variable, season, threshold_percent, query, combos, subset)


def regional_members(future: np.ndarray, baseline: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per member: change of the area-weighted total, and mean baseline (mm).

    future, baseline: (ghm, gcm, lat, lon); weights: (lat, 1) cell-area weights.
    Cells where a member has no data are left out for that member.
    """
    both = np.isfinite(future) & np.isfinite(baseline)
    w = np.where(both, weights, 0.0)
    w_sum = w.sum(axis=(2, 3))
    base_total = (np.where(both, baseline, 0.0) * w).sum(axis=(2, 3))
    future_total = (np.where(both, future, 0.0) * w).sum(axis=(2, 3))
    with np.errstate(invalid="ignore", divide="ignore"):
        change = np.where(w_sum > 0, future_total / base_total - 1, np.nan)
        base_mean = np.where(w_sum > 0, base_total / w_sum, np.nan)
    return change, base_mean


def summarise_region(
    future: xr.DataArray, baseline: xr.DataArray, variable: str, season: str,
    threshold_percent: float | None, query: dict, combos: list[tuple[str, int]] | None = None,
    subset: ds.MemberSubset | None = None,
) -> tuple[dict, dict]:
    """The arrays hold the members of subset (default: the full ensemble)."""
    subset = subset or ds.member_subset(variable)
    ghms = [str(g) for g in future["ghm"].values]
    gcms = [str(g) for g in future["gcm"].values]
    lat, lon = future["lat"].values, future["lon"].values
    if lat.size == 0 or lon.size == 0:
        raise QueryError("The box contains no 0.5° grid-cell centre: widen it, or use point_projection.")

    base = baseline.transpose("ghm", "gcm", "lat", "lon").values
    land = (np.isfinite(base) & _provides_any(ghms, variable)).any(axis=(0, 1))
    if not land.any():
        raise QueryError("No land data in this box. It may be over the ocean.")
    weights = np.cos(np.deg2rad(lat))[:, None]  # cell area is proportional to cos(latitude)
    land_area = np.where(land, weights, 0.0)

    def area_share(mask: np.ndarray) -> float:
        # 3 decimals: shown as whole percents, rounding once more stays within 0.1 point
        return round(float((land_area * mask).sum() / land_area.sum()), 3)

    # Regional baseline per member (mean mm over the box), independent of scenario
    with np.errstate(invalid="ignore", divide="ignore"):
        finite = np.isfinite(base)
        w = np.where(finite, weights, 0.0)
        base_mean = (np.where(finite, base, 0.0) * w).sum(axis=(2, 3)) / w.sum(axis=(2, 3))

    results, maps = [], {}
    for ssp, horizon in combos or [(s, h) for s in ds.SSPS for h in ds.HORIZONS]:
        fut = future.sel(ssp=ssp, horizon=horizon).transpose("ghm", "gcm", "lat", "lon").values
        with np.errstate(invalid="ignore", divide="ignore"):
            cell_change = fut / base - 1  # identical to the stored RC
        cells = cell_statistics(cell_change, base, ghms, variable, season, threshold_percent, subset.min_ghms)
        maps[(ssp, horizon)] = cells

        reg_change, reg_base = regional_members(fut, base, weights)
        regional = summarise_members(reg_change, reg_base, ghms, gcms, variable, season, subset.min_ghms)

        robust_dec = np.nan_to_num(cells["share_decrease"]) >= ds.ROBUST_AGREEMENT
        robust_inc = np.nan_to_num(cells["share_increase"]) >= ds.ROBUST_AGREEMENT
        row = {
            "ssp": ssp,
            "scenario_label": ds.SSP_LABELS[ssp],
            "horizon": horizon,
            "period": ds.HORIZON_PERIODS[horizon],
            "regional": regional,
            "area_share": {
                "robust_decrease": area_share(robust_dec),
                "robust_increase": area_share(robust_inc),
                "no_robust_direction": area_share(cells["sufficient"] & ~robust_dec & ~robust_inc),
                "insufficient_members": area_share(land & ~cells["sufficient"]),
            },
        }
        if threshold_percent is not None:
            share = np.nan_to_num(cells["share_beyond"])
            row["threshold"] = {
                "area_share_robust": area_share(share >= ds.ROBUST_AGREEMENT),
                "area_share_majority": area_share(share >= 0.5),
            }
            if not regional["insufficient_members"]:
                valid = valid_member_mask(reg_change, reg_base, ghms, variable, season)
                row["threshold"]["members_share_regional"] = round(
                    float(beyond_threshold(reg_change[valid] * 100, threshold_percent).mean()), 2
                )
        results.append(row)

    rule = None
    if threshold_percent is not None:
        sign = "<=" if threshold_percent < 0 else ">="
        rule = f"change {sign} {threshold_percent:+g}%"

    result = {
        "query": query,
        "region": {
            "cell_centres": {
                "lat": [float(lat.min()), float(lat.max())],
                "lon": [float(lon.min()), float(lon.max())],
            },
            "n_land_cells": int(land.sum()),
        },
        "variable": {"name": variable, "description": ds.VARIABLES[variable]},
        "season_description": ds.season_description(season, float(lat.min()), float(lat.max())),
        "baseline": {
            "period": ds.BASELINE_PERIOD,
            "units": ds.baseline_units(season),
            "description": "regional mean per member",
            **summarise_baseline(base_mean, ghms, variable, season),
        },
        "change_units": "% relative to the 1985-2014 baseline",
        "threshold_rule": rule,
        "results": results,
        "method": {
            "regional_change": ds.REGION_CAVEATS[0],
            "masking": (
                f"Cells: members with a baseline below {ds.min_baseline_mm(season)} "
                f"{ds.baseline_units(season)} are excluded. Region: the same rule applied "
                "to each member's regional mean baseline."
            ),
            "minimum_ensemble": (
                f"At least half of the possible members and at least {ds.MIN_GHMS} "
                "hydrological models, for each cell and for the region."
            ),
            "area_share": (
                f"Share of land area where at least {ds.ROBUST_AGREEMENT:.0%} of a cell's "
                "valid members agree on the direction (or, for the threshold, go beyond it); "
                "'insufficient_members' is land where the cell has too few members."
            ),
        },
        "caveats": [*ds.REGION_CAVEATS[1:], *ds.VARIABLE_CAVEATS[variable], *ds.GENERAL_CAVEATS],
        "citation": ds.CITATION,
    }
    maps["grid"] = {"lat": lat, "lon": lon, "land": land}
    return with_members_filter(result, subset), maps


def _provides_any(ghms: list[str], variable: str) -> np.ndarray:
    return np.array([g in ds.possible_ghms(variable) for g in ghms]).reshape(-1, 1, 1, 1)


def _deg(value: float, pos: str, neg: str) -> str:
    return f"{abs(value):g}°{pos if value >= 0 else neg}"


def box_label(q: dict) -> str:
    return (
        f"{_deg(q['south'], 'N', 'S')} to {_deg(q['north'], 'N', 'S')}, "
        f"{_deg(q['west'], 'E', 'W')} to {_deg(q['east'], 'E', 'W')}"
    )


def to_markdown(result: dict) -> str:
    q, base, rule = result["query"], result["baseline"], result["threshold_rule"]
    lines = [
        f"### {result['variable']['description']} ({q['variable']}, {q['season']}), region {box_label(q)}",
        *members_filter_line(result),
        f"{result['region']['n_land_cells']} land cells of 0.5°.",
    ]
    if q["season"] != "yearly":
        lines.append(f"Season {q['season']}: {result['season_description']}.")
    if base["n_members"]:
        lines.append(
            f"Regional mean baseline {base['period']}: median {base['median']} {base['units']} "
            f"across members (range {base['min']} to {base['max']})."
        )
    header = (
        "| Scenario | Period | Regional change % median (P10 to P90) | Members | Agreement | "
        "Area: robust decrease | Area: robust increase | Area: no robust direction | Area: too few members |"
    )
    sep = "|---|---|---|---|---|---|---|---|---|"
    if rule:
        header += f" Area: >=80% of members {rule} | Members with regional {rule} |"
        sep += "---|---|"
    lines += ["", header, sep]

    for r in result["results"]:
        g, a = r["regional"], r["area_share"]
        members = f"{g['n_valid']}/{g['n_possible']}"
        if g["insufficient_members"]:
            change, agree = "insufficient members", "n/a"
        else:
            c, ag = g["change_percent"], g["agreement"]
            change = f"{c['p50']:+.1f} ({c['p10']:+.1f} to {c['p90']:+.1f})"
            agree = f"{ag['direction']} ({ag['share_decrease']:.0%} decrease, {ag['share_increase']:.0%} increase)"
        row = (
            f"| {r['scenario_label']} | {r['period']} | {change} | {members} | {agree} | "
            f"{a['robust_decrease']:.0%} | {a['robust_increase']:.0%} | {a['no_robust_direction']:.0%} | "
            f"{a['insufficient_members']:.0%} |"
        )
        if rule:
            t = r["threshold"]
            regional_share = f"{t['members_share_regional']:.0%}" if "members_share_regional" in t else "n/a"
            row += f" {t['area_share_robust']:.0%} | {regional_share} |"
        lines.append(row)

    by_reason: dict[str, list[str]] = {}
    for r in result["results"]:
        if r["regional"]["insufficient_members"]:
            by_reason.setdefault(r["regional"]["reason"], []).append(f"{r['ssp']} {r['period']}")
    if by_reason:
        lines += ["", "Regional figure not computed:"]
        for reason, labels in by_reason.items():
            which = "all scenarios and periods" if len(labels) == len(result["results"]) else ", ".join(labels)
            lines.append(f"- {which}: {reason}.")
    lines += [
        "",
        "Method: " + result["method"]["regional_change"],
        "",
        "Caveats:",
        *[f"- {c}" for c in result["caveats"]],
        "",
        f"Source: {result['citation']}",
    ]
    return "\n".join(lines)
