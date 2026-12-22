"""The MCP server: exposes the CCIWR tools over stdio.

point_projection and region_summary return the result twice: markdown text for
the model and the user, and the full JSON as structured content for hosts that
build their own tables or charts. point_chart and region_map return an image plus
the same markdown, and no structured content, because some clients then show the
model only the JSON.
"""

import base64
import os
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from cciwr_mcp import dataset as ds
from cciwr_mcp.chart import NothingToPlot, percentile_box_png
from cciwr_mcp.maps import consensus_map_png
from cciwr_mcp.point import QueryError, point_projection as compute_point, to_markdown
from cciwr_mcp.region import region_projection, to_markdown as region_markdown
from cciwr_mcp.store import DataAccessError

INSTRUCTIONS = """\
CCIWR is a multi-model ensemble of projected climate change impacts on water \
resources (groundwater recharge, runoff, evapotranspiration), worldwide on a 0.5° grid. \
Its value is the spread between models, so report it:
- Always give a range (P10 to P90, or P25 to P75) and model agreement alongside the \
median. Never present the median alone, and never call it "the projection".
- A member is one hydrological model driven by one climate model: each variable has \
15 members, 3 hydrological models x 5 climate models (which 3 depends on the variable: \
see dataset_info). Say "members" or "model combinations", never "15 models", which \
overstates their independence.
- Percentiles describe the ensemble spread, not probabilities. Say "most members", \
not "likely".
- Name scenarios with the scenario_label provided (e.g. "SSP5-8.5 (very high emissions)").
- Seasons are calendar months: JJA is summer in the Northern Hemisphere but winter in \
the Southern. Name them as season_description does, never assume northern seasons.
- If a tool reports that the data store could not be read, say so; do not answer from \
other sources as if they were CCIWR results.
- When insufficient_members is true, say that the data cannot support a statement \
there and why; do not compute statistics from the individual member values yourself.
- Comparing scenarios shows what lower emissions change; offer it when relevant.
- Mention the caveats that matter for the question (for example, runoff is not river \
discharge) and cite the source.
Give locations as decimal-degree coordinates; the tools use the nearest 0.5° grid cell.
For an area, use region_summary with a latitude/longitude box:
- Report the regional change with its range, and the share of land area with robust \
agreement. When sizeable shares show robust changes in opposite directions, say that \
the regional figure hides them.
- The regional change compares water totals, so the wettest parts of the box dominate it.
- A box is not a catchment: regional runoff is not river flow.
Use point_chart or region_map only when the user wants a figure; read numbers from \
their tables, not from the image.
Restricting members (ghms, gcms):
- Use the full ensemble, the default and the recommended choice, unless the user \
explicitly asks for specific models (e.g. "WaterGAP only", "only GFDL and UKESM").
- When you use a filter, say so in the answer, and say what uncertainty the subset \
leaves out: with one hydrological model, hydrological-model uncertainty; with one climate \
model, climate-model uncertainty. A subset's range is narrower because models are left \
out, never because the projection is more certain.
- If a requested model was dropped because it does not provide the variable, say so.
Call dataset_info first if you need the variables, periods, rules or limits."""

server = MCPServer(name="cciwr", instructions=INSTRUCTIONS)

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True)
# point_chart and region_map write a PNG file, overwriting the same name for the same query.
WRITES_FILE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True)

