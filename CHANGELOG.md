# Changelog

All notable changes to cciwr-mcp are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/).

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

[0.1.2]: https://pypi.org/project/cciwr-mcp/0.1.2/
[0.1.1]: https://pypi.org/project/cciwr-mcp/0.1.1/
[0.1.0]: https://pypi.org/project/cciwr-mcp/0.1.0/
