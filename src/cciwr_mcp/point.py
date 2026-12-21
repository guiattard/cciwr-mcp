"""point_projection: ensemble summary at one location, as a dict and as markdown."""

import numpy as np
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp import store
from cciwr_mcp.ensemble import summarise_baseline, summarise_members


class QueryError(ValueError):
    """Invalid input or no data at the location; the message is meant for the user."""


def validate(lat: float, lon: float, variable: str, season: str) -> None:
    if variable not in ds.VARIABLES:
        raise QueryError(f"Unknown variable {variable!r}. Choose one of: {', '.join(ds.VARIABLES)}.")
    if season not in ds.SEASONS:
        raise QueryError(f"Unknown season {season!r}. Choose one of: {', '.join(ds.SEASONS)}.")
    if not -90 <= lat <= 90:
        raise QueryError(f"Latitude {lat} is outside [-90, 90].")
    if not -180 <= lon <= 180:
        raise QueryError(f"Longitude {lon} is outside [-180, 180].")


def point_projection(lat: float, lon: float, variable: str, season: str = "yearly") -> dict:
    validate(lat, lon, variable, season)
    change, baseline = store.read_point(variable, season, lat, lon)
    return summarise_point(change, baseline, variable, season, query=(lat, lon))


def summarise_point(
    change: xr.DataArray, baseline: xr.DataArray, variable: str, season: str, query: tuple[float, float]
) -> dict:
    """Build the result from already-loaded arrays (kept separate for testing)."""
    ghms = [str(g) for g in change["ghm"].values]
    gcms = [str(g) for g in change["gcm"].values]
    cell = {"lat": float(change["lat"]), "lon": float(change["lon"]), "resolution_deg": ds.GRID_RESOLUTION_DEG}

    if not np.isfinite(baseline.values).any():
        raise QueryError(
            f"No land data at the grid cell centred on ({cell['lat']}, {cell['lon']}), "
            f"nearest to ({query[0]}, {query[1]}). The location may be over the ocean "
            "or outside the modelled land area."
        )

    base = baseline.transpose("ghm", "gcm").values

    results = []
    for ssp in ds.SSPS:
        for horizon in ds.HORIZONS:
            values = change.sel(ssp=ssp, horizon=horizon).transpose("ghm", "gcm").values
            summary = summarise_members(values, base, ghms, gcms, variable, season)
            results.append(
                {
                    "ssp": ssp,
                    "scenario_label": ds.SSP_LABELS[ssp],
                    "horizon": horizon,
                    "period": ds.HORIZON_PERIODS[horizon],
                    **summary,
                }
            )

    return {
        "query": {"lat": query[0], "lon": query[1], "variable": variable, "season": season},
        "cell": cell,
        "variable": {"name": variable, "description": ds.VARIABLES[variable]},
        "season_description": ds.season_description(season, cell["lat"], cell["lat"]),
        "baseline": {
            "period": ds.BASELINE_PERIOD,
            "units": ds.baseline_units(season),
            **summarise_baseline(base, ghms, variable, season),
        },
        "change_units": "% relative to the 1985-2014 baseline",
        "results": results,
        "method": {
            "masking": (
                f"Members with a baseline below {ds.min_baseline_mm(season)} "
                f"{ds.baseline_units(season)} are excluded."
            ),
            "minimum_ensemble": (
                f"Percentiles only with at least half of the possible members and at "
                f"least {ds.MIN_GHMS} hydrological models; otherwise individual members are listed."
            ),
            "percentiles": "Linear interpolation over valid GHM x GCM members, within one scenario.",
            "agreement": f"'robust' means at least {ds.ROBUST_AGREEMENT:.0%} of members agree on the direction.",
        },
        "caveats": [*ds.VARIABLE_CAVEATS[variable], *ds.GENERAL_CAVEATS],
        "citation": ds.CITATION,
    }


def to_markdown(result: dict) -> str:
    q, cell, base = result["query"], result["cell"], result["baseline"]
    lines = [
        f"### {result['variable']['description']} ({q['variable']}, {q['season']})",
        f"Grid cell centred on {cell['lat']}, {cell['lon']} ({cell['resolution_deg']}° cell, "
        f"nearest to {q['lat']}, {q['lon']}).",
    ]
    if q["season"] != "yearly":
        lines.append(f"Season {q['season']}: {result['season_description']}.")
    if base["n_members"]:
        below = (
            f"; {base['n_below_threshold']} below {base['threshold']} {base['units']}, "
            "excluded from relative changes"
            if base["n_below_threshold"]
            else ""
        )
        lines.append(
            f"Baseline {base['period']}: median {base['median']} {base['units']} "
            f"(range {base['min']} to {base['max']} across {base['n_members']} members{below})."
        )
    lines += [
        "",
        "Change vs 1985-2014 (%):",
        "",
        "| Scenario | Period | Median | P25 to P75 | P10 to P90 | Valid members | Agreement among members |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in result["results"]:
        members = f"{r['n_valid']}/{r['n_possible']}"
        if r["insufficient_members"]:
            lines.append(
                f"| {r['scenario_label']} | {r['period']} | n/a | n/a | n/a | {members} | insufficient members |"
            )
            continue
        c, a = r["change_percent"], r["agreement"]
        lines.append(
            f"| {r['scenario_label']} | {r['period']} | {c['p50']:+.1f} | {c['p25']:+.1f} to {c['p75']:+.1f} "
            f"| {c['p10']:+.1f} to {c['p90']:+.1f} | {members} | {a['direction']} "
            f"({a['share_decrease']:.0%} decrease, {a['share_increase']:.0%} increase) |"
        )

    insufficient = [r for r in result["results"] if r["insufficient_members"]]
    if insufficient:
        lines += ["", "Insufficient members (no percentiles; individual values in %):"]
        # Rows without any member share a message: group them by reason.
        empty: dict[str, list[str]] = {}
        for r in insufficient:
            label = f"{r['ssp']} {r['period']}"
            if r["member_values"]:
                values = ", ".join(f"{m['ghm']}/{m['gcm']} {m['change_percent']:+.1f}" for m in r["member_values"])
                lines.append(f"- {label}: {r['reason']}. Members: {values}")
            else:
                empty.setdefault(r["reason"], []).append(label)
        for reason, labels in empty.items():
            which = "all scenarios and periods" if len(labels) == len(result["results"]) else ", ".join(labels)
            lines.append(f"- {which}: {reason}. No valid members.")

    lines += ["", "Caveats:", *[f"- {c}" for c in result["caveats"]], "", f"Source: {result['citation']}"]
    return "\n".join(lines)
