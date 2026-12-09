"""Extract exact CDS/ADS request labels without calling them descriptions."""
from __future__ import annotations

from collections import Counter

from dataskunk.core.models.metadata import Provenance
from dataskunk.explorer.providers.api_base import contains_redaction, scrub


def apply(dataset, form, source, checksum, retrieved_at=None, *, secrets=()):
    variables = {var.identifier: var for var in dataset.variables}; counts = Counter()
    if not isinstance(form, list): return counts
    for index, widget in enumerate(form):
        if not isinstance(widget, dict) or widget.get('name') not in {'variable','variables'}: continue
        details = widget.get('details')
        if not isinstance(details, dict): continue
        groups = [(details, f'form[{index}].details')]
        if isinstance(details.get('groups'), list):
            groups.extend((group, f'form[{index}].details.groups[{j}]') for j,group in enumerate(details['groups']) if isinstance(group,dict))
        for group, path in groups:
            labels, values = group.get('labels'), group.get('values')
            if not isinstance(labels,dict) or not isinstance(values,list): continue
            for identifier in values:
                if not isinstance(identifier,str) or not isinstance(labels.get(identifier),str) or not labels[identifier].strip(): continue
                if identifier not in variables: counts['unmatched_request_options'] += 1; continue
                label = scrub(labels[identifier].strip(), secrets)
                if contains_redaction(label): counts['redacted_labels_skipped'] += 1; continue
                provenance = Provenance(source=source, checksum=checksum, retrieved_at=retrieved_at, path=path+'.labels.'+identifier,
                                        method='provider request form explicit label', scope='variable:'+identifier)
                claim = {'value':label, 'status':'valid', 'origin':'explicit', 'kind':'request_label', 'provenance':provenance.model_dump(mode='json')}
                collection = variables[identifier].extensions.setdefault('provider_labels', [])
                if claim not in collection: collection.append(claim); counts['label_claims_added'] += 1
    return counts
