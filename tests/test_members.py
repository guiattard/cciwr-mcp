"""Restricting an analysis to chosen members (ghms, gcms): the rules, on small
synthetic arrays, and how the subset is echoed in results, figures and file names."""

import numpy as np
import pytest

from cciwr_mcp import dataset as ds
from cciwr_mcp import store
from cciwr_mcp.chart import percentile_box_png
from cciwr_mcp.ensemble import cell_statistics, summarise_members
from cciwr_mcp.maps import consensus_map_png
from cciwr_mcp.point import QueryError, point_projection, select_members, summarise_point, to_markdown
from cciwr_mcp.region import summarise_region, to_markdown as region_markdown
from test_point import synthetic_cell
from test_region import QUERY, synthetic_region

WATERGAP, MIROC, JULES, CWATM = "watergap2-2e", "miroc-integ-land", "jules-es-vn6p3", "cwatm"
GFDL, UKESM = "gfdl-esm4", "ukesm1-0-ll"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


# --- Which members a query uses -------------------------------------------


def test_no_filter_is_the_full_ensemble():
    s = ds.member_subset("qtot")
    assert not s.filtered
    assert (s.n_possible, s.min_ghms, s.file_suffix(), s.caveats()) == (15, 2, "", [])


@pytest.mark.parametrize("ghms, gcms", [(list(ds.GHMS), None), (None, list(ds.GCMS)), (list(ds.GHMS), list(ds.GCMS))])
def test_asking_for_every_model_is_no_filter(ghms, gcms):
    assert not ds.member_subset("qtot", ghms, gcms).filtered


def test_names_in_dataset_order_without_duplicates():
    s = ds.member_subset("qtot", [WATERGAP, MIROC, WATERGAP], [UKESM, GFDL])
    assert (s.ghms, s.gcms) == ((MIROC, WATERGAP), (GFDL, UKESM))


@pytest.mark.parametrize(
    "variable, ghms, gcms, n_possible, half",
    [
        ("qtot", [WATERGAP], None, 5, 3),
        ("qtot", None, [GFDL, UKESM], 6, 3),
        ("qr", [CWATM, MIROC], [GFDL, UKESM], 4, 2),
        ("evap_total", [JULES, MIROC, WATERGAP], [GFDL], 3, 2),
    ],
)
def test_possible_members_of_a_subset(variable, ghms, gcms, n_possible, half):
    s = ds.member_subset(variable, ghms, gcms)
    assert s.filtered
    assert (s.n_possible, ds.half(s.n_possible)) == (n_possible, half)


@pytest.mark.parametrize(
    "variable, ghms, dropped, reason",
    [
        ("qtot", [CWATM, WATERGAP], CWATM, "caveat #34"),
        ("evap_total", [CWATM, JULES], CWATM, "caveat #34"),
        ("qr", [JULES, WATERGAP], JULES, "does not simulate groundwater recharge"),
    ],
)
def test_model_without_the_variable_is_dropped_and_said(variable, ghms, dropped, reason):
    s = select_members(variable, ghms)
    assert dropped not in s.ghms
    assert reason in s.dropped_ghms[dropped]
    assert f"Dropped: {dropped}" in s.label()


@pytest.mark.parametrize(
    "variable, ghms, message",
    [
        ("qr", [JULES], "JULES-ES-VN6P3 does not simulate groundwater recharge"),
        ("qtot", [CWATM], "ISIMIP caveat #34"),
        ("evap_total", [CWATM], "ISIMIP caveat #34"),
    ],
)
def test_nothing_left_is_refused_with_the_reason(variable, ghms, message):
    with pytest.raises(QueryError, match=message) as err:
        select_members(variable, ghms)
    assert "Hydrological models that provide" in str(err.value)


@pytest.mark.parametrize(
    "ghms, gcms, message",
    [([], None, "Empty list"), (None, [], "Empty list"), (["watergap"], None, "Unknown hydrological model"),
     (None, ["gfdl"], "Unknown climate model")],
)
def test_invalid_lists_refused(ghms, gcms, message):
    with pytest.raises(QueryError, match=message):
        select_members("qtot", ghms, gcms)


