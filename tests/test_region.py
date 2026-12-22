"""Offline tests of the region rules on synthetic boxes with known answers."""

import numpy as np
import pytest
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp.maps import consensus_map_png
from cciwr_mcp.point import QueryError
from cciwr_mcp.region import regional_members, summarise_region, to_markdown, validate

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
QUERY = dict(south=40, north=42, west=0, east=3, variable="qtot", season="yearly", threshold_percent=None)


def synthetic_region(future_mm, baseline_mm, lat=(41.75, 41.25, 40.75, 40.25), lon=(0.25, 0.75, 1.25, 1.75, 2.25, 2.75)):
    """future_mm, baseline_mm: (lat, lon) maps, same for every member and scenario.
    Latitude descending, as in the store."""
    future_mm, baseline_mm = np.asarray(future_mm, float), np.asarray(baseline_mm, float)
    coords = dict(ghm=list(ds.GHMS), gcm=list(ds.GCMS), lat=list(lat), lon=list(lon))
    future = xr.DataArray(
        np.broadcast_to(future_mm, (4, 5, 3, 3, *future_mm.shape)).copy(),
        dims=("ghm", "gcm", "ssp", "horizon", "lat", "lon"),
        coords={**coords, "ssp": list(ds.SSPS), "horizon": list(ds.HORIZONS)},
    )
    baseline = xr.DataArray(
        np.broadcast_to(baseline_mm, (4, 5, *baseline_mm.shape)).copy(), dims=("ghm", "gcm", "lat", "lon"), coords=coords
    )
    return future, baseline


def summarise(future, baseline, threshold=None, variable="qtot", combos=None):
    q = {**QUERY, "threshold_percent": threshold, "variable": variable}
    return summarise_region(future, baseline, variable, "yearly", threshold, q, combos)


def test_regional_change_uses_totals_not_cell_percentages():
    future = np.array([[[[50.0, 20.0]]]])  # (ghm, gcm, lat, lon) with one member
    baseline = np.array([[[[100.0, 10.0]]]])
    change, base_mean = regional_members(future, baseline, weights=np.ones((1, 1)))
    assert change[0, 0] == pytest.approx(70 / 110 - 1)  # not mean(-50 %, +100 %)
    assert base_mean[0, 0] == pytest.approx(55.0)


def test_area_weights_follow_latitude():
    # Two rows of cells, at the equator and at 60°: the 60° row counts half as much
    future = np.array([[[[200.0], [0.0]]]])
    baseline = np.array([[[[100.0], [100.0]]]])
    weights = np.cos(np.deg2rad([0.0, 60.0]))[:, None]
    change, _ = regional_members(future, baseline, weights)
    assert change[0, 0] == pytest.approx((200 * 1 + 0 * 0.5) / (100 * 1.5) - 1)


def test_area_shares_opposite_changes():
    baseline = np.full((4, 6), 100.0)
    future = np.where(np.arange(6) < 3, 50.0, 150.0) * np.ones((4, 1))  # west dries, east wets
    result, _ = summarise(*synthetic_region(future, baseline))
    row = result["results"][0]
    assert row["area_share"] == {
        "robust_decrease": 0.5, "robust_increase": 0.5, "no_robust_direction": 0.0, "insufficient_members": 0.0,
    }
    assert row["regional"]["change_percent"]["p50"] == pytest.approx(0.0)
    assert len(result["results"]) == 9


def test_ocean_excluded_and_low_baseline_insufficient():
    baseline = np.full((4, 6), 100.0)
    baseline[:, 0] = np.nan  # ocean column
    baseline[:, 1] = 2.0  # desert column: below 5 mm/yr
    future = baseline * 0.8
    result, maps = summarise(*synthetic_region(future, baseline))
    assert result["region"]["n_land_cells"] == 20
    share = result["results"][0]["area_share"]
    assert share["insufficient_members"] == pytest.approx(4 / 20, abs=0.01)  # the desert column
    assert share["robust_decrease"] == pytest.approx(16 / 20, abs=0.01)
    assert not maps["grid"]["land"][:, 0].any()


def test_threshold_shares():
    baseline = np.full((4, 6), 100.0)
    future = np.where(np.arange(6) < 3, 70.0, 90.0) * np.ones((4, 1))  # -30 % west, -10 % east
    result, _ = summarise(*synthetic_region(future, baseline), threshold=-20)
    t = result["results"][0]["threshold"]
    assert t["area_share_robust"] == pytest.approx(0.5, abs=0.01)
    # The regional total falls by exactly 20 % (-19.999999999999996 in floating point):
    # "at or below -20 %" counts it, for every member
    assert t["members_share_regional"] == 1.0
    assert result["threshold_rule"] == "change <= -20%"
    assert "Area: >=80% of members change <= -20%" in to_markdown(result)


