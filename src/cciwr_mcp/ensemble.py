"""Ensemble statistics. Pure functions, no I/O.

Arrays have the members on their first two axes, (ghm, gcm, ...): a single cell
is (ghm, gcm), a map is (ghm, gcm, lat, lon). Changes are fractions (-0.2 = -20 %).
The same rules (masking, minimum ensemble, agreement) apply to cells and regions.

The arrays hold the members the query uses: the full ensemble, or a subset the
user chose. The possible members are counted from them (GHMs that provide the
variable x GCMs), so every rule applies relative to the subset. min_ghms is 2,
or 1 when the user restricted the query to a single GHM.
"""

import warnings

import numpy as np

from cciwr_mcp import dataset as ds


def _round1(x) -> float:
    """One decimal, without negative zero: round(-0.04, 1) is -0.0; adding 0.0 gives 0.0."""
    return round(float(x), 1) + 0.0


def _provides(ghms: list[str], variable: str, ndim: int) -> np.ndarray:
    """(ghm, 1, ...) boolean: does each GHM simulate the variable at all."""
    flags = np.array([g in ds.possible_ghms(variable) for g in ghms])
    return flags.reshape(-1, *([1] * (ndim - 1)))


def valid_member_mask(
    change: np.ndarray, baseline: np.ndarray, ghms: list[str], variable: str, season: str
) -> np.ndarray:
    """True where a member counts: model provides the variable, data present,
    and baseline at or above the low-baseline threshold."""
    with np.errstate(invalid="ignore"):
        above = baseline >= ds.min_baseline_mm(season)
    return _provides(ghms, variable, baseline.ndim) & above & np.isfinite(baseline) & np.isfinite(change)


def n_possible(ghms: list[str], n_gcms: int, variable: str) -> int:
    """Members that can exist: GHMs present that provide the variable x GCMs present."""
    return sum(g in ds.possible_ghms(variable) for g in ghms) * n_gcms


def sufficient(n_valid, n_ghms, n_possible: int, min_ghms: int = ds.MIN_GHMS):
    """Minimum ensemble rule; works on scalars and arrays."""
    return (n_possible >= ds.MIN_RANGE_MEMBERS) & (n_valid >= ds.half(n_possible)) & (n_ghms >= min_ghms)


def summarise_members(
    change: np.ndarray,
    baseline: np.ndarray,
    ghms: list[str],
    gcms: list[str],
    variable: str,
    season: str,
    min_ghms: int = ds.MIN_GHMS,
) -> dict:
    """Summarise one (ssp, horizon) at one cell, or for one region.

    change, baseline: arrays of shape (len(ghms), len(gcms)); change is a fraction.
    """
    valid = valid_member_mask(change, baseline, ghms, variable, season)
    possible = n_possible(ghms, len(gcms), variable)
    n_valid = int(valid.sum())
    per_ghm = {g: int(valid[i].sum()) for i, g in enumerate(ghms) if g in ds.possible_ghms(variable)}
    n_ghms = sum(1 for n in per_ghm.values() if n > 0)

    result = {
        "n_valid": n_valid,
        "n_possible": possible,
        "members_per_ghm": per_ghm,
        "insufficient_members": not sufficient(n_valid, n_ghms, possible, min_ghms),
    }
    values_pct = change[valid] * 100

    if result["insufficient_members"]:
        # Too few members for a meaningful spread: give the raw members instead.
        reasons = []
        if possible < ds.MIN_RANGE_MEMBERS:
            reasons.append(
                f"a subset of {possible} possible members is too small for a range "
                f"(at least {ds.MIN_RANGE_MEMBERS} required)"
            )
        if n_valid < ds.half(possible):
            reasons.append(f"{n_valid} valid members, at least {ds.half(possible)} of {possible} required")
        if n_ghms < min_ghms:
            reasons.append(f"{n_ghms} hydrological model(s), at least {min_ghms} required")
        result["reason"] = "; ".join(reasons)
        result["member_values"] = [
            {"ghm": ghms[i], "gcm": gcms[j], "change_percent": _round1(change[i, j] * 100)}
            for i, j in zip(*np.nonzero(valid))
        ]
        return result

    q = np.percentile(values_pct, ds.PERCENTILES)  # linear interpolation
    result["change_percent"] = {f"p{p}": _round1(v) for p, v in zip(ds.PERCENTILES, q)}
    result["agreement"] = agreement(values_pct)
    return result


