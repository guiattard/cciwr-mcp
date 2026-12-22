"""Reference outputs for the full ensemble, on varied synthetic data.

tests/golden/v0.1.3.json was written by this module with the code of tag v0.1.3
(`uv run python tests/golden_cases.py`). test_golden.py checks that later versions,
called without a member filter, still produce exactly the same results and
markdown. Do not regenerate the file to make that test pass: a difference means
the default results changed.
"""

import json
from pathlib import Path

import numpy as np
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp.point import summarise_point, to_markdown
from cciwr_mcp.region import summarise_region, to_markdown as region_markdown

GOLDEN = Path(__file__).parent / "golden" / "v0.1.3.json"
GHMS, GCMS, SSPS, HORIZONS = list(ds.GHMS), list(ds.GCMS), list(ds.SSPS), list(ds.HORIZONS)


def point_inputs(seed: int, lat: float, dry: bool = False):
    rng = np.random.default_rng(seed)
    change = rng.normal(-0.1, 0.25, (4, 5, 3, 3))
    baseline = rng.uniform(0.0, 9.0, (4, 5)) if dry else rng.uniform(20.0, 400.0, (4, 5))
    baseline[2, 1] = np.nan  # one member without data
    change[3, 4, 2, 2] = np.nan  # one member missing for one scenario and period
    coords = dict(ghm=GHMS, gcm=GCMS, lat=lat, lon=4.75)
    return (
        xr.DataArray(change, dims=("ghm", "gcm", "ssp", "horizon"), coords={**coords, "ssp": SSPS, "horizon": HORIZONS}),
        xr.DataArray(baseline, dims=("ghm", "gcm"), coords=coords),
    )


def region_inputs(seed: int, desert: bool = False):
    rng = np.random.default_rng(seed)
    lat, lon = [41.75, 41.25, 40.75, 40.25, 39.75], [0.25, 0.75, 1.25, 1.75, 2.25, 2.75]
    baseline = rng.uniform(20.0, 400.0, (4, 5, 5, 6))
    baseline[..., 0] = np.nan  # ocean column
    baseline[..., 1] = rng.uniform(0.0, 8.0, (4, 5, 5))  # dry column, partly below 5 mm/yr
    if desert:
        baseline *= rng.uniform(0.0, 0.03, (4, 5, 1, 1))  # most members below 5 mm/yr everywhere
    factor = rng.normal(0.85, 0.3, (4, 5, 3, 3, 5, 6)).clip(0.05)
    factor[..., 3:] += 0.4  # the east gets wetter
    future = baseline[:, :, None, None] * factor
    coords = dict(ghm=GHMS, gcm=GCMS, lat=lat, lon=lon)
    return (
        xr.DataArray(future, dims=("ghm", "gcm", "ssp", "horizon", "lat", "lon"),
                     coords={**coords, "ssp": SSPS, "horizon": HORIZONS}),
        xr.DataArray(baseline, dims=("ghm", "gcm", "lat", "lon"), coords=coords),
    )


def _json(value):
    """Plain JSON: numpy arrays as lists, NaN as None."""
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, np.ndarray):
        return _json(value.tolist())
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    if isinstance(value, float) and np.isnan(value):
        return None
    if isinstance(value, np.generic):
        return _json(value.item())
    return value


def outputs() -> dict:
    cases = {}
    for name, (seed, lat, dry, variable, season) in {
        "point_qr_yearly": (1, 45.75, False, "qr", "yearly"),
        "point_qtot_yearly": (2, 45.75, False, "qtot", "yearly"),
        "point_qtot_JJA_south": (3, -33.25, False, "qtot", "JJA"),
        "point_evap_total_dry": (4, 23.25, True, "evap_total", "yearly"),
        "point_qtot_dry": (5, 23.25, True, "qtot", "yearly"),
    }.items():
        result = summarise_point(*point_inputs(seed, lat, dry), variable, season, query=(lat + 0.1, 4.8))
        cases[name] = {"result": result, "markdown": to_markdown(result)}

    for name, (seed, variable, threshold, combos, desert) in {
        "region_qtot_all": (10, "qtot", None, None, False),
        "region_qr_threshold": (11, "qr", -20.0, None, False),
        "region_evap_total_map": (12, "evap_total", 15.0, [("ssp370", 2055)], False),
        "region_qtot_desert": (13, "qtot", -20.0, None, True),
    }.items():
        query = dict(south=39.5, north=42.0, west=0.0, east=3.0, variable=variable, season="yearly",
                     threshold_percent=threshold)
        result, maps = summarise_region(*region_inputs(seed, desert), variable, "yearly", threshold, query, combos)
        cases[name] = {
            "result": result,
            "markdown": region_markdown(result),
            "maps": {f"{k[0]}_{k[1]}" if isinstance(k, tuple) else k: v for k, v in maps.items()},
        }
    return _json(cases)


if __name__ == "__main__":
    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(json.dumps(outputs(), indent=1, ensure_ascii=False, allow_nan=False) + "\n")
    print(f"wrote {GOLDEN}")
