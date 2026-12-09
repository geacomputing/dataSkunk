"""Compare same-cohort Phase II metadata indicators without availability claims."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.discovery.query import Query, rank_candidate, search
from dataskunk.explorer.normalization.science import axis_resolution, resolution
from dataskunk.explorer.normalization.request_constraints import constraint_candidates


def summarize(path):
    groups = defaultdict(Counter); special = {}
    with path.open() as handle:
        for line in handle:
            if not line.strip(): continue
            item = Dataset.model_validate_json(line); g = groups[item.provider.identifier]; g['datasets'] += 1
            boxes = item.spatial.bounding_boxes
            g['datasets_with_valid_bbox'] += any(c.status.value == 'valid' and not c.conflict for c in boxes)
            g['datasets_with_derived_bbox'] += any(c.status.value == 'valid' and c.provenance.origin == 'derived' for c in boxes)
            axes = item.spatial.axes
            g['horizontal_axes'] += len(axes)
            g['horizontal_axes_normalizable'] += sum(axis_resolution(a).get('status') == 'normalized' for a in axes if a.step is not None)
            g['horizontal_axes_derived_unit'] += sum(a.normalized_step.get('unit_origin') == 'derived' for a in axes)
            g['datasets_temporal_resolution_normalizable'] += any(resolution(c.value).get('status') == 'normalized' for c in item.temporal.resolutions if c.status.value == 'valid' and not c.conflict)
            if item.identifier == 'reanalysis-era5-single-levels':
                special['era5'] = {kind: {'rows': len(rows), 'uniform_hourly_selection_rows': sum(r['selectable_time_spacing_seconds'] == 3600 for r in rows), 'uniform_three_hour_selection_rows': sum(r['selectable_time_spacing_seconds'] == 10800 for r in rows)} for kind in ('reanalysis', 'ensemble_members') for rows in [constraint_candidates(item, variable='sea_surface_temperature', product_type=kind)]}
    return {'providers': {p: dict(c) for p, c in groups.items()}, 'examples': special}


def ranking(path):
    query = Query(variable='sea_surface_temperature', bbox=(20,30,37,37), temporal=('2020-01-01','2020-12-31'), temporal_resolution=(0.5,1,'h'))
    results = list(search(path, query)); ranked = sorted(results, key=rank_candidate)
    def assess(rows):
        return {'count': len(rows), 'variable_confirmed': sum(r['criteria'].get('variable') == 'confirmed' for r in rows), 'match_counts': dict(Counter(r['match'] for r in rows))}
    return {'first_20_source_order': assess(results[:20]), 'first_20_ranked': assess(ranked[:20]), 'note': 'Confirmed variable criterion is not ground truth for full query or data availability.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('before', type=Path); parser.add_argument('after', type=Path); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); result = {'before': summarize(args.before), 'after': summarize(args.after), 'ranking': ranking(args.after)}
    args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_text(json.dumps(result, indent=2) + '\n'); print(json.dumps(result, indent=2))

if __name__ == '__main__': main()
