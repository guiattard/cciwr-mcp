# Changelog

All notable changes to cciwr-mcp are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/).

## [0.2.0] - 2026-12-22

### Added
- Optional `ghms` and `gcms` parameters on `point_projection`, `point_chart`, `region_summary` and `region_map`, to restrict an analysis to chosen hydrological and climate models (for example "WaterGAP only", or "only GFDL and UKESM forcings"). The full ensemble remains the default.
  - Possible members, the minimum ensemble and `members_per_ghm` are computed from the subset.
  - A requested model that does not provide the variable is dropped and named, with the reason; a request that leaves no member is refused with an explanation.
  - With a single hydrological model chosen by the user, the 2-hydrological-model rule is waived, and the result says the spread covers climate-model uncertainty only. A single climate model gets the mirror caveat.
  - A subset needs at least 5 possible members for percentiles; below that, member values are listed.
  - Filtered results carry `members_filter`, state the subset in the markdown and in chart and map headers, and save figures under file names with a subset suffix.
- Server instructions: filter members only when the user explicitly asks for specific models, say so, and say what uncertainty the subset leaves out.
- `dataset_info` describes the member-filter rules.
- A regression test that compares full-ensemble results with reference outputs of 0.1.3.

### Unchanged
- Without `ghms` and `gcms`, results, markdown, file names and figures are identical to 0.1.3.

## [0.1.3] - 2026-12-22

Fix for the CCIWR store v1.1 (2026-12-22), in which CWatM runoff and evapotranspiration are withdrawn.

### Fixed
- CWatM no longer counts as a possible member of `qtot` and `evap_total`. ISIMIP flags its ISIMIP3b runoff and evapotranspiration outputs as not to be used ([caveat #34](https://data.isimip.org/caveats/34/)), and store v1.1 sets them to NaN. Version 0.1.2 still counted 20 possible members for these variables, so results showed "15/20 members", the minimum ensemble was 10 of 20 instead of 8 of 15, and too much land was reported as having too few members. The percentiles themselves were already computed from the right 15 members.
- Every variable now has 15 possible members (3 hydrological models × 5 climate models). `dataset_info`, the server instructions and the README say so.
- The exclusion is a rule in the code, not only NaN in the data, so 0.1.3 gives the same results on the earlier v1.0 store.

### Added
- A caveat on `qtot` and `evap_total` results stating that CWatM is excluded, with the ISIMIP reference.
- A network test that compares the excluded models with the `excluded_members` attribute of the store, to flag any future change at the source; network tests for Lyon runoff and evapotranspiration and for regional runoff and evapotranspiration.

## [0.1.2] - 2026-12-21

Metadata-only release: no change to the code or to the results.

### Added
- Project URLs on PyPI: source repository, issue tracker, the CCIWR dataset and the paper.
- PyPI keywords and classifiers.
- This changelog.

### Changed
- README rewritten for the public repository: install and run with `uvx cciwr-mcp`, development setup, no local paths.
- The project-scoped `.mcp.json` is now portable (`uv run cciwr-mcp` from the project root).

## [0.1.1] - 2026-12-21

### Changed
- The code is relicensed under the Apache License 2.0. Creative Commons does not recommend its licences for software, and an OSI-approved licence with a patent grant passes organisations' dependency checks.
- The CCIWR data the server reads remains under CC BY 4.0 and is cited in every result.

## [0.1.0] - 2026-12-21

First public release, under CC BY 4.0.

### Added
- MCP server over stdio with five tools: `dataset_info`, `point_projection`, `point_chart`, `region_summary` and `region_map`.
- Direct, anonymous reads of the public CCIWR Zarr store on Source Cooperative.
- The ensemble rules of Döll et al. (2026): masking of near-zero baselines, minimum ensemble size, P10 to P90 ranges and 80% sign agreement.
- Offline test suite on synthetic data, and network tests against the real store.

[0.2.0]: https://pypi.org/project/cciwr-mcp/0.2.0/
[0.1.3]: https://pypi.org/project/cciwr-mcp/0.1.3/
[0.1.2]: https://pypi.org/project/cciwr-mcp/0.1.2/
[0.1.1]: https://pypi.org/project/cciwr-mcp/0.1.1/
[0.1.0]: https://pypi.org/project/cciwr-mcp/0.1.0/
