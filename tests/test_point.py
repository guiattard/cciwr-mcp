import numpy as np
import pytest
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp.point import QueryError, point_projection, summarise_point, to_markdown, validate


def synthetic_cell(change=-0.2, baseline=100.0, lat=45.75):
    coords = dict(ghm=list(ds.GHMS), gcm=list(ds.GCMS), lat=lat, lon=4.75)
    change = xr.DataArray(
        np.full((4, 5, 3, 3), change),
        dims=("ghm", "gcm", "ssp", "horizon"),
        coords={**coords, "ssp": list(ds.SSPS), "horizon": list(ds.HORIZONS)},
    )
    baseline = xr.DataArray(np.full((4, 5), baseline), dims=("ghm", "gcm"), coords=coords)
    return change, baseline


def test_result_shape_and_units():
    change, base = synthetic_cell()
    r = summarise_point(change, base, "qtot", "yearly", query=(45.76, 4.84))
    assert len(r["results"]) == 9  # 3 ssp x 3 horizons
    assert r["cell"] == {"lat": 45.75, "lon": 4.75, "resolution_deg": 0.5}
    assert r["baseline"]["units"] == "mm/yr"
    assert r["results"][0]["change_percent"]["p50"] == pytest.approx(-20.0)
    assert r["citation"] == ds.CITATION
    assert r["results"][-1]["scenario_label"] == "SSP5-8.5 (very high emissions)"
    md = to_markdown(r)
    assert "| SSP5-8.5 (very high emissions) | 2071-2100 | -20.0 |" in md
    assert "robust decrease (100% decrease, 0% increase)" in md


def test_seasonal_units():
    change, base = synthetic_cell()
    r = summarise_point(change, base, "qtot", "JJA", query=(45.75, 4.75))
    assert r["baseline"]["units"] == "mm per season"


def test_southern_hemisphere_season_named_for_the_cell():
    change, base = synthetic_cell(lat=-33.25)
    r = summarise_point(change, base, "qtot", "JJA", query=(-33.45, -70.66))
    assert r["season_description"] == "June-August (winter here)"
    assert "Season JJA: June-August (winter here)." in to_markdown(r)


def test_yearly_has_no_season_line():
    change, base = synthetic_cell()
    assert "Season" not in to_markdown(summarise_point(change, base, "qtot", "yearly", query=(45.75, 4.75)))


def test_ocean_cell_raises():
    change, base = synthetic_cell(change=np.nan, baseline=np.nan)
    with pytest.raises(QueryError, match="No land data"):
        summarise_point(change, base, "qtot", "yearly", query=(0.0, -150.0))


def test_insufficient_in_markdown():
    change, base = synthetic_cell(baseline=2.0)  # all masked
    r = summarise_point(change, base, "qtot", "yearly", query=(23.0, 10.0))
    # The absolute baseline is still reported, to explain the exclusion.
    assert r["baseline"]["median"] == 2.0
    assert r["baseline"]["n_below_threshold"] == 15  # CWatM does not count for runoff
    md = to_markdown(r)
    assert "15 below 5.0 mm/yr, excluded from relative changes" in md
    assert "| n/a |" in md
    assert md.count("No valid members") == 1  # grouped, not repeated 9 times


@pytest.mark.parametrize(
    "args", [(45, 4, "runoff", "yearly"), (45, 4, "qr", "summer"), (95, 4, "qr", "yearly"), (45, 200, "qr", "yearly")]
)
def test_validation(args):
    with pytest.raises(QueryError):
        validate(*args)


def ssp585_2085(result: dict) -> dict:
    return next(x for x in result["results"] if x["ssp"] == "ssp585" and x["horizon"] == 2085)


@pytest.mark.network
def test_lyon_recharge_real_data():
    row = ssp585_2085(point_projection(45.75, 4.75, "qr"))
    assert (row["n_valid"], row["n_possible"]) == (15, 15)
    assert row["change_percent"]["p50"] == pytest.approx(-29.8, abs=0.1)
    assert row["agreement"]["direction"] == "robust decrease"
    assert "jules-es-vn6p3" not in row["members_per_ghm"]


@pytest.mark.network
@pytest.mark.parametrize(
    "variable, season, p50",
    [("qtot", "yearly", -28.7), ("qtot", "JJA", -45.9), ("evap_total", "yearly", -4.8)],
)
def test_lyon_runoff_and_evapotranspiration_real_data(variable, season, p50):
    row = ssp585_2085(point_projection(45.75, 4.75, variable, season))
    assert (row["n_valid"], row["n_possible"]) == (15, 15)
    assert "cwatm" not in row["members_per_ghm"]
    assert row["change_percent"]["p50"] == pytest.approx(p50, abs=0.1)
    if (variable, season) == ("qtot", "yearly"):
        assert row["change_percent"]["p10"] == pytest.approx(-52.0, abs=0.1)
        assert row["change_percent"]["p90"] == pytest.approx(-2.7, abs=0.1)
