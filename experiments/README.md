# Catalogue experiments

`search_metadata.py` is a standalone PostgreSQL metadata query. It does not import the application or contact providers. Set `PG_DSN` as described in the project README, then run:

```sh
python experiments/search_metadata.py
python experiments/search_metadata.py --strict
python experiments/search_metadata.py --variable thetao --resolution daily --bbox -10 30 10 45 --data-type model --provider cmems
```

Defaults search all providers for declared hourly SST (`sst`, `analysed_sst`, or `sea_surface_temperature`) within the Eastern Mediterranean, with model or satellite data types. Variables, data types and providers can be repeated to supply alternatives. `--limit` and `--offset` paginate results. The table shows evidence-backed source labels and declared product types, resolutions, dates and asset access methods; `?` means unknown. Times cover database query and result fetch, not connection setup or table rendering.

A `possible:` source label comes from the linked parent product; it is context, not a confirmed classification of the individual dataset. `--strict` excludes these candidates.

By default, records without a source classification are shown as **candidates**, not confirmed model or satellite matches. Use `--strict` to exclude them. Source labels are conservative derived classifications; consult `discovery.source_evidence` for the metadata field and text behind each label. Missing variable, time-resolution or geographic metadata is excluded. Bounding boxes are derived coverage, not exact footprints; disjoint temporal intervals can be unknown. The search uses exact variable identifiers or declared `standardName`, not semantic inference. Dataset names and access methods are read from the stored JSON metadata; no raw document or numerical data is returned.