def test_single_ghm_rule_waived_only_when_the_user_chose_one_ghm():
    assert ds.member_subset("qtot", [WATERGAP]).min_ghms == 1
    # cwatm dropped, WaterGAP left: the user chose the models, so the waiver applies
    assert ds.member_subset("qtot", [CWATM, WATERGAP]).min_ghms == 1
    assert ds.member_subset("qtot", [MIROC, WATERGAP]).min_ghms == 2
    assert ds.member_subset("qtot", None, [GFDL]).min_ghms == 2


def test_subset_caveats():
    one_ghm = ds.member_subset("qtot", [WATERGAP]).caveats()
    assert one_ghm == [ds.SUBSET_CAVEAT, ds.SINGLE_GHM_CAVEAT]
    assert "climate-model uncertainty only" in one_ghm[1]
    one_gcm = ds.member_subset("qtot", None, [GFDL]).caveats()
    assert one_gcm == [ds.SUBSET_CAVEAT, ds.SINGLE_GCM_CAVEAT]
    assert ds.member_subset("qtot", [MIROC, WATERGAP], [GFDL, UKESM]).caveats() == [ds.SUBSET_CAVEAT]


def test_file_suffixes_differ_between_subsets():
    suffixes = [
        ds.member_subset("qtot", g, c).file_suffix()
        for g, c in [(None, None), ([WATERGAP], None), (None, [GFDL, UKESM]), ([WATERGAP], [GFDL, UKESM]),
                     ([MIROC, WATERGAP], None)]
    ]
    assert suffixes == ["", "_watergap", "_gfdl+ukesm", "_watergap_gfdl+ukesm", "_miroc+watergap"]


def test_label():
    assert ds.member_subset("qtot", [WATERGAP]).label() == (
        "Members restricted to hydrological model watergap2-2e and all 5 climate models: "
        "5 possible members, not the full ensemble of 15."
    )
    assert "climate models gfdl-esm4, ukesm1-0-ll" in ds.member_subset("qtot", None, [GFDL, UKESM]).label()


# --- The rules, relative to the subset --------------------------------------


def one_ghm(change=-0.1, baseline=100.0):
    return np.full((1, 5), change), np.full((1, 5), baseline)


def test_single_ghm_gets_percentiles_with_half_of_its_members():
    change, base = one_ghm()
    change[0, :] = [-0.3, -0.2, -0.1, 0.1, 0.2]
    base[0, 3:] = 1.0  # 3 of 5 valid
    r = summarise_members(change, base, [WATERGAP], list(ds.GCMS), "qtot", "yearly", min_ghms=1)
    assert (r["n_valid"], r["n_possible"], r["insufficient_members"]) == (3, 5, False)
    assert r["members_per_ghm"] == {WATERGAP: 3}
    assert r["change_percent"]["p50"] == pytest.approx(-20.0)
    base[0, 2] = 1.0  # 2 of 5
    r = summarise_members(change, base, [WATERGAP], list(ds.GCMS), "qtot", "yearly", min_ghms=1)
    assert r["insufficient_members"] is True
    assert r["reason"] == "2 valid members, at least 3 of 5 required"


