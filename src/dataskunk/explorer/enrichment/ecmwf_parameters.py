"""Look up only explicitly published ECMWF parameter IDs; never guess mappings."""
from dataskunk.explorer.enrichment.base import candidate

API = "https://codes.ecmwf.int/parameter-database/api/v1"


def enrich(document, cache):
    props = document.get("properties") or {}
    variables = props.get("cube:variables") or document.get("cube:variables") or {}
    claims = []
    if not isinstance(variables, dict): return claims
    for name, metadata in variables.items():
        if not isinstance(metadata, dict): continue
        identifier = metadata.get("grib:paramId", metadata.get("paramId"))
        if isinstance(identifier, bool) or not str(identifier).isdigit(): continue
        url = f"{API}/param/{int(identifier)}/"
        parameter = cache.json(url, fetch=True)
        if not isinstance(parameter, dict) or parameter.get("id") != int(identifier): continue
        if parameter.get("name"):
            claims.append(candidate("variable_descriptions", parameter["name"], url, "parameter.name", scope=f"variable:{name}"))
        unit_id = parameter.get("unit_id")
        if isinstance(unit_id, int) and not isinstance(unit_id, bool):
            unit_url = f"{API}/unit/{unit_id}/"
            unit = cache.json(unit_url, fetch=True)
            if isinstance(unit, dict) and unit.get("id") == unit_id and unit.get("name"):
                claims.append(candidate("variable_units", unit["name"], unit_url, "unit.name", scope=f"variable:{name}"))
    return claims
