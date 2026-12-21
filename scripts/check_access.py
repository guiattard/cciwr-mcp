"""Verify anonymous access to the CCIWR Zarr store and check how RC is stored.

Run with:  uv run python scripts/check_access.py

Checks, at Lyon (qr, ssp585, horizon 2085, yearly):
  1. the three groups open lazily from the public bucket,
  2. whether RC is stored as a fraction or as a percentage,
     by comparing it with FUTUR / HISTO - 1,
  3. what the paper's low-baseline mask (< 5 mm/yr) leaves in the ensemble,
  4. how long a single-point read takes.
"""

import time

import numpy as np
import xarray as xr

ZARR_PATH = "s3://us-west-2.opendata.source.coop/earthblox/cciwr/data/cciwr.zarr"
STORAGE_OPTIONS = {"anon": True}

LAT, LON = 45.75, 4.75  # Lyon
VARIABLE, SSP, HORIZON, SEASON = "qr", "ssp585", 2085, "yearly"
MIN_BASELINE_MM_YEARLY = 5.0


def open_group(group: str) -> xr.Dataset:
    return xr.open_zarr(
        ZARR_PATH, group=group, consolidated=True, storage_options=STORAGE_OPTIONS
    )


def main() -> None:
    # 1. Open the three groups (metadata only, no data loaded yet)
    t0 = time.perf_counter()
    rc, futur, histo = open_group("RC"), open_group("FUTUR"), open_group("HISTO")
    print(f"Opened RC, FUTUR, HISTO in {time.perf_counter() - t0:.1f} s")
    for name in ("ghm", "gcm", "ssp", "horizon", "season"):
        print(f"  {name:8s}: {rc[name].values.tolist()}")
    print(f"  variables: {list(rc.data_vars)}")
    print(f"  RC group description: {rc.attrs.get('description')!r}")
    print(f"  {VARIABLE} attributes: {rc[VARIABLE].attrs}")

    # 2. Read one cell: all members for one ssp/horizon/season
    t0 = time.perf_counter()
    point = dict(lat=LAT, lon=LON)
    rc_pt = (
        rc[VARIABLE].sel(ssp=SSP, horizon=HORIZON, season=SEASON)
        .sel(point, method="nearest").load()
    )
    fu_pt = (
        futur[VARIABLE].sel(ssp=SSP, horizon=HORIZON, season=SEASON)
        .sel(point, method="nearest").load()
    )
    hi_pt = histo[VARIABLE].sel(season=SEASON).sel(point, method="nearest").load()
    print(f"\nRead one cell from 3 groups in {time.perf_counter() - t0:.1f} s")
    print(f"Snapped cell centre: lat={float(rc_pt.lat)}, lon={float(rc_pt.lon)}")

    print("\nRC as stored (raw values):")
    print(rc_pt.to_pandas().round(3).to_string())
    print("\nHISTO baseline (mm/yr):")
    print(hi_pt.to_pandas().round(1).to_string())

    # Fraction or percentage?  Compare RC with FUTUR/HISTO - 1.
    ratio = fu_pt / hi_pt - 1
    diff_fraction = float(np.nanmax(np.abs(rc_pt - ratio)))
    diff_percent = float(np.nanmax(np.abs(rc_pt - 100 * ratio)))
    print(f"\nmax |RC - (FUTUR/HISTO - 1)|       = {diff_fraction:.2e}")
    print(f"max |RC - 100*(FUTUR/HISTO - 1)|   = {diff_percent:.2e}")
    if diff_fraction < 1e-4 < diff_percent:
        print("=> RC is stored as a FRACTION (-0.15 means -15 %).")
    elif diff_percent < 1e-2 < diff_fraction:
        print("=> RC is stored as a PERCENTAGE (-15 means -15 %).")
    else:
        print("=> Inconclusive: inspect the values above.")

    # 3. Apply the paper's low-baseline mask and count what is left
    valid = hi_pt.notnull() & (hi_pt >= MIN_BASELINE_MM_YEARLY) & rc_pt.notnull()
    n_valid = int(valid.sum())
    n_possible = rc_pt.size
    per_ghm = valid.sum("gcm").to_pandas()
    print(f"\nValid members after mask: {n_valid} / {n_possible} (grid size)")
    print("Valid members per GHM:")
    print(per_ghm.to_string())

    # 4. Ensemble statistics on the masked members (fractions shown as %)
    members = rc_pt.where(valid).stack(member=("ghm", "gcm")).dropna("member")
    q = members.quantile([0.10, 0.25, 0.50, 0.75, 0.90]).values * 100
    agree_decrease = float((members < 0).mean())
    print(
        "\nRelative change (%): "
        f"P10 {q[0]:+.1f} | P25 {q[1]:+.1f} | P50 {q[2]:+.1f} | "
        f"P75 {q[3]:+.1f} | P90 {q[4]:+.1f}"
    )
    print(f"Share of members projecting a decrease: {agree_decrease:.0%}")


if __name__ == "__main__":
    main()
