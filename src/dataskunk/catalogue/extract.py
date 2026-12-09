"""Extract declared STAC properties without scientific interpretation."""
import math
import re
from urllib.parse import urljoin


# Narrow rules: do not infer source from identifiers, product names or generic mentions.
SOURCE_RULES = {
    "satellite": re.compile(r"\b(?:satellite (?:radiometers?|observations?|measurements?|imagery|data|passive microwave|sensors?)|(?:measurements?|observations?|data) (?:collected |obtained )?(?:from|by) satellites?|sentinel[- ]?3[ab]?|meteosat(?:_?\d+)?|envisat)\b", re.I),
    "model": re.compile(r"\b(?:numerical model (?:output|simulation|simulations|data)|model (?:outputs?|simulations?|data)|(?:produced|generated|computed) (?:with|by|using|from) (?:a |an |the )?(?:coupled |hydrodynamic |numerical |ocean |atmospheric )?model|based on (?:a |the )?(?:hydrodynamic |numerical |ocean )?model)\b", re.I),
    "in_situ": re.compile(r"\b(?:in[- ]situ (?:observations?|measurements?|data)|(?:buoy|ship|station) (?:observations?|measurements?))\b", re.I),
}

def source_classification(doc):
    properties = doc.get("properties")
    if not isinstance(properties, dict): properties = {}
    evidence = []
    for key in ("data_type", "platform", "sensor", "source", "summary", "description"):
        value = properties.get(key)
        if key in ("data_type", "description") and value is None: value = doc.get(key)
        if not isinstance(value, str): continue
        if key == "data_type" and value.lower().strip() in ("satellite", "model", "in_situ"):
            evidence.append({"type": value.lower().strip(), "field": "data_type", "value": value, "origin": "declared"})
        for sentence in re.split(r"(?<=[.!?])\s+", value):
            if re.search(r"\b(?:not|without|excluding|except|no)\b", sentence, re.I): continue
            for label, pattern in SOURCE_RULES.items():
                if pattern.search(sentence):
                    evidence.append({"type": label, "field": key, "value": sentence, "origin": "derived"})
    return evidence


def discovery(doc):
    p = doc.get('properties') or {}
    if not isinstance(p, dict): p = {}
    dims = p.get('cube:dimensions') or {}
    variables = p.get('cube:variables') or {}
    if not isinstance(dims, dict): dims = {}
    if not isinstance(variables, dict): variables = {}
    result = {}
    evidence = source_classification(doc)
    if evidence:
        result["sources"] = sorted({item["type"] for item in evidence})
        result["source_evidence"] = evidence
    names = [name for name, value in variables.items() if isinstance(name, str) and isinstance(value, dict) and value.get('type') != 'coordinate']
    if names: result['variables'] = names
    units = {name: v.get('unit') for name,v in variables.items() if isinstance(v,dict) and isinstance(v.get('unit'),str)}
    if units: result['units'] = units
    vertical = {name:v for name,v in dims.items() if isinstance(v,dict) and (v.get('axis') == 'z' or v.get('type') == 'vertical')}
    if vertical: result['vertical_dimensions'] = vertical
    t = dims.get('time') or {}
    step = t.get('step') if isinstance(t, dict) else None
    step = step or p.get('admp_sample_period')
    if isinstance(step,str) and step:
        result['temporal_resolution'] = {'P1D':'daily','PT1H':'hourly','P1M':'monthly','day':'daily','hour':'hourly','month':'monthly'}.get(step,step.lower())
    spatial = []
    for value in dims.values():
        if isinstance(value,dict) and value.get('axis') in ('x','y') and value.get('reference_system') == 4326:
            number = value.get('step')
            if isinstance(number,(int,float)) and not isinstance(number,bool) and math.isfinite(number) and number != 0: spatial.append(abs(number))
    if spatial: result['spatial_resolution_degrees'] = max(spatial)
    for key in ('data_type','product_type','product_version'):
        value = p.get(key,doc.get(key))
        if isinstance(value,str) and value: result[key] = value.lower() if key != 'product_version' else value
    return result


def parent_source_context(doc, source_url, documents_by_url):
    """Return related product evidence, without asserting it applies to the item."""
    if not isinstance(doc.get('links'), list): return []
    for link in doc['links']:
        if not isinstance(link, dict) or link.get('rel') not in ('parent', 'collection') or not isinstance(link.get('href'), str):
            continue
        parent_url = urljoin(source_url, link['href'])
        parent = documents_by_url.get(parent_url)
        if not isinstance(parent, dict) or parent.get('type') != 'Collection': continue
        evidence = source_classification(parent)
        if evidence:
            return [{**item, 'origin': 'parent', 'parent_identifier': parent.get('id'), 'parent_url': parent_url} for item in evidence]
    return []