def agreement(values: np.ndarray) -> dict:
    """Share of members projecting a decrease / increase, and a robustness label."""
    n = len(values)
    share_decrease = float((values < 0).sum() / n)
    share_increase = float((values > 0).sum() / n)
    if share_decrease >= ds.ROBUST_AGREEMENT:
        direction = "robust decrease"
    elif share_increase >= ds.ROBUST_AGREEMENT:
        direction = "robust increase"
    else:
        direction = "no robust direction"
    return {
        "share_decrease": round(share_decrease, 2),
        "share_increase": round(share_increase, 2),
        "direction": direction,
    }


THRESHOLD_TOLERANCE = 1e-3  # percentage points: float32 storage turns -20 % into -19.999998 %


def beyond_threshold(change_pct: np.ndarray, threshold_percent: float) -> np.ndarray:
    """True where a change goes beyond the threshold, in the threshold's direction:
    at or below it for a negative threshold, at or above it for a positive one.
    A change equal to the threshold counts, up to float32 rounding."""
    with np.errstate(invalid="ignore"):
        if threshold_percent < 0:
            return change_pct <= threshold_percent + THRESHOLD_TOLERANCE
        return change_pct >= threshold_percent - THRESHOLD_TOLERANCE


def cell_statistics(
    change: np.ndarray,
    baseline: np.ndarray,
    ghms: list[str],
    variable: str,
    season: str,
    threshold_percent: float | None = None,
    min_ghms: int = ds.MIN_GHMS,
) -> dict[str, np.ndarray]:
    """Per-cell statistics for a map, vectorised over the trailing (lat, lon) axes.

    Applies the same masking and minimum-ensemble rules as summarise_members.
    Every statistic is NaN where a cell has too few members.
    """
    valid = valid_member_mask(change, baseline, ghms, variable, season)
    n_valid = valid.sum(axis=(0, 1))
    n_ghms = valid.any(axis=1).sum(axis=0)
    ok = sufficient(n_valid, n_ghms, n_possible(ghms, change.shape[1], variable), min_ghms)

    pct = np.where(valid, change * 100, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN cells (ocean, masked): expected
        stats = {
            "median": np.nanmedian(pct.reshape(-1, *pct.shape[2:]), axis=0),
            "share_decrease": (pct < 0).sum(axis=(0, 1)) / n_valid,
            "share_increase": (pct > 0).sum(axis=(0, 1)) / n_valid,
        }
        if threshold_percent is not None:
            stats["share_beyond"] = beyond_threshold(pct, threshold_percent).sum(axis=(0, 1)) / n_valid
    stats = {k: np.where(ok, v, np.nan) for k, v in stats.items()}
    stats["n_valid"] = n_valid
    stats["sufficient"] = ok
    return stats


def summarise_baseline(baseline: np.ndarray, ghms: list[str], variable: str, season: str) -> dict:
    """Range of the 1985-2014 baseline (absolute, in mm) over all members with data.

    Members below the low-baseline threshold are included here, because the
    absolute value is still meaningful and explains why they are excluded from
    relative changes; how many fall below it is reported.
    """
    values = baseline[_provides(ghms, variable, baseline.ndim) & np.isfinite(baseline)]
    if values.size == 0:
        return {"n_members": 0}

    return {
        "median": _round1(np.median(values)),
        "min": _round1(values.min()),
        "max": _round1(values.max()),
        "n_members": int(values.size),
        "n_below_threshold": int((values < ds.min_baseline_mm(season)).sum()),
        "threshold": ds.min_baseline_mm(season),
    }
