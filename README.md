# cciwr-mcp

An MCP server that lets an AI assistant answer questions about projected climate-change impacts on water resources from the **CCIWR** dataset, in plain language and with the uncertainty kept in view.

CCIWR (Climate Change Impact on Water Resources) is a multi-model ensemble: 4 global hydrological models driven by 5 climate models under 3 emission scenarios (ISIMIP3b). It is published as a Zarr store on [Source Cooperative](https://source.coop/earthblox/cciwr) and described in Döll et al. (2026), [doi:10.5194/gc-9-473-2026](https://doi.org/10.5194/gc-9-473-2026).

**Guiding principle.** The dataset's value is its multi-model uncertainty. The tools never return a single number: every answer carries a range across ensemble members and the share of members that agree on the direction of change, or an explicit statement that too few members remain to say anything.

## What you can ask

Typical questions, once the server is connected to an assistant:

- "How will groundwater recharge change near Lyon by the end of the century?"
- "Will summer runoff decrease around Casablanca under a high-emission scenario?"
- "Over Morocco, where do most models agree that runoff falls by more than 20%?"
- "Show me a chart of evapotranspiration change at 12.5°N, 1.5°W."
- "Using WaterGAP only, how does runoff change near Lyon?"

The assistant picks the tool, gives coordinates, and reports the answer with its range, agreement and caveats.

## Tools

| Tool | What it returns |
|---|---|
| `dataset_info` | Variables, scenarios, periods, seasons, models, the rules the tools apply, caveats and citation. Reads no data. |
| `point_projection` | Change at the 0.5° cell nearest a location, for 3 scenarios × 3 periods: percentiles P10 to P90, valid members, and the share of members projecting a decrease or increase. Also the 1985-2014 baseline in mm. |
| `point_chart` | The same result as a percentile-box chart (PNG), plus the table. |
| `region_summary` | Change over a latitude/longitude box (up to 50° × 80°), for every scenario and period. The regional change is computed per member from area-weighted totals. Also the share of land area where members robustly agree on a decrease, on an increase, or on neither, and optionally the share where they go beyond a threshold such as −20%. |
| `region_map` | A map of one scenario and period over a box: median change per cell, hatched where members disagree on the direction, grey where too few members remain. With a threshold, a second panel shows the share of members beyond it. Returns the PNG and the table. |

Variables: `qr` (diffuse groundwater recharge), `qtot` (total runoff), `evap_total` (actual evapotranspiration). Each has 15 members: 3 hydrological models × 5 climate models. JULES-ES-VN6P3 provides no recharge, and CWatM runoff and evapotranspiration are excluded because ISIMIP flags them as not to be used ([caveat #34](https://data.isimip.org/caveats/34/)).
Seasons: `yearly`, or calendar months `DJF`, `MAM`, `JJA`, `SON`.
Periods: 2016-2045, 2041-2070 and 2071-2100, each compared with 1985-2014.

**Restricting to chosen models.** The four analysis tools accept optional `ghms` (hydrological models) and `gcms` (climate models) lists, for questions such as "WaterGAP only" or "only GFDL and UKESM forcings". The full ensemble remains the default and the recommended choice. A filtered result says which members it used, drops (and names) models that do not provide the variable, and states what uncertainty the subset leaves out: with one hydrological model, the spread covers climate-model uncertainty only. A subset needs at least 5 possible members for a range.

Every result states the rules it applied (masking of near-zero baselines, minimum ensemble size, the 80% agreement threshold). The rules and the reasons behind them are explained in [docs/design-decisions.md](https://github.com/guiattard/cciwr-mcp/blob/main/docs/design-decisions.md).

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python and the dependencies itself.
- An internet connection. Data is read on demand from the public store; there is nothing to download in advance, and no account or key is needed.

## Install and run

The server is published on PyPI as [`cciwr-mcp`](https://pypi.org/project/cciwr-mcp/). With uv installed, one command fetches and starts it:

```sh
uvx cciwr-mcp   # waits for an MCP client on stdin; stop with Ctrl-C
```

You normally do not run it yourself: your assistant starts it. `uvx` caches the package; to pick up a new release, use `uvx cciwr-mcp@latest` once.

### Claude Code

To make the server available in every Claude Code session:

```sh
claude mcp add --scope user cciwr -- uvx cciwr-mcp
```

Without `--scope user`, it is registered only for the folder where the command is run.

If you work from a clone of this repository, the project-scoped [.mcp.json](https://github.com/guiattard/cciwr-mcp/blob/main/.mcp.json) registers the server from your local checkout (`uv run cciwr-mcp`) for Claude Code sessions started in the repository folder. Claude Code asks you to approve it the first time.

### Antigravity

An Antigravity plugin uses this server.
<!-- TODO: link to the Antigravity plugin once it is published. -->

### Other MCP clients

The server is a standard MCP server over stdio, with no client-specific code. Most clients accept a configuration of this form:

```json
{
  "mcpServers": {
    "cciwr": {
      "command": "uvx",
      "args": ["cciwr-mcp"]
    }
  }
}
```

Desktop apps do not always see your shell's `PATH`. If the client reports that `uvx` cannot be found, give its full path, as printed by `which uvx`.

## Where figures are saved

`point_chart` and `region_map` show the image in the conversation and also save it as a PNG:

- by default in `~/cciwr-outputs`,
- or in the folder named by the environment variable `CCIWR_OUTPUT_DIR`.

If the file cannot be written, the image and the table are still returned, with a note.

## Speed

The first call of a session takes several seconds, because it reads the store's metadata. After that, a point query takes 1 to 2 seconds. A region query depends on the size of the box. A request that stalls is abandoned after about 30 seconds with a clear message; the tools never fall back to an answer without data.

## Development

```sh
git clone https://github.com/guiattard/cciwr-mcp.git
cd cciwr-mcp
uv sync                  # creates .venv with the package and the dev dependencies
uv run pytest            # offline tests, synthetic data with known answers (a few seconds)
uv run pytest -m network # also reads the real store: Lyon recharge, Morocco runoff
uv run cciwr-mcp         # runs the server from your checkout
```

Layout:

```
src/cciwr_mcp/
  dataset.py   facts and rules in one place: coordinates, thresholds, labels, caveats, citation
  store.py     the only module that reads data (Zarr on S3), and its error handling
  ensemble.py  pure statistics: masking, minimum ensemble, percentiles, agreement
  point.py     point_projection: result dict and markdown table
  region.py    region_summary: box validation, regional totals, area shares
  chart.py     percentile-box chart (matplotlib)
  maps.py      consensus map (matplotlib, coastline from the dataset's own land mask)
  server.py    the MCP layer: tool definitions, instructions to the assistant, errors
scripts/check_access.py   first check of data access and units, kept for reference
tests/                    one test file per module; test_store.py uses a fake store
docs/design-decisions.md  why the server works the way it does
docs/memo.md              how a question becomes an answer, for non-specialists
```

## Data and citation

If you use results obtained with this server, cite the dataset and its source:

> Döll, P., Attard, G., Kneier, F., and Müller, L.: Supporting climate change adaptation worldwide: a web application for exploring uncertain future changes in water resources, Geosci. Commun., 9, 473-488, 2026, https://doi.org/10.5194/gc-9-473-2026.
> Data: CCIWR, Earth Blox, https://source.coop/earthblox/cciwr (CC BY 4.0), derived from ISIMIP3b (https://doi.org/10.48364/ISIMIP.230418.3).

The data is licensed CC BY 4.0.

## Author and licence

cciwr-mcp is written by Guillaume Attard. Copyright (c) 2026 Guillaume Attard.

The code is licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0): see [LICENSE](https://github.com/guiattard/cciwr-mcp/blob/main/LICENSE). The CCIWR data it reads keeps its own licence, CC BY 4.0, so cite the dataset as shown above when you use its results.

Versions up to 0.1.0 were released under CC BY 4.0; from 0.1.1 the code is under Apache-2.0. See the [changelog](https://github.com/guiattard/cciwr-mcp/blob/main/CHANGELOG.md).
