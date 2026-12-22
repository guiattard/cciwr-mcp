"""Reading the CCIWR Zarr store. The only module that does I/O.

Any failure here (network down, timeout, store moved) is reported as a
DataAccessError with a message meant for the user, so the agent says the data
could not be read rather than improvising an answer.

Land mask: in the store, ocean cells are NaN for 'yearly' but 0.0 for the four
seasons. Seasonal reads are therefore masked with the member's yearly baseline
(finite = land), so the sea is never mistaken for land without water.

Member subsets (ghms, gcms) are selected after the read: every chunk holds all
20 members, so selecting earlier would not read less.
"""

import logging
from functools import cache

import xarray as xr
from zarr.storage import FsspecStore

from cciwr_mcp import dataset as ds

log = logging.getLogger(__name__)

# Errors that can only come from a bug, never from the network or the store:
# report them as bugs rather than as "store unreachable".
PROGRAMMING_ERRORS = (TypeError, AttributeError, NameError, MemoryError)


class DataAccessError(RuntimeError):
    """The CCIWR store could not be read; the message is meant for the user."""


def _failed(exc: Exception) -> DataAccessError:
    log.warning("CCIWR store read failed", exc_info=exc)  # full traceback to the server log (stderr)
    return DataAccessError(
        "Could not read the CCIWR data store "
        f"({type(exc).__name__}: {str(exc)[:200] or 'no detail'}). It may be temporarily "
        "unreachable or the connection too slow: check the internet connection and try "
        "again. No result was computed."
    )


@cache
def open_group(group: str) -> xr.Dataset:
    """Open a group lazily (metadata only) and keep it for later calls.

    chunks=None: no dask; indexing a point reads only the 20x20 inner chunks it
    touches. A failed open raises and is not cached, so the next call retries.
    """
    zarr_store = FsspecStore.from_url(ds.ZARR_PATH, storage_options=ds.STORAGE_OPTIONS, read_only=True)
    zarr_store.fs.retries = ds.S3FS_ATTEMPTS  # a class attribute in s3fs, not a constructor argument
    return xr.open_zarr(zarr_store, group=group, consolidated=True, chunks=None)


def _land_only(values: xr.DataArray, yearly_baseline: xr.DataArray) -> xr.DataArray:
    """NaN wherever the member's yearly baseline is NaN, i.e. over the ocean."""
    return values.where(yearly_baseline.notnull())


def _members(arrays: tuple[xr.DataArray, ...], ghms, gcms) -> tuple[xr.DataArray, ...]:
    """Keep only the requested members; None keeps all."""
    selection = {k: list(v) for k, v in (("ghm", ghms), ("gcm", gcms)) if v is not None}
    return tuple(a.sel(selection) for a in arrays) if selection else arrays


def read_point(
    variable: str, season: str, lat: float, lon: float, ghms=None, gcms=None,
) -> tuple[xr.DataArray, xr.DataArray]:
    """All members at the nearest cell, or those of ghms x gcms.

    Returns (change, baseline):
      change:   (ghm, gcm, ssp, horizon), relative change as a fraction
      baseline: (ghm, gcm), 1985-2014 mean in mm (per year or per season)
    """
    point = dict(lat=lat, lon=lon)
    try:
        histo = open_group("HISTO")[variable].sel(point, method="nearest")
        change = open_group("RC")[variable].sel(season=season).sel(point, method="nearest").load()
        baseline = histo.sel(season=season).load()
        if season != "yearly":
            yearly = histo.sel(season="yearly").load()
            change, baseline = _land_only(change, yearly), _land_only(baseline, yearly)
        return _members((change, baseline), ghms, gcms)
    except PROGRAMMING_ERRORS:
        raise
    except Exception as exc:  # inputs are validated before: what fails here is I/O
        raise _failed(exc) from exc


def read_region(
    variable: str, season: str, south: float, north: float, west: float, east: float,
    combos: list[tuple[str, int]] | None = None, ghms=None, gcms=None,
) -> tuple[xr.DataArray, xr.DataArray]:
    """All members (or those of ghms x gcms) for the cells whose centre lies inside the box.

    Returns (future, baseline) as absolute amounts in mm, because a regional
    change must be computed from totals, not from cell percentages:
      future:   (ghm, gcm, ssp, horizon, lat, lon), 30-year mean of each horizon
      baseline: (ghm, gcm, lat, lon), 1985-2014 mean
    With a single (ssp, horizon) in combos, only that one is read (a map needs
    one; reading all nine would fetch nine times the data).
    Latitude is descending in the store, hence slice(north, south).
    """
    box = dict(lat=slice(north, south), lon=slice(west, east))
    try:
        futur = open_group("FUTUR")[variable].sel(season=season).sel(box)
        if combos and len(combos) == 1:
            (ssp, horizon), = combos
            futur = futur.sel(ssp=[ssp], horizon=[horizon])
        histo = open_group("HISTO")[variable].sel(box)
        future, baseline = futur.load(), histo.sel(season=season).load()
        if season != "yearly":
            yearly = histo.sel(season="yearly").load()
            future, baseline = _land_only(future, yearly), _land_only(baseline, yearly)
        return _members((future, baseline), ghms, gcms)
    except PROGRAMMING_ERRORS:
        raise
    except Exception as exc:  # inputs are validated before: what fails here is I/O
        raise _failed(exc) from exc