Lat = Annotated[float, Field(ge=-90, le=90, description="Latitude in decimal degrees (WGS84).")]
Lon = Annotated[float, Field(ge=-180, le=180, description="Longitude in decimal degrees (WGS84).")]
Variable = Annotated[
    Literal["qr", "qtot", "evap_total"],
    Field(description="qr: diffuse groundwater recharge; qtot: total runoff; evap_total: actual evapotranspiration."),
]
Season = Annotated[
    Literal["yearly", "DJF", "MAM", "JJA", "SON"],
    Field(
        description=(
            "Annual total, or 3 calendar months: DJF = December-February, MAM = March-May, "
            "JJA = June-August, SON = September-November. JJA is winter in the Southern Hemisphere."
        )
    ),
]
South = Annotated[float, Field(ge=-90, le=90, description="Southern edge of the box, decimal degrees.")]
North = Annotated[float, Field(ge=-90, le=90, description="Northern edge of the box, decimal degrees.")]
West = Annotated[float, Field(ge=-180, le=180, description="Western edge of the box, decimal degrees.")]
East = Annotated[float, Field(ge=-180, le=180, description="Eastern edge of the box, decimal degrees.")]
Threshold = Annotated[
    float | None,
    Field(
        description=(
            "Optional change in %, e.g. -20: also report where members project a change at or "
            "below it (negative) or at or above it (positive)."
        )
    ),
]
GhmName = Literal["cwatm", "jules-es-vn6p3", "miroc-integ-land", "watergap2-2e"]
GcmName = Literal["gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll"]
Ghms = Annotated[
    Annotated[list[GhmName], Field(min_length=1)] | None,
    Field(
        description=(
            "Optional: use only these hydrological models, when the user explicitly asks for them. "
            "Default: all (recommended). Models that do not provide the variable are dropped: "
            "jules-es-vn6p3 has no recharge (qr); cwatm has no qtot or evap_total."
        )
    ),
]
Gcms = Annotated[
    Annotated[list[GcmName], Field(min_length=1)] | None,
    Field(description="Optional: use only these climate models, when the user explicitly asks for them. Default: all (recommended)."),
]
Scenario = Annotated[
    Literal["ssp126", "ssp370", "ssp585"],
    Field(description="ssp126: low emissions; ssp370: high; ssp585: very high."),
]
Horizon = Annotated[
    Literal[2030, 2055, 2085],
    Field(description="Centre of the 30-year period: 2030 = 2016-2045, 2055 = 2041-2070, 2085 = 2071-2100."),
]


DEFAULT_OUTPUT_DIR = Path.home() / "cciwr-outputs"


def output_dir() -> Path:
    """Where charts and maps are saved: $CCIWR_OUTPUT_DIR, or ~/cciwr-outputs, a
    folder users can find (the system temp folder is hidden on macOS)."""
    path = Path(os.environ.get("CCIWR_OUTPUT_DIR") or DEFAULT_OUTPUT_DIR).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save(png: bytes, filename: str, what: str) -> str:
    """Save the PNG and say where. A failure to save (read-only folder, full disk,
    CCIWR_OUTPUT_DIR pointing at a file) must not lose the image already rendered:
    it is reported in the text instead."""
    try:
        path = output_dir() / filename
        path.write_bytes(png)
        return f"{what} saved to {path}"
    except OSError as exc:
        return f"{what} not saved to disk ({type(exc).__name__}: {exc}); the image is shown above."


# Errors whose message is written for the user: passed to the model as a ToolError.
# Anything else is a bug, and the SDK reports only "Error executing tool".
USER_FACING = (QueryError, DataAccessError)


def _query(lat: float, lon: float, variable: str, season: str, ghms=None, gcms=None) -> dict:
    try:
        return compute_point(lat, lon, variable, season, ghms=ghms, gcms=gcms)
    except USER_FACING as exc:
        raise ToolError(str(exc)) from exc


def _region(**kwargs) -> tuple[dict, dict]:
    try:
        return region_projection(**kwargs)
    except USER_FACING as exc:
        raise ToolError(str(exc)) from exc


def _members_suffix(variable: str, ghms, gcms) -> str:
    """File-name suffix of a member subset ('' for the full ensemble), so figures
    of different subsets do not overwrite each other."""
    return ds.member_subset(variable, ghms, gcms).file_suffix()


def _image(png: bytes) -> ImageContent:
    return ImageContent(type="image", data=base64.b64encode(png).decode(), mime_type="image/png")


@server.tool(title="CCIWR dataset information", annotations=READ_ONLY)
def dataset_info() -> CallToolResult:
    """Describe the CCIWR dataset: variables, scenarios, periods, seasons, models,
    units, the rules the tools apply (masking, minimum ensemble, agreement), its
    limitations and how to cite it. Reads no data."""
    info = ds.describe()
    return CallToolResult(content=[TextContent(type="text", text=ds.describe_markdown(info))], structured_content=info)


@server.tool(title="Projected change at a location", annotations=READ_ONLY)
def point_projection(
    lat: Lat, lon: Lon, variable: Variable, season: Season = "yearly", ghms: Ghms = None, gcms: Gcms = None,
) -> CallToolResult:
    """Projected change of a water-resource variable at the 0.5° grid cell nearest
    to a location, for every scenario (SSP1-2.6, SSP3-7.0, SSP5-8.5) and period
    (2016-2045, 2041-2070, 2071-2100).

    For each scenario and period: ensemble percentiles P10-P90 of the change in %
    vs 1985-2014, the number of valid members, and the share of members projecting
    a decrease or increase. Also returns the 1985-2014 baseline in mm, the caveats
    and the citation. Members with a near-zero baseline are excluded; when too few
    remain, no percentiles are given and insufficient_members is true.
    ghms / gcms restrict the ensemble to chosen models (default: all).
    """
    result = _query(lat, lon, variable, season, ghms, gcms)
    return CallToolResult(content=[TextContent(type="text", text=to_markdown(result))], structured_content=result)


