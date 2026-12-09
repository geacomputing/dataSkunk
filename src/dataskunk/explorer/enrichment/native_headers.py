"""Read explicit DAP metadata endpoints only; never request a NetCDF/GRIB file."""
from urllib.parse import urlparse
from dataskunk.explorer.enrichment.base import candidate


def enrich(document, cache):
    claims = []
    for link in document.get("links", []):
        if not isinstance(link, dict): continue
        href = link.get("href")
        if not isinstance(href, str) or urlparse(href).scheme != "https": continue
        # A published DAP metadata endpoint is a different resource from a data file.
        if not href.endswith((".das", ".dds", ".dmr")): continue
        if link.get("rel") not in {"metadata", "describedby", "service"}: continue
        raw = cache.read(href, fetch=True)
        if raw is None: continue
        try: text = raw.decode("utf-8")
        except UnicodeDecodeError: continue
        if text.strip():
            claims.append(candidate("native_header", text, href, "published DAP metadata response", scope="dataset"))
    return claims
