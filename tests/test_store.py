"""store.py against a fake store with the real layout and the real quirk:
ocean cells are NaN for 'yearly' but 0.0 for the four seasons."""

import numpy as np
import pytest
import xarray as xr

from cciwr_mcp import dataset as ds
from cciwr_mcp import store
from cciwr_mcp.point import QueryError, point_projection
from cciwr_mcp.region import region_projection

LAT = [41.75, 41.25, 40.75, 40.25]  # descending, as in the store
LON = [0.25, 0.75, 1.25, 1.75]
LAND = np.array([[True, True, False, False]] * 4)  # the two eastern columns are sea


def fake_groups() -> dict[str, xr.Dataset]:
    def field(value, extra_dims: dict) -> xr.DataArray:
        dims = ("ghm", "gcm", *extra_dims, "season", "lat", "lon")
        coords = dict(ghm=list(ds.GHMS), gcm=list(ds.GCMS), **extra_dims, season=list(ds.SEASONS), lat=LAT, lon=LON)
        shape = [len(c) for c in coords.values()]
        data = np.full(shape, value, dtype="float32")
        yearly = list(ds.SEASONS).index("yearly")
        sea = np.broadcast_to(~LAND, data.shape)
        data[sea] = 0.0  # seasons: the sea is 0
        data[..., yearly, :, :][np.broadcast_to(~LAND, data[..., yearly, :, :].shape)] = np.nan  # yearly: NaN
        return xr.DataArray(data, dims=dims, coords=coords)

    scen = dict(ssp=list(ds.SSPS), horizon=list(ds.HORIZONS))
    return {
        "HISTO": xr.Dataset({"qtot": field(100.0, {})}),
        "FUTUR": xr.Dataset({"qtot": field(80.0, scen)}),
        "RC": xr.Dataset({"qtot": field(-0.2, scen)}),
    }


@pytest.fixture
def fake_zarr(monkeypatch):
    groups = fake_groups()
    monkeypatch.setattr(store, "open_group", lambda group: groups[group])


@pytest.mark.parametrize("season", ["yearly", "JJA"])
def test_sea_is_not_land_in_any_season(fake_zarr, season):
    with pytest.raises(QueryError, match="No land data"):
        point_projection(41.0, 1.6, "qtot", season)  # a sea cell
    result = point_projection(41.0, 0.6, "qtot", season)  # a land cell
    assert result["results"][0]["n_valid"] == 15


def test_seasonal_region_counts_the_same_land_as_yearly(fake_zarr):
    yearly, _ = region_projection(40, 42, 0, 2, "qtot", "yearly")
    jja, maps = region_projection(40, 42, 0, 2, "qtot", "JJA")
    assert yearly["region"]["n_land_cells"] == jja["region"]["n_land_cells"] == LAND.sum()
    shares = jja["results"][0]["area_share"]
    assert shares["insufficient_members"] == 0  # sea cells are not "land with a near-zero baseline"
    assert shares["robust_decrease"] == 1.0
    assert jja["baseline"]["median"] == 100.0  # the regional baseline is not diluted by zeros at sea
    assert maps["grid"]["land"].sum() == LAND.sum()


def test_one_combo_reads_one_scenario_and_period(fake_zarr):
    future, _ = store.read_region("qtot", "yearly", 40, 42, 0, 2, combos=[("ssp585", 2085)])
    assert (future.sizes["ssp"], future.sizes["horizon"]) == (1, 1)
    future, _ = store.read_region("qtot", "yearly", 40, 42, 0, 2)
    assert (future.sizes["ssp"], future.sizes["horizon"]) == (3, 3)


def test_io_errors_become_a_message_for_the_user(monkeypatch):
    def timeout(group):
        raise TimeoutError("Read timeout on endpoint URL")

    monkeypatch.setattr(store, "open_group", timeout)
    with pytest.raises(store.DataAccessError, match="Could not read the CCIWR data store"):
        store.read_point("qtot", "yearly", 45.0, 4.0)


def test_programming_errors_are_not_reported_as_store_failures(monkeypatch):
    def bug(group):
        raise TypeError("unexpected keyword argument")

    monkeypatch.setattr(store, "open_group", bug)
    with pytest.raises(TypeError):
        store.read_point("qtot", "yearly", 45.0, 4.0)
    with pytest.raises(TypeError):
        store.read_region("qtot", "yearly", 40, 42, 0, 2)


@pytest.mark.network
@pytest.mark.parametrize("variable", list(ds.VARIABLES))
def test_store_exclusions_match_ghms_without_variable(variable):
    """The store lists the members it excludes (v1.1). If they change, for example
    because ISIMIP fixes CWatM and the store restores it, GHMS_WITHOUT_VARIABLE
    must change too: this test flags the drift."""
    attrs = store.open_group("RC")[variable].attrs
    excluded = [member.split("/") for member in attrs["excluded_members"]]
    expected = ds.GHMS_WITHOUT_VARIABLE.get(variable, set())
    assert {ghm for ghm, _ in excluded} == expected
    # whole models are excluded, never single members
    assert sorted(excluded) == sorted([ghm, gcm] for ghm in expected for gcm in ds.GCMS)
    assert attrs["n_members"] == ds.n_possible(variable)


def test_storage_options_build_a_client():
    """Creating the S3 client does no network I/O but checks every option: a wrong
    keyword (as 'retries' once was) would otherwise only fail on the first real read."""
    import asyncio

    from zarr.storage import FsspecStore

    zarr_store = FsspecStore.from_url(ds.ZARR_PATH, storage_options=ds.STORAGE_OPTIONS, read_only=True)
    client = asyncio.run(zarr_store.fs.set_session())
    assert client.meta.config.read_timeout == 15
    assert client.meta.config.retries["total_max_attempts"] == 2  # first try included
