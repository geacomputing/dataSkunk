"""Prepare a review queue from cached public STAC metadata, not query answers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

INVENTORY = Path("reports/catalogue/current_inventory.json")
PILOT = Path("config/pilot30.json")
CACHE = Path(".cache/stac")
OUTPUT = Path("config/reference60_candidates.json")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def main():
    raw = INVENTORY.read_bytes()
    inventory = json.loads(raw)["providers"]
    pilot = json.loads(PILOT.read_bytes())["datasets"]
    result = {"status": "unreviewed_candidates", "warning": "Selection and source excerpts are not independent reference answers; scientific review and ground truth are required.",
              "inventory_sha256": digest(raw), "selection": "All ADS; CDS and CMEMS pilots plus Marine in-situ candidates, then sorted distinct-product additions and cached IDs to 22 each. Names guide selection only, not scientific classifications.", "providers": {}}
    for provider, limit in (("ads", 16), ("cds", 22), ("cmems", 22)):
        available = {x["identifier"]: x for x in inventory[provider]["current"]}
        eligible = {}
        for identifier, item in available.items():
            url = item.get("source_url", "")
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.username or parts.password or parts.query or parts.fragment:
                continue
            path = CACHE / (digest(url.encode()) + ".json")
            if path.is_file(): eligible[identifier] = (item, path)
        selection = [identifier for identifier in pilot[provider] if identifier in eligible]
        if provider == "ads": selection = sorted(eligible)
        else:
            if provider == "cmems":
                # Selection targets for later evidence-based review; names do
                # not establish feature types or variable dimensionality.
                targets = ("cmems_obs-ins_glo_phy-cur_my_drifter_PT1H_202511--ext--history",
                           "cmems_obs-ins_glo_phy-cur_my_argo_irr_202511--ext--history",
                           "cmems_obs-ins_glo_phy-cur_my_glider_irr_202511--ext--history",
                           "global_omi_natlantic_amoc_26N_profile_202411")
                for identifier in targets:
                    if identifier in eligible and identifier not in selection: selection.append(identifier)
            parents = {eligible[i][0].get("parent_identifier") for i in selection if eligible[i][0].get("parent_identifier")}
            for identifier in sorted(eligible):
                parent = eligible[identifier][0].get("parent_identifier")
                if parent and parent not in parents and identifier not in selection:
                    selection.append(identifier); parents.add(parent)
                    if len(selection) == limit: break
            for identifier in sorted(eligible):
                if len(selection) >= limit: break
                if identifier not in selection: selection.append(identifier)
        if len(selection) != limit: raise RuntimeError(f"Insufficient cached {provider} metadata")
        rows = []
        for identifier in selection:
            item, path = eligible[identifier]
            source = path.read_bytes(); document = json.loads(source); props = document.get("properties") or {}
            variables = props.get("cube:variables") or document.get("cube:variables") or {}
            if not isinstance(variables, dict): variables = {}
            excerpt = {"title": document.get("title") or props.get("title"), "bbox": document.get("bbox"), "extent": document.get("extent"),
                       "datetime": props.get("datetime"), "start_datetime": props.get("start_datetime"), "end_datetime": props.get("end_datetime"),
                       "variables": {name: {key: value.get(key) for key in ("standard_name", "unit", "units") if key in value} for name, value in variables.items() if isinstance(value, dict)}}
            rows.append({"dataset_id": identifier, "source_url": item["source_url"], "source_sha256": digest(source), "source_excerpt": excerpt, "review_status": "unreviewed"})
        result["providers"][provider] = rows
    OUTPUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: len(rows) for key, rows in result["providers"].items()}))


if __name__ == "__main__": main()
