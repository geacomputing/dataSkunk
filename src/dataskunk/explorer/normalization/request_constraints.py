"""Interpret request options without flattening provider conditional rows."""
from __future__ import annotations


def _clock_spacing(values):
    if not isinstance(values, list) or len(values) < 2: return None
    times = []
    for value in values:
        if not isinstance(value, str): return None
        pieces = value.split(':')
        if len(pieces) != 2 or not all(p.isdigit() for p in pieces): return None
        hour, minute = map(int, pieces)
        if not (0 <= hour < 24 and 0 <= minute < 60): return None
        times.append(hour * 60 + minute)
    times = sorted(set(times))
    if len(times) < 2: return None
    differences = [b-a for a, b in zip(times, times[1:])] + [times[0] + 1440 - times[-1]]
    return differences[0] * 60 if len(set(differences)) == 1 else None


def constraint_candidates(dataset, *, variable=None, product_type=None):
    """Return exact matching conditional rows as request options, never availability.

    Each row stays intact: options from separate rows are never cross-joined.
    Clock spacing describes the selectable times in that row only and is not
    scientific-data sampling, temporal coverage, or proof of service availability.
    """
    results = []
    for claim in dataset.request_constraints:
        if claim.status.value != 'valid' or claim.conflict or not isinstance(claim.value, list): continue
        for index, row in enumerate(claim.value):
            if not isinstance(row, dict): continue
            variables, products = row.get('variable'), row.get('product_type')
            if variable is not None and (not isinstance(variables, list) or variable not in variables): continue
            if product_type is not None and (not isinstance(products, list) or product_type not in products): continue
            results.append({'row': row, 'row_index': index, 'provenance': claim.provenance.model_dump(mode='json'),
                            'selectable_time_spacing_seconds': _clock_spacing(row.get('time')),
                            'meaning': 'conditional request options; scientific availability and sampling are not established'})
    return results
