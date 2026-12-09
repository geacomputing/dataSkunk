# Provider STAC compliance

The auditor validated the exact 2,024 cached inventory documents, without fetching scientific data. It used the applicable STAC core version and every declared extension in this inventory: CDS/ADS collections declare STAC 1.1; Marine items declare STAC 1.0 and Datacube v2.1. The schema bundle contains the PySTAC-distributed schemas and checksummed official missing STAC/PROJ schemas. A complete offline replay made zero requests and reproduced the same provider counts.

| Provider | Documents | Core valid | Core invalid | Declared Datacube valid |
| --- | ---: | ---: | ---: | ---: |
| CDS | 146 | 146 | 0 | Not declared |
| ADS | 16 | 16 | 0 | Not declared |
| CMEMS | 1,862 | 1,856 | 6 | 1,862 |

All six Marine core failures are type errors at `properties/platform`; inspection of a raw source example shows an array where the core schema expects a string. `reports/phase3/stac_compliance.jsonl` contains the six exact identifiers, per-document source checksum, applicable result and redacted error paths; `stac_compliance.json` contains the schema and inventory hashes. Schema-not-found and unresolvable reference conditions are `undetermined`, not invalid. No document is declared fully extension compliant where an extension was not declared or could not be checked.

STAC structural validation does not establish CF semantics, meaningful coordinates, complete variables, data access, or actual availability. The JSON schema accepts numeric geographic coordinates that can be physically impossible: the cached Marine catalogue includes an in-situ item with a latitude of 1,093.97 and other records with missing-value sentinels. An Arctic item with latitude `90.00000000000091` illustrates a distinct floating-point rounding case. Zero-area polygons such as a cached Black Sea index occur in the provider document itself; this does not establish whether another degenerate envelope is a legitimate point observation. See the [root-cause register](phase3_root_cause_register.md).

Reproduce from the repository root in `dataskunk`:

```sh
python -m dataskunk.explorer.audit.stac_compliance --fetch-schemas
python -m dataskunk.explorer.audit.stac_compliance --output reports/phase3/stac_offline
```
