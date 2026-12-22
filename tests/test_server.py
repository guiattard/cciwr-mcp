"""The server as an MCP client sees it. Data reads are replaced by a synthetic cell."""

import sys

import numpy as np
import pytest
from mcp import Client, StdioServerParameters

from cciwr_mcp import store
from cciwr_mcp.server import server
from test_point import synthetic_cell
from test_region import synthetic_region

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def fake_store(monkeypatch):
    def read_point(variable, season, lat, lon):
        return synthetic_cell(change=-0.2, baseline=100.0)

    monkeypatch.setattr(store, "read_point", read_point)


async def test_tools_listed_with_schemas():
    """The schemas are what the model reads: enums, ranges, required fields, hints."""
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"dataset_info", "point_projection", "point_chart", "region_summary", "region_map"}

    point = tools["point_projection"].input_schema
    assert set(point["required"]) == {"lat", "lon", "variable"}
    assert point["properties"]["variable"]["enum"] == ["qr", "qtot", "evap_total"]
    assert point["properties"]["season"]["enum"] == ["yearly", "DJF", "MAM", "JJA", "SON"]
    assert point["properties"]["season"]["default"] == "yearly"
    assert (point["properties"]["lat"]["minimum"], point["properties"]["lat"]["maximum"]) == (-90, 90)
    assert (point["properties"]["lon"]["minimum"], point["properties"]["lon"]["maximum"]) == (-180, 180)
    assert "description" in point["properties"]["season"]

    region = tools["region_map"].input_schema
    assert set(region["required"]) == {"south", "north", "west", "east", "variable", "ssp", "horizon"}
    assert region["properties"]["horizon"]["enum"] == [2030, 2055, 2085]
    assert region["properties"]["ssp"]["enum"] == ["ssp126", "ssp370", "ssp585"]
    assert "180" in tools["region_summary"].description  # the box rules are stated

    for name in ("dataset_info", "point_projection", "region_summary"):
        assert tools[name].annotations.read_only_hint is True
    for name in ("point_chart", "region_map"):
        assert tools[name].annotations.read_only_hint is False
        assert tools[name].annotations.destructive_hint is False


async def test_instructions_sent():
    async with Client(server) as client:
        text = client.instructions.lower()
    assert "never present the median alone" in text
    assert "never \"15 models\"" in text
    assert "20 members" not in text
    assert "scenario_label" in text


async def test_dataset_info():
    async with Client(server) as client:
        r = await client.call_tool("dataset_info", {})
    assert not r.is_error
    assert {v: info["max_members"] for v, info in r.structured_content["variables"].items()} == {
        "qr": 15, "qtot": 15, "evap_total": 15,
    }
    ensemble = r.structured_content["ensemble"]
    assert "15 members are not 15 models" in ensemble and "20" not in ensemble
    assert "caveat #34" in ensemble
    assert "caveat #34" in " ".join(r.structured_content["variables"]["qtot"]["caveats"])
    assert "Döll" in r.content[0].text


async def test_point_projection_markdown_and_json(fake_store):
    async with Client(server) as client:
        r = await client.call_tool("point_projection", {"lat": 45.76, "lon": 4.84, "variable": "qtot"})
    assert not r.is_error
    assert len(r.structured_content["results"]) == 9
    assert "| SSP5-8.5 (very high emissions) | 2071-2100 | -20.0 |" in r.content[0].text


async def test_point_chart_image_file_and_table(fake_store, tmp_path, monkeypatch):
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(tmp_path))
    async with Client(server) as client:
        r = await client.call_tool("point_chart", {"lat": 45.76, "lon": 4.84, "variable": "qtot"})
    assert not r.is_error
    image, text = r.content
    assert image.type == "image" and image.mime_type == "image/png"
    assert r.structured_content is None  # so clients show the image, not only JSON
    saved = tmp_path / "cciwr_qtot_yearly_45.75_4.75.png"
    assert saved.exists() and str(saved) in text.text
    assert "| SSP5-8.5 (very high emissions) | 2071-2100 | -20.0 |" in text.text


async def test_point_chart_nothing_to_plot(monkeypatch, tmp_path):
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(store, "read_point", lambda *a: synthetic_cell(baseline=0.5))
    async with Client(server) as client:
        r = await client.call_tool("point_chart", {"lat": 23.0, "lon": 10.0, "variable": "qtot"})
    assert not r.is_error
    assert [c.type for c in r.content] == ["text"]
    assert r.content[0].text.startswith("No chart")
    assert not list(tmp_path.iterdir())