def test_single_ghm_without_the_waiver_is_insufficient():
    change, base = one_ghm()
    r = summarise_members(change, base, [WATERGAP], list(ds.GCMS), "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert "1 hydrological model(s), at least 2 required" in r["reason"]


def test_two_ghm_subset_keeps_the_two_ghm_rule():
    change, base = np.full((2, 5), -0.1), np.full((2, 5), 100.0)
    ghms = [MIROC, WATERGAP]
    r = summarise_members(change, base, ghms, list(ds.GCMS), "qtot", "yearly")
    assert (r["n_valid"], r["n_possible"], r["insufficient_members"]) == (10, 10, False)
    base[0, :] = 1.0  # MIROC masked: 5 of 10 valid is half, but from one GHM
    r = summarise_members(change, base, ghms, list(ds.GCMS), "qtot", "yearly")
    assert r["insufficient_members"] is True
    assert r["reason"] == "1 hydrological model(s), at least 2 required"


@pytest.mark.parametrize("ghms, gcms", [([JULES, MIROC, WATERGAP], [GFDL]), ([MIROC, WATERGAP], [GFDL, UKESM])])
def test_subset_too_small_for_a_range_lists_members(ghms, gcms):
    change, base = np.full((len(ghms), len(gcms)), -0.1), np.full((len(ghms), len(gcms)), 100.0)
    r = summarise_members(change, base, ghms, gcms, "qtot", "yearly")
    n = len(ghms) * len(gcms)
    assert (r["n_valid"], r["n_possible"], r["insufficient_members"]) == (n, n, True)
    assert r["reason"] == f"a subset of {n} possible members is too small for a range (at least 5 required)"
    assert len(r["member_values"]) == n and "change_percent" not in r


def test_cell_statistics_of_a_single_ghm():
    change = np.full((1, 5, 1, 2), -0.2)
    base = np.full((1, 5, 1, 2), 100.0)
    base[0, 2:, 0, 1] = 1.0  # second cell: 2 of 5 valid
    stats = cell_statistics(change, base, [WATERGAP], "qtot", "yearly", min_ghms=1)
    assert stats["sufficient"].tolist() == [[True, False]]
    assert stats["median"][0, 0] == pytest.approx(-20.0) and np.isnan(stats["median"][0, 1])


# --- Results, markdown and figures ------------------------------------------


def watergap_cell(**kw):
    change, base = synthetic_cell(**kw)
    return change.sel(ghm=[WATERGAP]), base.sel(ghm=[WATERGAP])


def test_point_result_echoes_the_subset():
    subset = select_members("qtot", [CWATM, WATERGAP])
    r = summarise_point(*watergap_cell(), "qtot", "yearly", query=(45.76, 4.84), subset=subset)
    row = r["results"][0]
    assert (row["n_valid"], row["n_possible"], row["insufficient_members"]) == (5, 5, False)
    assert row["members_per_ghm"] == {WATERGAP: 5}
    f = r["members_filter"]
    assert (f["ghms"], f["gcms"], f["n_possible"], f["single_ghm"], f["single_gcm"]) == (
        [WATERGAP], list(ds.GCMS), 5, True, False)
    assert CWATM in f["dropped_ghms"]
    assert r["caveats"][:2] == [ds.SUBSET_CAVEAT, ds.SINGLE_GHM_CAVEAT]
    assert "member_filter" in r["method"]
    md = to_markdown(r)
    assert md.splitlines()[1] == f"**{f['label']}**"
    assert "| 5/5 |" in md and "Dropped: cwatm" in md


def test_full_ensemble_result_has_no_filter_entry():
    r = summarise_point(*synthetic_cell(), "qtot", "yearly", query=(45.76, 4.84))
    assert "members_filter" not in r and "member_filter" not in r["method"]
    assert "Members restricted" not in to_markdown(r)


def test_region_result_echoes_the_subset():
    baseline = np.full((4, 6), 100.0)
    future, base = synthetic_region(baseline * 0.7, baseline)
    gcms = [GFDL, UKESM]
    subset = select_members("qtot", [MIROC, WATERGAP], gcms)
    result, maps = summarise_region(
        future.sel(ghm=[MIROC, WATERGAP], gcm=gcms), base.sel(ghm=[MIROC, WATERGAP], gcm=gcms),
        "qtot", "yearly", -20.0, {**QUERY, "threshold_percent": -20.0}, [("ssp585", 2085)], subset,
    )
    row = result["results"][0]
    assert (row["regional"]["n_valid"], row["regional"]["n_possible"]) == (4, 4)
    # 4 possible members: too small for a range, in each cell and for the region
    assert row["regional"]["insufficient_members"] is True
    assert row["area_share"]["insufficient_members"] == 1.0
    assert result["members_filter"]["n_possible"] == 4
    md = region_markdown(result)
    assert "**Members restricted to hydrological models miroc-integ-land, watergap2-2e" in md
    assert consensus_map_png(result, maps).startswith(PNG_MAGIC)


@pytest.mark.parametrize("ghms, gcms", [([WATERGAP], None), (None, [GFDL, UKESM, "mri-esm2-0"]), ([MIROC, WATERGAP], [GFDL])])
def test_figures_of_a_subset_render(ghms, gcms):
    subset = select_members("qtot", ghms, gcms)
    change, base = synthetic_cell()
    sel = dict(ghm=list(subset.ghms), gcm=list(subset.gcms))
    r = summarise_point(change.sel(sel), base.sel(sel), "qtot", "yearly", query=(45.76, 4.84), subset=subset)
    if any(not x["insufficient_members"] for x in r["results"]):
        assert percentile_box_png(r).startswith(PNG_MAGIC)
    rng = np.random.default_rng(0)
    baseline = np.full((4, 6), 100.0)
    future, base = synthetic_region(baseline * rng.uniform(0.5, 1.5, baseline.shape), baseline)
    result, maps = summarise_region(future.sel(sel), base.sel(sel), "qtot", "yearly", -20.0,
                                    {**QUERY, "threshold_percent": -20.0}, [("ssp585", 2085)], subset)
    assert consensus_map_png(result, maps).startswith(PNG_MAGIC)


# --- The store selects the members; full-ensemble reads are unchanged -------


def test_store_asked_for_the_subset_only_when_filtered(monkeypatch):
    calls = []

    def read_point(variable, season, lat, lon, **members):
        calls.append(members)
        change, base = synthetic_cell()
        sel = {k[:-1]: v for k, v in members.items()}
        return (change.sel(sel), base.sel(sel)) if sel else (change, base)

    monkeypatch.setattr(store, "read_point", read_point)
    point_projection(45.76, 4.84, "qtot")
    point_projection(45.76, 4.84, "qtot", ghms=list(ds.GHMS))  # every model: no filter
    r = point_projection(45.76, 4.84, "qtot", ghms=[WATERGAP], gcms=[GFDL, UKESM, "mri-esm2-0"])
    assert calls == [{}, {}, {"ghms": [WATERGAP], "gcms": [GFDL, "mri-esm2-0", UKESM]}]
    assert r["results"][0]["n_possible"] == 3 and r["results"][0]["insufficient_members"] is True


def test_store_selects_members_after_the_read(monkeypatch):
    from test_store import fake_groups

    groups = fake_groups()
    monkeypatch.setattr(store, "open_group", lambda group: groups[group])
    change, base = store.read_point("qtot", "JJA", 41.0, 0.6, ghms=[WATERGAP], gcms=[GFDL, UKESM])
    assert change.sizes["ghm"] == base.sizes["ghm"] == 1 and change.sizes["gcm"] == 2
    future, base = store.read_region("qtot", "yearly", 40, 42, 0, 2, combos=[("ssp585", 2085)], gcms=[GFDL])
    assert (future.sizes["ghm"], future.sizes["gcm"], base.sizes["gcm"]) == (4, 1, 1)


@pytest.mark.network
def test_lyon_runoff_watergap_only_real_data():
    r = point_projection(45.75, 4.75, "qtot", ghms=[WATERGAP])
    row = next(x for x in r["results"] if x["ssp"] == "ssp585" and x["horizon"] == 2085)
    assert (row["n_valid"], row["n_possible"]) == (5, 5)
    assert row["members_per_ghm"] == {WATERGAP: 5}
    assert row["insufficient_members"] is False
    assert r["members_filter"]["single_ghm"] is True
    assert ds.SINGLE_GHM_CAVEAT in r["caveats"]
