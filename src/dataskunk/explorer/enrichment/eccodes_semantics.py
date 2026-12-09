"""Join official ecCodes parameter and CF rules without assuming an encoding."""
from __future__ import annotations

import re
from collections import defaultdict


def rules(raw):
    text = raw.decode('utf-8'); result = []
    for match in re.finditer(r"'([^']+)'\s*=\s*\{([^{}]*)\}", text):
        value, body = match.groups(); pairs = re.findall(r'([A-Za-z][A-Za-z0-9_]*)\s*=\s*([^;]+);', body)
        residue = re.sub(r'([A-Za-z][A-Za-z0-9_]*)\s*=\s*([^;]+);', '', body)
        if residue.strip() or not pairs: continue
        signature = tuple(sorted((key, val.strip().strip("'\"")) for key,val in pairs))
        if len(signature) != len(dict(signature)): continue
        result.append((value, signature))
    return result


def conditional_cf_candidates(parameter_rules, cf_rules):
    """Return only unambiguous exact rule joins; actual encoding remains unknown."""
    params = defaultdict(set); names = defaultdict(set)
    for value, signature in rules(parameter_rules):
        if value.isdigit(): params[signature].add(int(value))
    for value, signature in rules(cf_rules):
        if re.fullmatch(r'[a-z][a-z0-9_]*', value): names[signature].add(value)
    result = defaultdict(lambda: defaultdict(list))
    for signature in sorted(params.keys() & names.keys()):
        if len(params[signature]) != 1 or len(names[signature]) != 1: continue
        parameter = next(iter(params[signature])); name = next(iter(names[signature]))
        result[parameter][name].append(dict(signature))
    return {parameter: {'name':next(iter(values)), 'conditions':next(iter(values.values()))}
            for parameter,values in result.items() if len(values)==1}


def apply(dataset, candidates, cf_table, *, cf_source, cf_checksum, param_source, param_checksum, retrieved_at=None, allowed_ids=None,
          vocabulary_source=None, vocabulary_checksum=None):
    """Record recognized CF candidates as conditional, never as explicit facts."""
    from collections import Counter
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Provenance
    counts = Counter()
    for variable in dataset.variables:
        identities = [x for x in variable.extensions.get('semantic_aliases',[]) if isinstance(x,dict) and x.get('relation')=='parameter_identity' and x.get('status')=='valid']
        ids = {x.get('param_id') for x in identities}
        if len(ids) != 1: continue
        param_id = next(iter(ids)); candidate = candidates.get(param_id)
        if allowed_ids is not None and param_id not in allowed_ids: continue
        if not candidate or candidate['name'] not in cf_table: continue
        name = candidate['name']; identity = identities[0]
        if any(c.value==name and c.status==MetadataStatus.VALID and not c.conflict for c in variable.standard_names): continue
        conflict = any(c.status == MetadataStatus.VALID and not c.conflict and c.value != name for c in variable.standard_names)
        provenance = Provenance(source=cf_source,checksum=cf_checksum,retrieved_at=retrieved_at,
                                path='GRIB1 local concepts: '+name,method='exact ecCodes paramId and cfName rule join',
                                origin='derived',scope='variable:'+variable.identifier)
        claim = Claim(value=name,status=MetadataStatus.UNKNOWN,provenance=provenance,conflict=conflict,
            semantic_validation={'status':'valid','canonical_units':cf_table[name], 'conditional_encoding':candidate['conditions'],
              'param_id':param_id,'parameter_rule_source':param_source,'parameter_rule_sha256':param_checksum,
              'cf_vocabulary_source':vocabulary_source,'cf_vocabulary_sha256':vocabulary_checksum,
              'parameter_identity_evidence':identity['provenance'], 'meaning':'possible GRIB1 encoding; actual product encoding not verified'})
        if all(c.model_dump_json()!=claim.model_dump_json() for c in variable.standard_names):
            variable.standard_names.append(claim); counts['conditional_cf_candidates'] += 1
    return counts
