"""Offline tests of the ensemble rules on synthetic GHM x GCM matrices."""

import numpy as np
import pytest

from cciwr_mcp import dataset as ds
from cciwr_mcp.ensemble import agreement, beyond_threshold, summarise_members, valid_member_mask

GHMS, GCMS = list(ds.GHMS), list(ds.GCMS)
JULES = GHMS.index("jules-es-vn6p3")


def matrices(change=-0.1, baseline=100.0):
    return np.full((4, 5), change), np.full((4, 5), baseline)


def test_no_negative_zero():
    change, base = matrices(change=-0.0004)  # -0.04 % rounds to 0.0, not -0.0
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert str(r["change_percent"]["p50"]) == "0.0"


def test_full_ensemble_qtot():
    change, base = matrices()
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert (r["n_valid"], r["n_possible"]) == (20, 20)
    assert r["insufficient_members"] is False
    assert r["change_percent"]["p50"] == pytest.approx(-10.0)  # fraction -> %


def test_jules_never_counts_for_recharge():
    change, base = matrices()  # JULES has data here, but must be ignored for qr
    r = summarise_members(change, base, GHMS, GCMS, "qr", "yearly")
    assert (r["n_valid"], r["n_possible"]) == (15, 15)
    assert "jules-es-vn6p3" not in r["members_per_ghm"]


@pytest.mark.parametrize(
    "season, baseline, kept",
    [("yearly", 4.9, False), ("yearly", 5.0, True), ("JJA", 0.9, False), ("JJA", 1.0, True), ("yearly", -0.05, False)],
)
def test_low_baseline_mask(season, baseline, kept):
    change, base = matrices(baseline=baseline)
    assert valid_member_mask(change, base, GHMS, "qtot", season).all() == kept


def test_nan_members_excluded():
    change, base = matrices()
    change[0, :] = np.nan
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["n_valid"] == 15
    assert r["members_per_ghm"]["cwatm"] == 0


def test_insufficient_below_half_lists_members():
    change, base = matrices()
    base[:2, :] = 1.0  # two GHMs masked out -> 10 of 20 valid: still OK (half)
    assert summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")["insufficient_members"] is False
    base[2, 0] = 1.0  # 9 of 20 -> below half
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert "9 valid members" in r["reason"]
    assert "change_percent" not in r and "agreement" not in r
    assert len(r["member_values"]) == 9


def test_recharge_half_rounds_up():
    change, base = matrices()
    base[0, :] = 1.0  # cwatm masked
    base[2, :3] = 1.0  # 7 of 15 valid -> below ceil(7.5) = 8
    r = summarise_members(change, base, GHMS, GCMS, "qr", "yearly")
    assert r["insufficient_members"] is True
    assert "at least 8 of 15" in r["reason"]


def test_insufficient_with_one_ghm():
    # With 5 GCMs per GHM, one GHM alone is always below half; still check both
    # reasons are reported.
    change, base = matrices()
    base[1:, :] = 1.0
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert "1 hydrological model(s)" in r["reason"]


@pytest.mark.parametrize(
    "values, direction",
    [
        ([-1] * 8 + [1] * 2, "robust decrease"),
        ([-1] * 7 + [1] * 3, "no robust direction"),
        ([1] * 9 + [-1], "robust increase"),
        ([0] * 10, "no robust direction"),
    ],
)
def test_agreement(values, direction):
    assert agreement(np.array(values, dtype=float))["direction"] == direction


def test_threshold_counts_a_change_equal_to_it_despite_float32():
    # 80/100 - 1 in float32, times 100, is -19.999998: it still counts as "<= -20 %"
    change = (np.float32(80) / np.float32(100) - np.float32(1)) * 100
    assert change != -20
    assert beyond_threshold(np.array([change, -19.9, -25.0, np.nan]), -20).tolist() == [True, False, True, False]
    assert beyond_threshold(np.array([20.0, 19.9, 35.0]), 20).tolist() == [True, False, True]