@pytest.fixture
def fake_region(monkeypatch):
    """Returns the list of combos each read asked for."""
    baseline = np.full((4, 6), 100.0)
    future = np.where(np.arange(6) < 3, 50.0, 150.0) * np.ones((4, 1))
    reads = []

    def read_region(*args, combos=None):
        reads.append(combos)
        return synthetic_region(future, baseline)

    monkeypatch.setattr(store, "read_region", read_region)
    return reads


BOX = {"south": 40, "north": 42, "west": 0, "east": 3, "variable": "qtot"}


async def test_region_summary(fake_region):
    async with Client(server) as client:
        r = await client.call_tool("region_summary", {**BOX, "threshold_percent": -20})
    assert not r.is_error
    assert len(r.structured_content["results"]) == 9
    assert r.structured_content["results"][0]["area_share"]["robust_increase"] == 0.5
    assert "Area: robust decrease" in r.content[0].text


async def test_region_map(fake_region, tmp_path, monkeypatch):
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(tmp_path))
    async with Client(server) as client:
        r = await client.call_tool("region_map", {**BOX, "ssp": "ssp585", "horizon": 2085, "threshold_percent": -20})
    assert not r.is_error
    image, text = r.content
    assert image.type == "image" and r.structured_content is None
    saved = tmp_path / "cciwr_region_qtot_yearly_ssp585_2085_40_42_0_3_t-20.png"
    assert saved.exists() and str(saved) in text.text
    assert text.text.count("| SSP") == 1  # only the requested scenario and period
    assert fake_region == [[("ssp585", 2085)]]  # and only that one is read from the store


@pytest.mark.parametrize("tool, args", [
    ("point_chart", {"lat": 45.76, "lon": 4.84, "variable": "qtot"}),
    ("region_map", {**BOX, "ssp": "ssp585", "horizon": 2085}),
])
async def test_image_still_returned_when_saving_fails(fake_store, fake_region, tmp_path, monkeypatch, tool, args):
    not_a_folder = tmp_path / "file.txt"
    not_a_folder.write_text("")
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(not_a_folder))
    async with Client(server) as client:
        r = await client.call_tool(tool, args)
    assert not r.is_error
    image, text = r.content
    assert image.type == "image"
    assert "not saved to disk" in text.text and "| SSP" in text.text


async def test_region_too_large_message_reaches_model():
    async with Client(server) as client:
        r = await client.call_tool("region_summary", {"south": -60, "north": 60, "west": 0, "east": 10, "variable": "qtot"})
    assert r.is_error
    assert "too large" in r.content[0].text


@pytest.fixture
def store_down(monkeypatch):
    def unreachable(group):
        raise OSError("Could not connect to the endpoint URL")

    monkeypatch.setattr(store, "open_group", unreachable)


@pytest.mark.parametrize(
    "tool, args",
    [
        ("point_projection", {"lat": 45.76, "lon": 4.84, "variable": "qr"}),
        ("region_summary", BOX),
    ],
)
async def test_store_unreachable_message_reaches_model(store_down, tool, args):
    async with Client(server) as client:
        r = await client.call_tool(tool, args)
    assert r.is_error
    text = r.content[0].text
    assert "Could not read the CCIWR data store (OSError: Could not connect" in text
    assert "No result was computed" in text


def test_output_dir_default_and_override(monkeypatch, tmp_path):
    from cciwr_mcp import server as srv

    monkeypatch.delenv("CCIWR_OUTPUT_DIR", raising=False)
    monkeypatch.setattr(srv, "DEFAULT_OUTPUT_DIR", tmp_path / "default")
    assert srv.output_dir() == tmp_path / "default" and (tmp_path / "default").is_dir()
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(tmp_path / "custom"))
    assert srv.output_dir() == tmp_path / "custom"
    # A relative path is made absolute, so the path reported to the user can be opened
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", "relative")
    assert srv.output_dir() == tmp_path / "relative" and srv.output_dir().is_absolute()


def test_default_output_dir_is_visible():
    from pathlib import Path

    from cciwr_mcp.server import DEFAULT_OUTPUT_DIR

    assert DEFAULT_OUTPUT_DIR == Path.home() / "cciwr-outputs"


async def test_invalid_variable_rejected_by_schema():
    async with Client(server) as client:
        r = await client.call_tool("point_projection", {"lat": 45, "lon": 4, "variable": "runoff"})
    assert r.is_error


async def test_ocean_cell_message_reaches_model(monkeypatch):
    monkeypatch.setattr(store, "read_point", lambda *a: synthetic_cell(change=np.nan, baseline=np.nan))
    async with Client(server) as client:
        r = await client.call_tool("point_projection", {"lat": 0.1, "lon": -150.1, "variable": "qtot"})
    assert r.is_error
    assert "No land data" in r.content[0].text  # a ToolError, not a generic crash


