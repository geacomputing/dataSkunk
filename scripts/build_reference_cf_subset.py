"""Build a portable CF v95 subset from the locally cached official table."""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

URL = "https://cfconventions.org/Data/cf-standard-names/95/src/cf-standard-name-table.xml"
CACHE = Path(".cache/enrichment") / (hashlib.sha256(URL.encode()).hexdigest() + ".json")
OUTPUT = Path("tests/fixtures/cf95_reference_subset.json")


def main():
    cached = json.loads(CACHE.read_bytes())
    raw = bytes.fromhex(cached["body_hex"])
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != cached["sha256"]: raise ValueError("Invalid CF table checksum")
    root = ET.fromstring(raw)
    entries = {item.attrib["id"]: item.findtext("canonical_units") for item in root.findall("entry")}
    aliases = {item.attrib["id"]: item.findtext("entry_id") for item in root.findall("alias")}
    observed = set()
    for line in Path("tests/fixtures/reference60_stac.jsonl").open(encoding="utf-8"):
        item = json.loads(line); doc = item["document"]; props = doc.get("properties") or {}
        variables = props.get("cube:variables") or doc.get("cube:variables") or {}
        for metadata in variables.values() if isinstance(variables, dict) else ():
            if isinstance(metadata, dict):
                value = metadata.get("standardName") or metadata.get("standard_name")
                if isinstance(value, str) and value.split(): observed.add(value.split()[0])
    queries = json.loads(Path("config/reference_queries_v1.json").read_bytes())["queries"]
    observed.update(query["variable"] for query in queries if query.get("variable"))
    observed.update(json.loads(Path("config/reference_cf_aliases.json").read_bytes())["aliases"])
    related_aliases = {alias: target for alias, target in aliases.items() if alias in observed or target in observed}
    wanted = observed | set(related_aliases) | set(related_aliases.values())
    valid = {}
    for name in sorted(wanted):
        canonical = aliases.get(name, name)
        if canonical in entries: valid[name] = entries[canonical]
    result = {"source_url": URL, "source_sha256": checksum, "table_version": "95",
              "scope": "All standard-name bases in the 60 source fixtures and reference query names, plus related aliases; omitted names are not asserted invalid.",
              "observed_names": sorted(observed), "valid_units": valid, "aliases": related_aliases,
              "not_found_observed": sorted(name for name in observed if name not in valid)}
    OUTPUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"observed": len(observed), "valid": len(valid), "aliases": len(related_aliases), "not_found": len(result["not_found_observed"])}))


if __name__ == "__main__": main()
