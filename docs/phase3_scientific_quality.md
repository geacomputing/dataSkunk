# Scientific metadata quality

This audit compares the same 17,489 `(provider, dataset, variable)` identifiers in the archived Phase II catalogue and the consistent Phase III diagnostic checkpoint. Counts are variables, not individual claims. Full definitions, input hashes, machine-readable counts and provenance indicators are in `reports/phase3/diagnostic_quality/scientific_completeness.json` and `.csv`. Source claims are retained even when invalid or conflicting.

| Provider | Variables | Recognized unconditional CF names, before / after | Conditional CF candidates after | UDUNITS-parseable units, before / after | Scientific descriptions, before / after | Provider labels, before / after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CDS | 2,692 | 0 / 0 | 4 | 0 / 88 | 0 / 8 | 0 / 2,692 |
| ADS | 597 | 0 / 0 | 0 | 0 / 0 | 0 / 0 | 0 / 597 |
| CMEMS | 14,200 | 9,861 / 9,861 | 0 | 12,743 / 12,743 | 0 / 0 | 14,200 / 14,200 |

For Marine, 9,016 variables have at least one unit dimensionally convertible to a recognized CF canonical unit; this does not establish that the standard name or associated measurement is scientifically correct. A parseable unit can still be incompatible with a variable. For CDS, 107 variables have a nonempty unit claim, of which 88 are parseable. The four CDS CF candidates are explicitly conditional on source GRIB parameter interpretation and must not be counted as verified CF mappings.

The original independent experiment counted Marine `name` and `long_name` values as descriptions. This stricter audit calls those **labels**, so the zero scientific-description count is not evidence that the source has no useful text. The initial experiment's unit and CF counts also include different validity and conflict rules: its values are not interchangeable with these numbers. Empty strings and conflicting claims are not complete valid fields.

Marine variable records with timestamped source provenance increased from 896 to 4,442 at this checkpoint, reflecting additional exact-version provider metadata, not necessarily scientific-field improvement. Legacy cached metadata can legitimately lack original retrieval timestamps; they are not invented. Association scope, source checksums and derivation methods remain attached to claims when supplied by the source or extractor.

The checklist is not a dataset-wide completeness score and does not measure scientific data availability. See [the STAC audit](phase3_stac_compliance.md), [root causes](phase3_root_cause_register.md), and [semantic mapping assessment](phase3_variable_semantics.md).