@server.tool(title="Chart of projected change at a location", annotations=WRITES_FILE)
def point_chart(
    lat: Lat, lon: Lon, variable: Variable, season: Season = "yearly", ghms: Ghms = None, gcms: Gcms = None,
) -> CallToolResult:
    """Percentile-box chart of the projected change at a location: one box per
    scenario and period (light box P10-P90, dark box P25-P75, line median), labelled with
    the share of members agreeing on the direction of change.

    Returns the image, the path of the saved PNG file, and the same table as
    point_projection (use it for exact numbers). Use when the user asks for a
    figure; otherwise point_projection is enough. No chart is drawn when no
    scenario or period has enough valid members. ghms / gcms as in point_projection.
    """
    result = _query(lat, lon, variable, season, ghms, gcms)
    table = to_markdown(result)
    try:
        png = percentile_box_png(result)
    except NothingToPlot as exc:
        return CallToolResult(content=[TextContent(type="text", text=f"{exc}\n\n{table}")])

    cell = result["cell"]
    suffix = _members_suffix(variable, ghms, gcms)
    saved = _save(png, f"cciwr_{variable}_{season}_{cell['lat']}_{cell['lon']}{suffix}.png", "Chart")
    return CallToolResult(content=[_image(png), TextContent(type="text", text=f"{saved}\n\n{table}")])


@server.tool(title="Projected change over a region", annotations=READ_ONLY)
def region_summary(
    south: South, north: North, west: West, east: East, variable: Variable,
    season: Season = "yearly", threshold_percent: Threshold = None, ghms: Ghms = None, gcms: Gcms = None,
) -> CallToolResult:
    """Projected change over a latitude/longitude box, for every scenario and period.
    The box needs south < north and west < east, spans at most 50° of latitude and
    80° of longitude, and cannot cross the 180° meridian.

    For each scenario and period: the regional change (per member, area-weighted
    future total / baseline total - 1, then P10-P90 and agreement across members),
    and the share of the box's land area where at least 80% of members agree on a
    decrease, on an increase, on neither, or where cells have too few members.
    With threshold_percent (e.g. -20), also the share of land area where at least
    80% of members go beyond it. Returns no per-cell values: use region_map for the
    spatial pattern. ghms / gcms restrict the ensemble to chosen models (default: all).
    """
    result, _ = _region(
        south=south, north=north, west=west, east=east, variable=variable,
        season=season, threshold_percent=threshold_percent, ghms=ghms, gcms=gcms,
    )
    return CallToolResult(
        content=[TextContent(type="text", text=region_markdown(result))], structured_content=result
    )


@server.tool(title="Consensus map of a region", annotations=WRITES_FILE)
def region_map(
    south: South, north: North, west: West, east: East, variable: Variable,
    ssp: Scenario, horizon: Horizon, season: Season = "yearly", threshold_percent: Threshold = None,
    ghms: Ghms = None, gcms: Gcms = None,
) -> CallToolResult:
    """Map of one scenario and period over a latitude/longitude box: median change
    per 0.5° cell, hatched where fewer than 80% of members agree on the direction,
    grey where cells have too few members. With threshold_percent (e.g. -20), a
    second panel shows the share of members going beyond it. Same box rules as
    region_summary.

    Returns the image, the path of the saved PNG file, and the region_summary table
    for that scenario and period (use it for exact numbers). Use when the user asks
    for a map. ghms / gcms as in region_summary.
    """
    result, maps = _region(
        south=south, north=north, west=west, east=east, variable=variable,
        season=season, threshold_percent=threshold_percent, combos=[(ssp, horizon)], ghms=ghms, gcms=gcms,
    )
    png = consensus_map_png(result, maps)
    suffix = "" if threshold_percent is None else f"_t{threshold_percent:+g}"
    suffix += _members_suffix(variable, ghms, gcms)
    filename = f"cciwr_region_{variable}_{season}_{ssp}_{horizon}_{south:g}_{north:g}_{west:g}_{east:g}{suffix}.png"
    saved = _save(png, filename, "Map")
    return CallToolResult(
        content=[_image(png), TextContent(type="text", text=f"{saved}\n\n{region_markdown(result)}")]
    )


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
