"""Normalize the complete previously inventoried catalogue with scoped claims."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd

from dataskunk.core.models.metadata import CatalogueStatus, Claim, Dataset, MetadataStatus, Provenance, ServiceMetadataStatus
from dataskunk.explorer.enrichment.base import MetadataCache, digest
from dataskunk.explorer.enrichment.pilot import CF_TABLE, cf_check, load_cf, scalar_conflict, variable_conflict
from dataskunk.explorer.harvesting.catalogue_harvest import atomic_json, previous
from dataskunk.explorer.normalization.common import normalize
from dataskunk.explorer.providers.api_base import ApiCache
from dataskunk.explorer.providers.credentials import load


def run(baseline, audit_path, inventory_path, harvest_dir, stac_cache, api_cache):
    inventory_bytes = inventory_path.read_bytes()
    inventory = json.loads(inventory_bytes)
    inventory_checksum = digest(inventory_bytes)
    datasets = json.loads(baseline.read_bytes())["datasets"]
    audit = pd.read_parquet(audit_path)
    grouped = {(provider, identifier): group.to_dict("records") for (provider, identifier), group in audit.groupby(["provider", "dataset_id"], sort=False)}
    harvested = {provider: previous(harvest_dir / f"{provider}.jsonl") for provider in ("cds", "ads", "cmems")}
    listed = {p: {r["identifier"] for r in info["current"]} for p, info in inventory["providers"].items()}
    marine_path = Path("reports/explorer_core/marine_verification.jsonl")
    marine = {}
    if marine_path.is_file():
        with marine_path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line); marine[row["dataset_id"]] = row
    cf_cache = MetadataCache(Path(".cache/enrichment"), stac_cache, offline=True)
    cf_table = load_cf(cf_cache)
    cf_checksum = cf_cache.sources.get(CF_TABLE, {}).get("sha256")
    cache = {}
    for provider in ("cds", "ads"):
        try: credentials = load(provider)
        except ValueError: credentials = None
        if credentials:
            cache[provider] = ApiCache(api_cache, secrets=(credentials.key,))
    states, errors = Counter(), []
    output = harvest_dir / "normalized_catalogue.jsonl"
    temporary = output.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for item in datasets:
            provider, identifier, url = item["service"], item["identifier"], item["source_url"]
            path = stac_cache / (digest(url.encode()) + ".json")
            try:
                raw = path.read_bytes(); document = json.loads(raw)
                if not isinstance(document, dict) or document.get("id") != identifier: raise ValueError("source identity mismatch")
                baseline_rows = {r["field"]: r for r in grouped[(provider, identifier)]}
                sources = {url: {"sha256": digest(raw), "retrieved_at": None}}
                for link in document.get("links", []):
                    if not isinstance(link, dict) or not link.get("href"): continue
                    target = urljoin(url, link["href"])
                    cache_path = stac_cache / (digest(target.encode()) + ".json")
                    if cache_path.is_file(): sources[target] = {"sha256": digest(cache_path.read_bytes()), "retrieved_at": None}
                result = harvested[provider].get(identifier, {})
                api_record = cache[provider].get(provider, identifier, offline=True) if provider in cache else None
                retrieved_at = api_record.get("retrieved_at") if api_record else None
                claims = result.get("claims", [])
                for claim in claims:
                    claim["retrieval_timestamp"] = retrieved_at
                    claim["conflict_detail"] = variable_conflict(claim, (document.get("properties") or {}).get("cube:variables") or {}) or scalar_conflict(claim, baseline_rows)
                    claim["conflict"] = bool(claim["conflict_detail"])
                    if claim.get("field") == "cf_standard_names" and isinstance(claim.get("value"), str):
                        claim["cf_validation"] = {**cf_check(claim["value"], cf_table), "table": CF_TABLE, "table_sha256": cf_checksum}
                    if claim.get("source_endpoint") not in sources:
                        sources[claim["source_endpoint"]] = {"sha256": None, "retrieved_at": retrieved_at}
                cube = (document.get("properties") or {}).get("cube:variables") or {}
                cf_results = []
                for name, metadata in cube.items():
                    if not isinstance(metadata, dict): continue
                    standard_name = metadata.get("standardName") or metadata.get("standard_name")
                    if isinstance(standard_name, str):
                        cf_results.append({"variable": name, "standard_name": standard_name, **cf_check(standard_name, cf_table), "table": CF_TABLE, "table_sha256": cf_checksum})
                entry = {"provider": provider, "identifier": identifier, "source_url": url, "baseline": baseline_rows, "candidates": claims, "cf_standard_name_checks": cf_results}
                model = normalize(entry, document, sources)
                if inventory["providers"][provider]["complete"]:
                    model.catalogue_status = CatalogueStatus.LISTED if identifier in listed[provider] else CatalogueStatus.NOT_LISTED
                    model.catalogue_status_evidence = [Claim(value=model.catalogue_status.value, status=MetadataStatus.VALID, provenance=Provenance(source=str(inventory_path), checksum=inventory_checksum, retrieved_at=inventory["generated_at"], method="identifier comparison against refreshed STAC inventory", origin="derived"))]
                marine_result = marine.get(identifier) if provider == "cmems" else None
                if marine_result:
                    model.declared_retirement = marine_result.get("catalogue_retired_at")
                    model.service_metadata_status = ServiceMetadataStatus(marine_result.get("service_metadata", "unknown"))
                    product_cache = Path(".cache/marine_live") / (digest(marine_result["product_id"].encode()) + ".json") if marine_result.get("product_id") else marine_path
                    model.service_metadata_evidence = [Claim(value=model.service_metadata_status.value, status=MetadataStatus.UNKNOWN if model.service_metadata_status == ServiceMetadataStatus.UNKNOWN else MetadataStatus.VALID, provenance=Provenance(source=str(product_cache), checksum=marine_result.get("source_snapshot_sha256"), retrieved_at=marine_result.get("source_retrieved_at"), method="live Toolbox metadata response", origin="derived"))]
                    if marine_result.get("successor"): model.successor_candidates = [marine_result["successor"]]
                model.extensions["harvest_status"] = result.get("status", "not_processed")
                handle.write(model.model_dump_json() + "\n")
                states["normalized"] += 1
            except Exception as error:
                # Do not log exception messages: upstream data can contain sensitive values.
                errors.append({"provider": provider, "dataset_id": identifier, "kind": type(error).__name__})
                states["failed"] += 1
    temporary.replace(output)
    (harvest_dir / "catalogue_model.schema.json").write_text(json.dumps(Dataset.model_json_schema(), indent=2) + "\n", encoding="utf-8")
    atomic_json(harvest_dir / "normalization_summary.json", {"dataset_counts": dict(states), "errors": errors, "catalogue_snapshot_sha256": inventory_checksum, "baseline_sha256": digest(baseline.read_bytes()), "audit_sha256": digest(audit_path.read_bytes())})
    return states


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--audit", type=Path, default=Path("reports/audit/dataset_audit.parquet"))
    parser.add_argument("--inventory", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--harvest", type=Path, default=Path("reports/catalogue_harvest"))
    parser.add_argument("--stac-cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--api-cache", type=Path, default=Path(".cache/provider_api"))
    args = parser.parse_args()
    result = run(args.baseline, args.audit, args.inventory, args.harvest, args.stac_cache, args.api_cache)
    print(dict(result))


if __name__ == "__main__": main()
