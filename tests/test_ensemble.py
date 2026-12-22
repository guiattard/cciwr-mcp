"""Offline tests of the ensemble rules on synthetic GHM x GCM matrices."""

import numpy as np
import pytest

from cciwr_mcp import dataset as ds
from cciwr_mcp.ensemble import agreement, beyond_threshold, sufficient, summarise_members, valid_member_mask

GHMS, GCMS = list(ds.GHMS), list(ds.GCMS)
CWATM, JULES, MIROC, WATERGAP = (GHMS.index(g) for g in GHMS)
# Rows of the GHMs that provide runoff (all but CWatM)
QTOT_ROWS = [GHMS.index(g) for g in ds.possible_ghms("qtot")]


def matrices(change=-0.1, baseline=100.0):
    return np.full((4, 5), change), np.full((4, 5), baseline)


def test_no_negative_zero():
    change, base = matrices(change=-0.0004)  # -0.04 % rounds to 0.0, not -0.0
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert str(r["change_percent"]["p50"]) == "0.0"


@pytest.mark.parametrize("variable", list(ds.VARIABLES))
def test_every_variable_has_15_possible_members(variable):
    assert ds.n_possible(variable) == 15
    assert ds.min_members(variable) == 8


def test_full_ensemble_qtot():
    change, base = matrices()
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert (r["n_valid"], r["n_possible"]) == (15, 15)
    assert r["insufficient_members"] is False
    assert r["change_percent"]["p50"] == pytest.approx(-10.0)  # fraction -> %


def test_jules_never_counts_for_recharge():
    change, base = matrices()  # JULES has data here, but must be ignored for qr
    r = summarise_members(change, base, GHMS, GCMS, "qr", "yearly")
    assert (r["n_valid"], r["n_possible"]) == (15, 15)
    assert "jules-es-vn6p3" not in r["members_per_ghm"]


@pytest.mark.parametrize("variable", ["qtot", "evap_total"])
def test_cwatm_never_counts_for_runoff_or_evapotranspiration(variable):
    # ISIMIP caveat #34: excluded by rule, even where the store (v1.0) still has values
    change, base = matrices()
    change[CWATM, :] = 5.0  # would shift every percentile if it were counted
    r = summarise_members(change, base, GHMS, GCMS, variable, "yearly")
    assert (r["n_valid"], r["n_possible"]) == (15, 15)
    assert set(r["members_per_ghm"]) == {"jules-es-vn6p3", "miroc-integ-land", "watergap2-2e"}
    assert r["change_percent"]["p90"] == pytest.approx(-10.0)
    assert not valid_member_mask(change, base, GHMS, variable, "yearly")[CWATM].any()


def test_cwatm_still_counts_for_recharge():
    change, base = matrices()
    r = summarise_members(change, base, GHMS, GCMS, "qr", "yearly")
    assert r["members_per_ghm"]["cwatm"] == 5


@pytest.mark.parametrize(
    "season, baseline, kept",
    [("yearly", 4.9, False), ("yearly", 5.0, True), ("JJA", 0.9, False), ("JJA", 1.0, True), ("yearly", -0.05, False)],
)
def test_low_baseline_mask(season, baseline, kept):
    change, base = matrices(baseline=baseline)
    valid = valid_member_mask(change, base, GHMS, "qtot", season)
    assert valid[QTOT_ROWS].all() == kept


def test_nan_members_excluded():
    change, base = matrices()
    change[MIROC, :] = np.nan  # a whole GHM missing
    change[WATERGAP, 0] = np.nan  # and one more member
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["n_valid"] == 9
    assert r["members_per_ghm"] == {"jules-es-vn6p3": 5, "miroc-integ-land": 0, "watergap2-2e": 4}
    assert r["insufficient_members"] is False  # 9 of 15, from 2 GHMs


def test_insufficient_below_half_lists_members():
    change, base = matrices()
    base[JULES, :] = 1.0  # one GHM masked out -> 10 of 15 valid
    base[MIROC, :2] = 1.0  # 8 of 15: exactly half rounded up, still OK
    assert summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")["insufficient_members"] is False
    base[MIROC, 2] = 1.0  # 7 of 15 -> below half
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert "7 valid members, at least 8 of 15 required" in r["reason"]
    assert "hydrological model" not in r["reason"]  # still 2 GHMs
    assert "change_percent" not in r and "agreement" not in r
    assert len(r["member_values"]) == 7
    assert {m["ghm"] for m in r["member_values"]} == {"miroc-integ-land", "watergap2-2e"}


def test_recharge_half_rounds_up():
    change, base = matrices()
    base[CWATM, :] = 1.0  # cwatm masked
    base[MIROC, :3] = 1.0  # 7 of 15 valid -> below ceil(7.5) = 8
    r = summarise_members(change, base, GHMS, GCMS, "qr", "yearly")
    assert r["insufficient_members"] is True
    assert "at least 8 of 15" in r["reason"]


def test_insufficient_with_one_ghm():
    # With 5 GCMs per GHM, one GHM alone is always below half of 15; still check
    # both reasons are reported.
    change, base = matrices()
    base[:WATERGAP, :] = 1.0  # only WaterGAP left
    r = summarise_members(change, base, GHMS, GCMS, "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert "5 valid members, at least 8 of 15 required" in r["reason"]
    assert "1 hydrological model(s), at least 2 required" in r["reason"]


def test_two_ghm_rule_on_arrays():
    # The 2-GHM rule on its own, as cell_statistics applies it to maps: enough
    # members but a single GHM is not sufficient.
    assert sufficient(np.array([10, 10, 7]), np.array([2, 1, 3]), "qtot").tolist() == [True, False, False]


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