async def test_stdio_transport():
    """Launch the real server process: stdout must carry only MCP messages."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "cciwr_mcp.server"])
    async with Client(params) as client:
        r = await client.call_tool("dataset_info", {})
    assert not r.is_error


# --- Member subsets (ghms, gcms) ---------------------------------------------


@pytest.fixture
def selecting_store(monkeypatch):
    """A fake store that, like the real one, returns only the requested members."""
    def read_point(variable, season, lat, lon, ghms=None, gcms=None):
        change, base = synthetic_cell(change=-0.2, baseline=100.0)
        sel = {k: v for k, v in (("ghm", ghms), ("gcm", gcms)) if v is not None}
        return change.sel(sel), base.sel(sel)

    def read_region(*args, combos=None, ghms=None, gcms=None):
        future, base = synthetic_region(np.full((4, 6), 80.0), np.full((4, 6), 100.0))
        sel = {k: v for k, v in (("ghm", ghms), ("gcm", gcms)) if v is not None}
        return future.sel(sel), base.sel(sel)

    monkeypatch.setattr(store, "read_point", read_point)
    monkeypatch.setattr(store, "read_region", read_region)


async def test_member_filter_schemas():
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    for name in ("point_projection", "point_chart", "region_summary", "region_map"):
        props = tools[name].input_schema["properties"]
        ghms, gcms = props["ghms"]["anyOf"][0], props["gcms"]["anyOf"][0]
        assert ghms["items"]["enum"] == ["cwatm", "jules-es-vn6p3", "miroc-integ-land", "watergap2-2e"]
        assert gcms["items"]["enum"] == ["gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll"]
        assert ghms["minItems"] == gcms["minItems"] == 1
        assert props["ghms"]["default"] is None and "ghms" not in tools[name].input_schema["required"]
    assert "ghms" not in tools["dataset_info"].input_schema.get("properties", {})


async def test_instructions_on_member_filters():
    async with Client(server) as client:
        text = client.instructions.lower()
    assert "unless the user explicitly asks for specific models" in text
    assert "never because the projection is more certain" in text


async def test_point_projection_with_a_filter(selecting_store):
    async with Client(server) as client:
        r = await client.call_tool(
            "point_projection", {"lat": 45.76, "lon": 4.84, "variable": "qtot", "ghms": ["cwatm", "watergap2-2e"]}
        )
    assert not r.is_error
    f = r.structured_content["members_filter"]
    assert f["ghms"] == ["watergap2-2e"] and "cwatm" in f["dropped_ghms"] and f["single_ghm"] is True
    assert r.structured_content["results"][0]["n_possible"] == 5
    assert "**Members restricted to hydrological model watergap2-2e" in r.content[0].text


async def test_nothing_left_reaches_model():
    async with Client(server) as client:
        r = await client.call_tool("point_projection", {"lat": 45.76, "lon": 4.84, "variable": "qr", "ghms": ["jules-es-vn6p3"]})
    assert r.is_error
    assert "does not simulate groundwater recharge" in r.content[0].text


async def test_figures_of_subsets_get_their_own_files(selecting_store, tmp_path, monkeypatch):
    monkeypatch.setenv("CCIWR_OUTPUT_DIR", str(tmp_path))
    point = {"lat": 45.76, "lon": 4.84, "variable": "qtot"}
    region = {**BOX, "ssp": "ssp585", "horizon": 2085}
    async with Client(server) as client:
        for args in (point, {**point, "ghms": ["watergap2-2e"]}, {**point, "gcms": ["ukesm1-0-ll", "gfdl-esm4", "mri-esm2-0"]}):
            assert not (await client.call_tool("point_chart", args)).is_error
        for args in (region, {**region, "ghms": ["watergap2-2e"], "gcms": ["gfdl-esm4", "ukesm1-0-ll", "mri-esm2-0"]}):
            assert not (await client.call_tool("region_map", args)).is_error
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "cciwr_qtot_yearly_45.75_4.75.png",
        "cciwr_qtot_yearly_45.75_4.75_gfdl+mri+ukesm.png",
        "cciwr_qtot_yearly_45.75_4.75_watergap.png",
        "cciwr_region_qtot_yearly_ssp585_2085_40_42_0_3.png",
        "cciwr_region_qtot_yearly_ssp585_2085_40_42_0_3_watergap_gfdl+mri+ukesm.png",
    ]
