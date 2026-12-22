# Design decisions

Why cciwr-mcp works the way it does. Each section states the decision, the reason for it, the alternatives that were rejected, and where it lives in the code and tests. The facts about the dataset quoted here were checked against the published store, not taken from its documentation.

Contents:

1. [Purpose and guiding principle](#1-purpose-and-guiding-principle)
2. [Architecture](#2-architecture)
3. [Reading the data](#3-reading-the-data)
4. [Ensemble rules](#4-ensemble-rules) (4.6: restricting to chosen members)
5. [Regions](#5-regions)
6. [Seasons](#6-seasons)
7. [What the tools return](#7-what-the-tools-return)
8. [Figures](#8-figures)
9. [Guiding the assistant](#9-guiding-the-assistant)
10. [Errors](#10-errors)
11. [Testing](#11-testing)
12. [Deliberately not done, and known limits](#12-deliberately-not-done-and-known-limits)

---

## 1. Purpose and guiding principle

**Decision.** The server answers questions about CCIWR by reporting ranges across ensemble members and how many members agree on the direction of change. It never reports a single number.

**Why.** CCIWR's value is its multi-model uncertainty. An assistant left to itself tends to quote the median as "the projection". That discards the one thing the dataset adds over a single model run, and can mislead a decision-maker.

**How it is enforced.** An instruction to the assistant is the weakest lever, so the principle is built into several layers, strongest first:

1. **The shape of the results.** No tool returns a median on its own: percentiles always come together with the member count and the agreement. When too few members remain, no percentiles are computed at all (section 4.3), so there is no number for the assistant to misuse.
2. **The tool descriptions and server instructions** say how to report ranges and agreement (section 9).
3. **Tests** check that the rules hold on data with known answers (section 11).

The assistant can still misreport a correct result. The planned behaviour test set (a fixed list of questions whose answers are checked) is the way to measure that.

## 2. Architecture

### 2.1 A local MCP server over stdio

**Decision.** A Python MCP server that the user's assistant starts as a local process, communicating over stdin/stdout.

**Why.**
- The data is public and read anonymously, so there are no credentials to protect and nothing to host.
- MCP is supported by several assistants (Claude Code, Claude Desktop, Antigravity and others), so one server serves all of them. It contains no client-specific code.
- A local process is the simplest thing to run, debug and explain.

**Rejected.**
- *A hosted remote server:* it would need hosting, monitoring and a cost model, for no gain while the user base is small. It remains an option for people who cannot install uv (see section 12).
- *Google Earth Engine as the data backend:* excluded by the project constraints, and unnecessary because the store can be read directly.
- *Letting the assistant write its own code against the store:* the masking, minimum-ensemble and aggregation rules would be re-implemented, possibly wrongly, in every conversation. The tools are the guarantee that the rules are applied.

### 2.2 Module boundaries

| Module | Role | Why separate |
|---|---|---|
| `dataset.py` | Constants, thresholds, labels, caveats, citation | Every statement about the dataset is in one reviewable place. A threshold is changed once. |
| `store.py` | The only module that does I/O | Everything else can be tested offline. Network errors are handled in one place. |
| `ensemble.py` | Pure statistics on (ghm, gcm, ...) arrays | The same rules apply to a cell, a map and a region. Testable with tiny hand-made arrays. |
| `point.py`, `region.py` | Validate input, call the store, build the result dict and the markdown | One function per tool, each with a `summarise_*` part that takes already-loaded arrays, for testing. |
| `chart.py`, `maps.py` | Render a result dict to PNG | Figures are drawn from the same dict as the table, so the image and the numbers cannot disagree. |
| `server.py` | MCP tool definitions, schemas, instructions, error translation | The only module that knows about MCP. |

### 2.3 Stack

- **Licence: Apache-2.0 for the code, CC BY 4.0 for the data.** Version 0.1.0 used CC BY 4.0 for the code too, to match the dataset. From 0.1.1 the code is under Apache-2.0: Creative Commons does not recommend its licences for software (they do not address patents or source code distribution), and an OSI-approved licence with a patent grant passes organisations' dependency checks. The dataset remains CC BY 4.0 and is cited in every result.
- **Python 3.12 with uv.** uv installs Python and the dependencies itself, which is what makes "clone and run" realistic for scientists.
- **MCP Python SDK 2.x (`MCPServer`).** Tool schemas come from the Python type hints: `Literal` types become enums, `Field(ge=..., le=...)` becomes ranges. The assistant therefore sees the allowed values, and invalid calls are rejected before the code runs.
- **xarray + zarr 3 + s3fs** to read the store, **numpy** for statistics, **matplotlib** for figures. No dask, no cartopy, no GIS stack: fewer dependencies to install and to justify.

## 3. Reading the data

### 3.1 Direct, lazy reads from the public Zarr store

**Decision.** The store is opened once per group (`RC`, `FUTUR`, `HISTO`) with consolidated metadata and `chunks=None`, and the handle is cached for the life of the process. A point query then reads only the chunks that contain that cell.

**Why.**
- Consolidated metadata opens a group in one request instead of one per array.
- `chunks=None` avoids dask: for small selections dask adds overhead and a scheduler, but brings no benefit.
- Caching makes the first call slow (several seconds, while the metadata is read) and later point calls 1 to 2 seconds.
- A failed open is not cached, so the next call retries.

### 3.2 Which group each tool reads

- **Points read `RC`**, the stored relative change, plus `HISTO` for the baseline and the masking.
- **Regions read `FUTUR` and `HISTO`**, absolute amounts in mm, because a regional change must be computed from totals (section 5.2), which cannot be done from per-cell percentages.
- `region_map` draws a single scenario and period, so it reads only that one. Reading all nine took 1.2 s instead of 0.4 s for a typical box.

### 3.3 Facts about the store, checked before writing code

| Fact | How it was checked | Consequence |
|---|---|---|
| `RC` is stored as a **fraction** (−0.2). | `RC = FUTUR / HISTO − 1` holds to 6 × 10⁻⁸. Since store v1.1 the group description also says "fraction". | Changes are multiplied by 100 before reporting. |
| Ocean cells are **NaN for `yearly` but 0.0 for the four seasons**. | In a sample strip, the 29,565 cells that are NaN in `yearly` are all 0 in `JJA`, and no land cell is NaN in `JJA`. | Seasonal reads are masked with the member's yearly baseline (finite means land). Without this, the sea counted as "land with no water": it pulled regional baselines down, inflated the "too few members" area, appeared on maps, and an ocean point was not rejected. This should also be fixed in the published store. |
| Latitude is **descending** (89.75 → −89.75). | Coordinate inspection. | Box selection uses `slice(north, south)`. Maps sort latitude before drawing. |
| Seasonal values are **season totals** (mm per season). | The four seasons add up to the yearly value (Lyon runoff: 323 vs 322 mm/yr). | Units are reported as "mm per season", and seasonal masking uses a seasonal threshold. |
| JULES-ES-VN6P3 provides **no recharge (`qr`)**. | Its `qr` values are all NaN (none of 10,000 cells sampled over Europe is finite). | `qr` has 15 possible members (section 4.1). |
| CWatM **runoff (`qtot`) and evapotranspiration (`evap_total`) must not be used**. | [ISIMIP caveat #34](https://data.isimip.org/caveats/34/): the ISIMIP3b CWatM outputs are duplicated or rotated across climate forcings, status "do_not_use". From store v1.1 (2026-12-22) these members are NaN, and each variable's `excluded_members` attribute lists them. CWatM `qr` is unaffected. | `qtot` and `evap_total` have 15 possible members (section 4.1). They are excluded by rule in `dataset.GHMS_WITHOUT_VARIABLE`, not only because they are NaN, so results are the same on the v1.0 store. A network test compares the rule with the store's `excluded_members`, so a change at the source (for example if ISIMIP fixes CWatM) shows up. |

`scripts/check_access.py` is the first of these checks, kept for reference.

### 3.4 Timeouts and retries

**Decision.** At most one s3fs attempt and two botocore attempts per request, with a 10 s connection timeout and a 15 s read timeout. A stalled read is abandoned after about 30 s, 50 s at the very worst.

**Why.** With the library defaults, the two retry layers multiply (5 s3fs attempts × several botocore attempts), and a stalled connection could block a tool for about ten minutes while the user waits. It is better to fail quickly with a clear message and let the user try again.

**Details.**
- s3fs takes no `retries` argument: it is a class attribute, so `store.py` sets it on the filesystem instance.
- botocore's `max_attempts` counts retries after the first attempt, so the configuration uses `total_max_attempts`, which means what it says.
- `test_store.py::test_storage_options_build_a_client` builds the real S3 client offline, so a wrong option fails in the offline tests rather than on the first real read.

## 4. Ensemble rules

### 4.1 What a member is

**Decision.** A member is one hydrological model (GHM) driven by one climate model (GCM). CCIWR has 4 GHMs and 5 GCMs, but each variable uses only 3 of the GHMs, so each has 3 × 5 = 15 possible members per scenario:

| Variable | GHMs | Not used, and why |
|---|---|---|
| `qr` | CWatM, MIROC-INTEG-LAND, WaterGAP2-2e | JULES-ES-VN6P3: simulates no recharge |
| `qtot`, `evap_total` | JULES-ES-VN6P3, MIROC-INTEG-LAND, WaterGAP2-2e | CWatM: ISIMIP caveat #34 (section 3.3) |

**Why it matters.** Members share models, so they are not 15 independent estimates. The assistant is told to say "members" or "model combinations", never "15 models". This line was added after a test conversation in which the assistant wrote "20 models" (before 0.1.3, runoff and evapotranspiration counted 20 members).

### 4.2 Masking near-zero baselines

**Decision.** At each cell, a member is excluded when its 1985-2014 baseline is below 5 mm/yr (yearly) or 1 mm per season. These are the thresholds of Döll et al. (2026).

**Why.** A relative change of a near-zero quantity is meaningless. Without the mask, relative changes in the Sahara reach factors of hundreds of thousands. The paper's thresholds are used, rather than new ones, so that results match the published dataset and the web application.

**Details.**
- The mask is applied per member, not per cell, because models disagree on how dry a cell is.
- The baseline reported to the user includes all members, even those below the threshold, with a count of how many fall below it. The absolute value stays meaningful and explains why members were excluded.

### 4.3 Minimum ensemble

**Decision.** Percentiles are computed only when at least half of the possible members remain (rounded up: 8 of 15) **and** they come from at least 2 hydrological models. Otherwise the result sets `insufficient_members: true`, gives a `reason`, and lists the individual member values instead of percentiles.

**Why.**
- *Half the members:* percentiles of a handful of values describe the handful, not the ensemble.
- *At least 2 GHMs:* the spread between hydrological models is often the largest part of the uncertainty. Five members from one GHM would look like a sizeable ensemble while hiding that structural uncertainty.
- *Member values instead of nothing:* the user can see what the data says and why no summary is given. The assistant is told not to compute statistics from those values itself.

**Rejected.** Computing percentiles anyway with a warning: the warning gets lost and the number survives.

### 4.4 Percentiles

**Decision.** P10, P25, P50, P75 and P90 over the valid members, with linear interpolation, computed within one scenario and period and never pooled across scenarios.

**Why.**
- P10 to P90 shows the spread without being set by a single outlier member.
- P25 to P75 gives the core.
- Pooling scenarios would mix a choice (emissions) with uncertainty (models).

The results say that percentiles describe the ensemble spread, not probabilities: the ensemble is small and not a random sample of possible futures. The assistant is told to say "most members", not "likely".

### 4.5 Agreement

**Decision.** A change is a "robust decrease" or "robust increase" when at least 80% of valid members agree on its sign. Otherwise it is "no robust direction". A member with exactly zero change counts as neither.

**Why.** This is the simple sign-agreement approach of the IPCC AR6 Atlas, which readers of climate reports know. The advanced AR6 approach also needs an estimate of internal variability, which CCIWR does not provide.

The shares of members projecting a decrease and an increase are always reported as well, so "70% decrease" is not reduced to "no robust direction".

### 4.6 Restricting the ensemble to chosen members

**Decision.** `point_projection`, `point_chart`, `region_summary` and `region_map` take optional `ghms` and `gcms` lists, so that a user can ask, for example, "using WaterGAP only" or "only GFDL and UKESM forcings". Without them (the default) the full ensemble is used and every result is exactly what 0.1.3 returned. The rules:

- **Possible members** are the requested GHMs that provide the variable × the requested GCMs. `n_possible`, the half-of-possible-members rule and `members_per_ghm` are computed from the subset. A request for every model is no filter.
- **A requested GHM that does not provide the variable is dropped**, and the result says why (JULES for `qr`; CWatM for `qtot` and `evap_total`, ISIMIP caveat #34). If nothing is left, the query is refused with that reason and the list of models that do provide the variable.
- **One GHM**: the 2-GHM rule (section 4.3) is waived only when the user explicitly restricted the query to one GHM, including when the others they named were dropped. Half of its members (3 of 5) are then enough for percentiles. The result is flagged `single_ghm` with the caveat "one hydrological model: the spread covers climate-model uncertainty only, not hydrological-model uncertainty". **One GCM** is flagged `single_gcm`, with the mirror caveat.
- **A range needs at least 5 possible members.** Smaller subsets (for example GFDL only: 3 members) get no percentiles: the individual member values are listed, as for `insufficient_members`.
- For subsets of two or more GHMs, every existing rule applies, relative to the subset.

**Transparency.** A filtered result carries `members_filter` (models used, models dropped and why, `n_possible`, the two flags, and a one-line label), states the label under the markdown title and in chart and map headers, puts the subset caveats first, and adds a short suffix to the PNG file name (`_watergap`, `_gfdl+ukesm`, `_watergap_gfdl+ukesm`) so that figures of different subsets do not overwrite each other. Without a filter none of this appears, so default results, markdown, file names and figures are unchanged (figures byte for byte).

**Why.**
- Users ask about specific models: to compare with a study that used one model, or to see what one model chain says. Without the parameter, the assistant would have to compute statistics from member values itself, which the instructions forbid because the rules would be skipped.
- The full ensemble stays the default and the recommended choice; the instructions tell the assistant to filter only when asked, to say so, and to say what the subset leaves out. A subset's range is narrower because models are left out, not because the projection is more certain: the caveat says so.
- The 2-GHM rule protects users from a sizeable-looking ensemble that hides hydrological-model uncertainty. When the user chose one GHM, that uncertainty is left out knowingly, so the rule is waived and the caveat says what is missing.

**Where.** `dataset.member_subset` works out the subset (pure); `point.select_members` refuses invalid ones; `store.py` selects the members after the read; `ensemble.py` counts possible members from the arrays it receives and takes the minimum number of GHMs as an argument, so it stays pure.

**Rejected.**
- *Selecting members before the read to save I/O:* every chunk holds all 20 members, so there is nothing to save.
- *An "exclude" list next to the "include" list:* one form is enough; the assistant turns "without WaterGAP" into the list of the others.
- *Waiving the 2-GHM rule for any small subset:* it would silently hide hydrological-model uncertainty whenever masking leaves one GHM in a subset of several.
- *Percentiles of 1 to 4 values:* a "P10 to P90" of one member is that member.

## 5. Regions

### 5.1 Boxes, not polygons

**Decision.** A region is a latitude/longitude box of at most 50° × 80°, with south < north and west < east, and not crossing the 180° meridian. The cells included are those whose centre lies in the box.

**Why.**
- A box is easy for an assistant to produce from a place name and easy to validate.
- The size limit (about Europe) exists because a single figure over a larger area averages out opposite climate signals.
- Polygons and catchments would need a geometry library and boundary data, for an accuracy that 0.5° cells do not have anyway.

A small tolerance (10⁻⁹°) accepts boxes of exactly 50° or 80° with decimal edges, which floating-point subtraction would otherwise reject.

### 5.2 Regional change from totals, per member

**Decision.** For each member: regional change = (area-weighted future total over the box) / (area-weighted baseline total) − 1. The percentiles and agreement are then computed across these per-member regional changes. Cell area is proportional to cos(latitude).

**Why.**
- *Totals, not an average of cell percentages:* a cell going from 1 mm to 3 mm (+200%) would weigh as much as one going from 500 mm to 400 mm (−20%). The ratio of totals is the change in the water the region actually produces.
- *Per member first, then across members:* each member's regional value is physically consistent (one model chain over the whole box). Taking a median per cell and then aggregating would combine different members in different cells.
- *cos(latitude):* a 0.5° cell at 60° covers half the area of one at the equator.

**Consequence, stated to the user.** The wettest parts of the box dominate the regional figure. In a test over Chile, the regional figure was dominated by the wet south. The caveat says so, and the area shares (5.3) show it.

The masking and minimum-ensemble rules apply to each member's regional mean baseline, as they do to a cell.

### 5.3 Area shares, to show what the regional figure hides

**Decision.** Alongside the regional change, report the share of the box's land area where at least 80% of members agree on a decrease, on an increase, on neither, or where cells have too few members. The shares are weighted by cell area.

**Why.** A regional median can be close to zero because the box contains large opposite changes. In a test over Europe, large parts of the box changed in opposite directions, which the regional median alone did not show. The instructions tell the assistant to say so when sizeable shares point in opposite directions.

### 5.4 Thresholds

**Decision.** With an optional `threshold_percent` (for example −20), the region results also give:
- the share of land area where at least 80% of members project a change at or beyond the threshold (and at least 50%, as "majority"),
- the share of members whose regional change goes beyond it.

A change equal to the threshold counts, with a tolerance of 0.001 percentage points.

**Why.**
- Practitioners often ask questions in the form "where could recharge fall by more than 20%?" rather than "what is the median change".
- The tolerance is there because values stored as float32 turn an exact −20% into −19.999998%, and floating-point arithmetic does the same to regional totals.

## 6. Seasons

**Decision.** Seasons are calendar months (DJF, MAM, JJA, SON). Each result names the season for its location, in `season_description`: "June-August (winter here)" in the south, "in the tropics: not a temperate summer or winter" between the tropics, or both hemispheres for a box that spans them.

**Why.** In test conversations, the assistant called JJA "summer" for a southern-hemisphere location. Naming the season in the result is more reliable than an instruction alone.

## 7. What the tools return

### 7.1 Text and JSON

**Decision.** `point_projection`, `region_summary` and `dataset_info` return a markdown table (text) plus the full result as JSON (`structured_content`).

**Why.** The markdown is what the assistant reads and can quote. The JSON is for clients that build their own tables or charts. Every result also carries its method, caveats and citation, so a result copied out of the conversation still explains itself.

### 7.2 Images come with the table, not with JSON

**Decision.** `point_chart` and `region_map` return the PNG and the same markdown table, but no `structured_content`.

**Why.**
- When a result has both, Claude Code shows the model the JSON instead of the text and image.
- The table is included so that the assistant reads exact numbers from it rather than estimating them from pixels. The instructions say so.

### 7.3 Saved files

**Decision.** Figures are also saved as PNG files in `~/cciwr-outputs` (or `$CCIWR_OUTPUT_DIR`). The path is absolute, and the file name is built from the query, so the same query overwrites the same file. A member subset adds a suffix (section 4.6), so figures of different subsets do not overwrite each other.

**Why.**
- Users want to reuse figures.
- The system temporary folder is hidden on macOS.
- If saving fails, the image and the table are still returned, with a note: a full disk should not lose a figure that was already drawn.

## 8. Figures

### 8.1 Percentile-box chart (`point_chart`)

For each scenario and period:
- a light box for P10 to P90 and a dark box for P25 to P75,
- a line for the median, with a white outline so it stays visible on the dark box,
- above the plot, the share of members agreeing on the direction, in bold when robust.

**Choices.**
- **Boxes, not whiskers.** Each range is drawn as a filled area that reads at a glance, as in the CCIWR web application.
- **A fixed y axis from −100% to +100%.** Charts for different places and variables can be compared directly, and a large spread cannot visually shrink a small one. Values beyond the axis are listed as text at the edge (for example "P90 +306%"), all five percentiles included when the whole box is off the scale.
- **Scenario colours** follow the IPCC AR6 convention (blue, orange, red), adjusted to pass colour-vision-deficiency and contrast checks.
- **No chart** when no scenario has enough members: an empty chart would suggest a result. The text and table are returned instead.

### 8.2 Consensus map (`region_map`)

**Panel 1** shows the median change per cell in 7 classes. The ColorBrewer BrBG palette (brown for drier, teal for wetter) has a neutral middle class from −10% to +10%. On top:
- cells where fewer than 80% of members agree on the direction are hatched,
- cells with too few members are grey.

With a threshold, **panel 2** shows the share of members beyond it, in 5 classes, as in the CCIWR web application.

**Choices.**
- **Hatching drawn cell by cell**, as short line segments, follows the grid exactly and joins into continuous diagonals across neighbouring cells.
- **The coastline is drawn from the dataset's own land mask**, as a staircase along the cell edges. This avoids cartopy and its map data. It also shows exactly which cells are in the data, rather than a coastline the data does not follow.
- **Distances are equal at the box's mid-latitude.** Narrow strips (for example 50° × 0.5°) would then be a hairline, so the displayed height/width ratio is clamped between 1/8 and 5. A footnote says when a map is stretched, and by how much.
- **The layout adapts** to the box: panels are stacked for wide boxes and placed side by side otherwise; the colour bar is vertical for tall boxes; titles wrap; tick spacing follows the panel size. Eight awkward cases (narrow strips, Chile, boxes spanning both hemispheres) were rendered and inspected.

### 8.3 Rendering

Matplotlib's object API (`Figure`, never `pyplot`) is used throughout. pyplot keeps global state, and the MCP SDK runs tools in worker threads.

## 9. Guiding the assistant

### 9.1 Server instructions

The server sends instructions that the client gives to the model. Each line responds to a risk, most of them observed in test conversations:

| Instruction | Reason |
|---|---|
| Give a range and agreement with the median; never present the median alone or call it "the projection" | The guiding principle |
| Say "members", never "15 models" | Observed: "20 models" (when there were 20 members) overstates independence |
| Say "most members", not "likely" | Percentiles are not probabilities |
| Use `scenario_label` | Observed: improvised scenario names |
| Name seasons as `season_description` does | Observed: southern winter called summer |
| If the store cannot be read, say so; do not answer from other sources | Avoid a confident answer without data |
| When `insufficient_members` is true, do not compute statistics yourself | The raw member values are there to inform, not to be summarised |
| For regions: report opposite changes, the dominance of wet areas, a box is not a catchment | Section 5 |
| Read numbers from the tables, not from the images | Section 7.2 |
| Filter members only when the user asks for specific models; then say so, and say what uncertainty the subset leaves out | Section 4.6: a subset's narrower range is not lower uncertainty |

In a test conversation, a question about the Rhône at Lyon checked the "runoff is not river discharge" caveat: the assistant explained that runoff generated in the cell is not the river's flow.

### 9.2 Tool schemas and annotations

- Enumerations (variables, seasons, scenarios, periods) and coordinate ranges are in the schemas, so invalid calls fail before any code runs.
- The descriptions state the box rules and when to use each tool (a figure only when the user wants one).
- `dataset_info`, `point_projection` and `region_summary` are annotated read-only. The two figure tools are annotated as writing a file, non-destructively.

### 9.3 Caveats

Each result carries the caveats that apply to it:
- the general ones (percentiles are not probabilities; climate impacts only, with human water use held at 2015 levels; 30-year means on 0.5° cells; the near-term window 2016-2045 includes recent years that are simulated, not observed),
- the variable-specific ones (diffuse recharge only and no JULES for `qr`; runoff is not river discharge for `qtot`; CWatM excluded for `qtot` and `evap_total`),
- for regions, the region caveats.

The instructions ask the assistant to mention the ones that matter for the question, rather than reciting all of them.

## 10. Errors

**Decision.** Three kinds of failure, handled differently:

| Kind | Example | What the user sees |
|---|---|---|
| Invalid or unanswerable query (`QueryError`) | Box too large, ocean point, threshold of 0 | A specific message, passed to the assistant as a tool error |
| The store could not be read (`DataAccessError`) | Network down, timeout | "Could not read the CCIWR data store (…). No result was computed." |
| A bug (anything else, including `TypeError` or `AttributeError` raised while reading) | A programming mistake | The SDK's generic tool error; the details go to the server log |

**Why.**
- The first two kinds have messages written for the user, so the assistant can explain the problem instead of guessing.
- Bugs are deliberately not disguised as "store unreachable": that would send the user to check their connection for a problem in the code. This distinction caught a real configuration error during the review.

## 11. Testing

- **Offline tests** (`uv run pytest`, about 160 tests, a few seconds) use small synthetic arrays with known answers. Examples: a regional change of totals versus an average of percentages, latitude weighting, opposite changes in one box, the masking and minimum-ensemble boundaries, JULES never counting for recharge, CWatM never counting for runoff or evapotranspiration, a change exactly at a threshold.
- **Member subsets** (`test_members.py`): one test per rule of section 4.6, the echo in results, markdown, figures and file names.
- **Regression against 0.1.3** (`test_golden.py`): `tests/golden/v0.1.3.json` holds the results, markdown and map arrays that the code of tag v0.1.3 produced on varied synthetic data (`tests/golden_cases.py`). Without a filter, later versions must reproduce them exactly. Do not regenerate the file to make the test pass.
- **A fake store** (`test_store.py`) has the real layout and the real seasonal-ocean quirk. It is used to test `store.py` itself: the land mask, single-combination reads, and the error classification.
- **Server tests** connect an MCP client in-process and check what a client sees: schemas, instructions, text versus JSON versus image, error messages, file saving and its failure. One test launches the real stdio process, to check that nothing but MCP messages goes to stdout.
- **Network tests** (`uv run pytest -m network`) read the real store, so that a change in the data or in a library shows up. Lyon recharge, SSP5-8.5, 2071-2100: median −29.8%, 15 of 15 members, robust decrease. Lyon runoff (yearly and JJA) and evapotranspiration, Morocco runoff and evapotranspiration, and Iberian summer runoff, same scenario and period, all with 15 of 15 members (Morocco runoff: regional median −45.9%). Another network test checks that the members the store marks as excluded are those the code excludes. WaterGAP only, Lyon runoff: 5 possible members, flagged as one hydrological model.
- **Figures** are checked by rendering awkward cases and looking at them. A test can only check that a PNG is produced, not that it is readable.

## 12. Deliberately not done, and known limits

| Item | Status |
|---|---|
| Uncertainty breakdown (how much of the spread comes from hydrological versus climate models) | Planned as a fourth tool; postponed. |
| Glacier caveat for runoff in glaciated basins | Postponed by decision. |
| Catchments or polygons instead of boxes | Not planned: see section 5.1. |
| Distribution to people who cannot install uv | Open. The options are a hosted remote server, or a packaged plugin for Claude Code or Antigravity. |
| Antigravity | Not tested yet; the server has no client-specific code. |
| `.mcp.json` | Portable since 0.1.2: runs `uv run cciwr-mcp` from the project root. Users who do not clone the repository install with `uvx cciwr-mcp` (see the README). |
| Map class boundaries | A value exactly on a boundary (for example exactly −10%) can fall in a different class on the positive and negative sides. This is rare with real data and invisible on the map. |
| Regional baseline | Computed slightly differently for the masking (cells where the member has both a future and a baseline value) and for the reported baseline (all cells with a baseline). Identical on real data: the store has no cell with only one of the two (checked over Morocco). |
| File names | Box edges in file names are rounded to about 6 significant digits, so two boxes that differ only beyond that would share a file name. |
| Seasonal ocean values in the published store | Worked around here (section 3.3); worth fixing at the source. |