def test_regional_insufficient_in_desert():
    baseline = np.full((4, 6), 1.0)  # regional mean below 5 mm/yr
    result, _ = summarise(*synthetic_region(baseline * 2, baseline))
    row = result["results"][0]
    assert row["regional"]["insufficient_members"] is True
    assert row["area_share"]["insufficient_members"] == 1.0
    assert "Regional figure not computed" in to_markdown(result)


def test_empty_box_and_ocean_box():
    with pytest.raises(QueryError, match="no 0.5° grid-cell centre"):
        summarise(*synthetic_region(np.empty((0, 0)), np.empty((0, 0)), lat=(), lon=()))
    with pytest.raises(QueryError, match="No land data"):
        summarise(*synthetic_region(np.full((4, 6), np.nan), np.full((4, 6), np.nan)))


@pytest.mark.parametrize(
    "box, threshold, message",
    [
        ((40, 30, 0, 10), None, "south < north"),
        ((30, 40, 10, 0), None, "west < east"),
        ((0, 60, 0, 10), None, "too large"),
        ((30, 40, 0, 100), None, "too large"),
        ((30, 40, 0, 10), 0, "threshold_percent"),
        ((30, 40, 0, 10), -100, "threshold_percent"),
        ((30, 40, 0, 10), float("nan"), "threshold_percent"),
        ((30, 40, 0, 10), float("inf"), "threshold_percent"),
        ((-90, -39.8, 0, 10), None, "too large"),
    ],
)
def test_validation(box, threshold, message):
    with pytest.raises(QueryError, match=message):
        validate(*box, "qtot", "yearly", threshold)


@pytest.mark.parametrize("box", [(-89.9, -39.9, 0, 10), (0, 10, -10.3, 69.7), (-0.1, 49.9, -70.1, 9.9)])
def test_maximum_box_with_decimal_edges_accepted(box):
    # -39.9 - (-89.9) is 50.000000000000004 in binary floating point
    validate(*box, "qtot", "yearly", None)


@pytest.mark.parametrize("threshold", [None, -20, 30])
@pytest.mark.parametrize(
    "lat, lon",
    [
        ((41.75, 41.25, 40.75, 40.25), (0.25, 0.75, 1.25, 1.75, 2.25, 2.75)),  # wide
        (tuple(np.arange(49.75, 30, -0.5)), (0.25, 0.75, 1.25)),  # tall and narrow
    ],
)
def test_map_renders(threshold, lat, lon):
    rng = np.random.default_rng(0)
    baseline = np.full((len(lat), len(lon)), 100.0)
    future = baseline * rng.uniform(0.5, 1.5, baseline.shape)
    result, maps = summarise(*synthetic_region(future, baseline, lat=lat, lon=lon), threshold=threshold,
                             combos=[("ssp585", 2085)])
    assert consensus_map_png(result, maps).startswith(PNG_MAGIC)


MOROCCO = (27.5, 36.0, -13.5, -1.0)
IBERIA = (36.0, 44.0, -10.0, 4.0)


@pytest.mark.network
def test_morocco_runoff_real_data():
    from cciwr_mcp.region import region_projection

    result, _ = region_projection(*MOROCCO, "qtot", combos=[("ssp585", 2085)])
    row = result["results"][0]
    regional = row["regional"]
    assert (regional["n_valid"], regional["n_possible"]) == (15, 15)
    assert "cwatm" not in regional["members_per_ghm"]
    assert regional["change_percent"]["p50"] == pytest.approx(-45.9, abs=0.1)
    assert regional["agreement"]["direction"] == "robust decrease"
    assert row["area_share"]["insufficient_members"] == pytest.approx(0.104, abs=0.001)


@pytest.mark.network
@pytest.mark.parametrize(
    "box, variable, season, p50, insufficient",
    [(MOROCCO, "evap_total", "yearly", -24.7, 0.018), (IBERIA, "qtot", "JJA", -29.2, 0.123)],
)
def test_region_real_data(box, variable, season, p50, insufficient):
    from cciwr_mcp.region import region_projection

    result, _ = region_projection(*box, variable, season, combos=[("ssp585", 2085)])
    row = result["results"][0]
    regional = row["regional"]
    assert (regional["n_valid"], regional["n_possible"]) == (15, 15)
    assert "cwatm" not in regional["members_per_ghm"]
    assert regional["change_percent"]["p50"] == pytest.approx(p50, abs=0.1)
    assert row["area_share"]["insufficient_members"] == pytest.approx(insufficient, abs=0.001)
