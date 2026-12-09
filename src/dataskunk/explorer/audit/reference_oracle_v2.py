"""Independent source-only review of two newly interpretable metadata patterns.

This extends the frozen v1 oracle without changing its inputs, outcomes, or
rules. It reports possible evidence only, never new confirmations or exclusions.
"""
from __future__ import annotations

from copy import deepcopy

from dataskunk.explorer.audit.reference_oracle import _observed_variables, source_expectation as v1


def _spatial_possible(doc, query):
    if query.get('geometry') or doc.get('geometry') or not query.get('bbox'): return False
    bbox = doc.get('bbox') or ((doc.get('extent') or {}).get('spatial') or {}).get('bbox')
    if isinstance(bbox, list) and len(bbox) == 1: bbox = bbox[0]
    if not isinstance(bbox, list) or len(bbox) != 4 or bbox[0] != 0 or bbox[2] != 360: return False
    _, south, _, north = bbox
    qwest, qsouth, qeast, qnorth = query['bbox']
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (south, north, qwest, qsouth, qeast, qnorth)) and -90 <= south < north <= 90 and -90 <= qsouth < qnorth <= 90 and -180 <= qwest <= 180 and -180 <= qeast <= 180 and qwest != qeast and south <= qnorth and north >= qsouth


def _resolution_possible(doc, query, metadata):
    requested = query.get('spatial_resolution')
    if not requested or len(requested) != 3 or requested[2] not in {'degree', 'degrees'}: return False
    low, high, _ = requested
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)) or low < 0 or high < low: return False
    props = doc.get('properties') or {}; dimensions = props.get('cube:dimensions') or doc.get('cube:dimensions') or {}
    names = metadata.get('dimensions')
    if not isinstance(dimensions, dict) or not isinstance(names, list): return False
    found = set()
    for name in names:
        axis = dimensions.get(name)
        if not isinstance(axis, dict) or name not in {'latitude', 'longitude'}: continue
        expected_axis = 'y' if name == 'latitude' else 'x'
        step = axis.get('step')
        if axis.get('axis') != expected_axis or axis.get('reference_system') not in (4326, 'EPSG:4326') or axis.get('unit') is not None: continue
        if isinstance(step, bool) or not isinstance(step, (int, float)) or not (low <= abs(step) <= high) or step == 0: continue
        found.add(name)
    return found == {'latitude', 'longitude'}


def source_expectation(doc, query, cf):
    original = v1(doc, query, cf)
    if original['expectation'] != 'unknown': return original
    if not query.get('variable'):
        variables = [(None, {})]
    else:
        variables = [(name, metadata) for name, metadata, basis in _observed_variables(doc, query['variable'], cf)]
    fields = [key for key, value in query.items() if key != 'variable' and value is not None]
    for name, metadata in variables:
        candidate = deepcopy(doc)
        if name is not None:
            props = candidate.get('properties') or {}
            cube = props.get('cube:variables') or candidate.get('cube:variables') or {}
            if 'cube:variables' in props: props['cube:variables'] = {name: cube[name]}
            else: candidate['cube:variables'] = {name: cube[name]}
        evidence = []; used_extension = False; all_supported = True
        for field in fields:
            subquery = {field: query[field]}
            if query.get('variable'): subquery['variable'] = query['variable']
            result = v1(candidate, subquery, cf)
            if result['expectation'].startswith('supported_'):
                evidence.extend(result['evidence']); continue
            if field == 'bbox' and _spatial_possible(candidate, subquery):
                evidence.append('independent source review: full 0–360 longitude envelope'); used_extension = True; continue
            if field == 'spatial_resolution' and _resolution_possible(candidate, subquery, metadata):
                evidence.append('independent source review: named WGS84 axes, explicit steps, derived angular units'); used_extension = True; continue
            all_supported = False; break
        if all_supported and used_extension:
            return {'expectation': 'supported_possible', 'evidence': evidence}
    return original
