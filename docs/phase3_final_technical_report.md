# Phase III: scientific reliability report

## Scope and reproducibility

This work preserves source values, conflicts and provenance; it does not download scientific numerical data. The baseline uses archived implementation `fcc83af` and its 2,024-dataset Phase II catalogue, SHA-256 `0ddf6dff213788d48703e1e1064fc94a10753d7f4206e3999bfc38dcfc9f9f84`. Both independent experiments were read and rerun from immutable archived code, with only the input path changed; source and replay hashes are under `.cache/phase3/replay/`. The comparable Phase III diagnostic checkpoint uses implementation `010d4d0` and a consistent SQLite backup of the live durable queue. Its consolidated catalogue has SHA-256 `f3c2a66b3691cced621d06ce9363fc41c06992f34f85932b00208e2b91b030ee`; its manifest contains source checksums and zero enrichment requests. Logs are `reports/phase3/full_diagnostics_before.txt`, `completeness_before.txt`, `full_diagnostics_final.txt`, and `completeness_final.txt`. Replay script hashes are in `.cache/phase3/final_replay/manifest.json`.

The full diagnostic derives its list of classification queries from the catalogue. It ran 90 queries on the baseline and the list can differ on the new catalogue; compare named common queries rather than claiming that the totals are identical. Its result labels describe evidence, not actual observed data. The separate scientific completeness audit uses the exact intersection of dataset and variable IDs and explicit definitions: [scientific quality](phase3_scientific_quality.md).

## Principal changes

* Raw STAC schema validation covers all 2,024 cached documents and declared extensions with checksum-pinned schema inputs. Six Marine core failures are reported without rewriting source metadata. Structural STAC compliance does not establish scientific validity. See [provider STAC compliance](phase3_stac_compliance.md).
* Request-form labels are recovered for CDS and ADS. Documented parameter aliases, units and descriptions are scoped to three ERA5 collections using official documentation and parameter metadata. They are not global synonyms; related physical quantities and statistical derivatives remain distinct. See [semantic assessment](phase3_variable_semantics.md).
* ERA5 hourly SST and selected pressure-level requests can now yield **possible** matches from explicit, conditional documentation and compatible request constraints. A possible result does not verify an individual timestamp or level. Conflicting coverage claims and Zarr coordinate attributes are preserved separately.
* `Query` rejects unknown vertical kinds, invalid ranges, and dimensionally incompatible coordinate units. Near-pole sub-nanodegree rounding is recorded as a derivation; ambiguous longitude, invalid latitude, degenerate geometry and vertical datum cases remain unknown. Source-only model or in-situ inputs no longer imply the distributed product is a model or measurement.
* Unit and licence equivalence are conservative; source originals are retained. The [root-cause register](phase3_root_cause_register.md) distinguishes known source defects, extraction and interpretation defects, and unresolved ambiguity.

## Independent scientific reference

The frozen 60-dataset/50-query, 3,000-case source oracle remains unchanged. It has five source-supported confirmations, 145 possible, 103 incompatible and 2,747 unknown expectations. On the current implementation there are five supported confirmed results, 198 possible results (53 not established by the oracle), 103 exclusions and 2,694 unknown results. No confirmed result or exclusion contradicts that oracle. Five confirmations are too few to substantiate population-wide precision, and source-supported possibilities do not establish data availability.

A separate source-only builder joins the official ERA5 parameter table to cached forms and freezes 101 identity cases across three collections. The archived Phase II implementation confirmed 0/101 and the Phase III checkpoint confirms 101/101. A second source-only corpus contains 86 Marine CF-name cases across 21 datasets; both implementations confirm 86/86. Nine explicitly selected source-supported multidimensional cases across ERA5, CERRA, CAMS and Marine progress from five possible and four unknown to nine possible. These are selected positive cases and not a random or expert-reviewed sample. They cannot establish overall precision, all physically equivalent terms, or verified availability. Fixture and source checksums, evaluation details, and stable denominators are in `tests/fixtures/phase3_*` and `reports/phase3/reference_*`.

## Unresolved limitations and next work

* Scientific units, descriptions and CF names remain mostly absent for CDS and ADS; official parameter evidence is useful only where dataset and request-variable identity can be established. Source labels are not descriptions.
* The current positive reference corpus is narrow and largely machine-checked against source claims. Independent domain-expert adjudication, broader negative and multidimensional controls, and source-evidence coverage for observations and less regular grids remain necessary.
* Native coordinates frequently lack independently accessible headers or enough datum, axis, variable-binding or level information. In-situ Zarr metadata probes did not resolve all cases. Never equate negative elevation with depth without source evidence.
* Request forms express possible combinations; they cannot prove native resolution, actual timesteps, data availability, or completeness of a product. Metadata catalogue retirement, service reachability and observed data availability are separate states.
* Unknown and conflicting coverage, uncertain temporal semantics, projections, degenerate geometries, variable-specific sampling and blended product classification remain important causes of unknown results. Provider records and old claims remain available for review.
* Exact-version Marine identity mismatches remain pending, without silently replacing them with newer products. The progressive queue and cached metadata persist for later continuation; do not describe the remaining queue as completed.

No PostgreSQL/PostGIS, NCAR, downloader, web interface or scientific-data download was added.
