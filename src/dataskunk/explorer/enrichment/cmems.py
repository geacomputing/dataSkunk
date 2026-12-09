"""CMEMS product and Zarr metadata enrichment."""
from urllib.parse import urljoin
import subprocess
from dataskunk.explorer.enrichment.base import candidate


def enrich(document, url, cache):
    records = []
    parent = next((urljoin(url, link["href"]) for link in document.get("links", []) if link.get("rel") == "parent" and link.get("href")), None)
    if parent:
        product = cache.json(parent, fetch=True)
        if isinstance(product, dict):
            props = product.get("properties") or {}
            # Product-wide claims remain scoped to the product, not promoted as dataset facts.
            for key, field in (("projection", "grid_type"), ("geoResolution", "spatial_resolution"), ("tempResolutions", "temporal_resolution"), ("featureTypes", "data_type"), ("formats", "formats")):
                if props.get(key): records.append(candidate(field, props[key], parent, "properties." + key, "inherited", scope="product"))
            manual = next((urljoin(parent, link["href"]) for link in product.get("links", []) if link.get("rel") == "describedby" and "/PUM/" in link.get("href", "")), None)
            if manual:
                raw = cache.read(manual, fetch=True)
                if raw:
                    records.append(candidate("product_documentation", manual, parent, "links[rel=describedby] (cached PDF)", "inherited", scope="product"))
                    try:
                        converted = subprocess.run(["pdftotext", "-layout", "-", "-"], input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30)
                        lines = converted.stdout.decode("utf-8", errors="replace").splitlines()
                        for label, term in (("vertical", "vertical resolution"), ("grid", "horizontal resolution")):
                            matches = [line.strip() for line in lines if term in line.lower() and line.strip()]
                            if matches:
                                records.append(candidate("documentation_observation", {"topic": label, "text": matches[0][:180]}, manual, f"pdftotext: first line containing {term!r}", "inherited", scope="product"))
                    except (FileNotFoundError, subprocess.SubprocessError):
                        pass
    asset = (document.get("assets") or {}).get("timeChunked") or {}
    if asset.get("href"):
        zurl = asset["href"].rstrip("/") + "/.zmetadata"
        zmeta = cache.json(zurl, fetch=True)
        if isinstance(zmeta, dict):
            for key, attrs in (zmeta.get("metadata") or {}).items():
                if not key.endswith("/.zattrs") or not isinstance(attrs, dict): continue
                variable = key.split("/")[0]
                for attr, field in (("standard_name", "cf_standard_names"), ("units", "variable_units"), ("long_name", "variable_descriptions")):
                    if attrs.get(attr):
                        records.append(candidate(field, attrs[attr], zurl, f"metadata.{key}.{attr}", scope="variable:" + variable))
    # Explicit coordinate values are published in STAC asset metadata; spacing is derived.
    elevation = ((asset.get("viewDims") or {}).get("elevation") or {}).get("coords") or {}
    levels = elevation.get("values")
    if isinstance(levels, list) and len(levels) > 1 and all(isinstance(v, (int, float)) for v in levels):
        spacing = [round(abs(b - a), 8) for a, b in zip(levels, levels[1:])]
        records.append(candidate("vertical_resolution", {"minimum": min(spacing), "maximum": max(spacing), "unit": ((asset.get("viewDims") or {}).get("elevation") or {}).get("units"), "spacing": "variable" if max(spacing) - min(spacing) > 1e-6 else "uniform"}, url, "difference of assets.timeChunked.viewDims.elevation.coords.values", "derived"))
    return records
