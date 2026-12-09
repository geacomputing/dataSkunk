"""Compare a fresh metadata-only STAC inventory to the prior snapshot."""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.harvesting.stac import DiskCache, JsonHarvester, OFFICIAL_ENDPOINTS


def links(doc, relation, base):
    return [urljoin(base, item["href"]) for item in doc.get("links", []) if isinstance(item, dict) and item.get("rel") == relation and item.get("href")]


async def inventory(baseline: Path, cache: Path, output: Path, *, refresh=True, concurrency=6, interval=0.1):
    original_bytes = baseline.read_bytes()
    prior = json.loads(original_bytes)["datasets"]
    errors, current = [], {}
    async with JsonHarvester(cache=DiskCache(cache, timedelta(hours=24), refresh), concurrency=concurrency, timeout_seconds=30, retries=3, request_interval=interval) as client:
        for provider in ("cds", "ads"):
            endpoint = OFFICIAL_ENDPOINTS[provider].url
            url = endpoint; seen = set(); records = {}
            while url and url not in seen:
                seen.add(url)
                try: page = await client.get_json(url)
                except Exception as error:
                    errors.append({"provider": provider, "kind": type(error).__name__}); break
                if not isinstance(page, dict) or not isinstance(page.get("collections"), list):
                    errors.append({"provider": provider, "kind": "invalid_collections"}); break
                for item in page["collections"]:
                    if not isinstance(item, dict) or not item.get("id"): continue
                    self_links = links(item, "self", url)
                    target = self_links[0] if self_links else f"{endpoint.rstrip('/')}/{item['id']}"
                    records[item["id"]] = {"identifier": item["id"], "source_url": target}
                url = next(iter(links(page, "next", url)), None)
            current[provider] = records
        root_url = OFFICIAL_ENDPOINTS["cmems"].url
        try: root = await client.get_json(root_url)
        except Exception as error:
            root = {}; errors.append({"provider": "cmems", "kind": type(error).__name__})
        if not isinstance(root, dict) or root.get("type") not in {"Catalog", "Collection"}:
            errors.append({"provider": "cmems", "kind": "invalid_catalogue"}); root = {}
        pending = links(root, "child", root_url); visited = {root_url}; records = {}
        while pending:
            batch = [url for url in dict.fromkeys(pending) if url not in visited]
            visited.update(batch); pending = []
            for url, node, error in await client.get_many(batch):
                if not isinstance(node, dict):
                    errors.append({"provider": "cmems", "kind": "catalogue_node_unavailable", "url": url}); continue
                pending.extend(links(node, "child", url))
                for target in links(node, "item", url):
                    identifier = unquote(urlsplit(target).path.rstrip("/").split("/")[-2])
                    records[identifier] = {"identifier": identifier, "source_url": target, "parent_identifier": node.get("id")}
        current["cmems"] = records
    result = {"generated_at": datetime.now(timezone.utc).isoformat(), "baseline_sha256": digest(original_bytes), "providers": {}, "errors": errors}
    for provider, records in current.items():
        old = {item["identifier"]: item for item in prior if item.get("service") == provider}
        missing = sorted(set(old) - set(records)); new = sorted(set(records) - set(old))
        failed = any(error["provider"] == provider for error in errors)
        result["providers"][provider] = {"baseline_count": len(old), "current_count": len(records), "complete": not failed, "added": [records[key] for key in new], "missing_from_current": [] if failed else [{"identifier": key, "source_url": old[key]["source_url"]} for key in missing], "unresolved_if_incomplete": len(missing) if failed else 0, "current": list(records.values())}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/stac_inventory"))
    parser.add_argument("--output", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--cached", action="store_true")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--interval", type=float, default=0.1)
    args = parser.parse_args()
    result = asyncio.run(inventory(args.baseline, args.cache, args.output, refresh=not args.cached, concurrency=args.concurrency, interval=args.interval))
    for name, info in result["providers"].items():
        print(f"{name}: {info['baseline_count']} prior, {info['current_count']} current, {len(info['added'])} added, {len(info['missing_from_current'])} absent, complete={info['complete']}")
    print(f"Inventory errors: {len(result['errors'])}")


if __name__ == "__main__": main()
