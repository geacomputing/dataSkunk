"""Loss-aware scientific reinterpretation of an existing reconciled snapshot."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.normalization.geography import derived_bbox_claims
from dataskunk.explorer.normalization.science import axis_resolution


def _add_boxes(claims):
    seen = {claim.model_dump_json() for claim in claims}
    count = 0
    for claim in derived_bbox_claims(claims):
        key = claim.model_dump_json()
        if key not in seen:
            claims.append(claim); seen.add(key); count += 1
    return count


def reinterpret(dataset):
    counts = Counter()
    counts['bbox_claims_added'] += _add_boxes(dataset.claims.get('bounding_box', []))
    counts['spatial_bbox_claims_added'] += _add_boxes(dataset.spatial.bounding_boxes)
    spaces = [dataset.spatial] + [v.spatial for v in dataset.variables]
    for space in spaces:
        for axis in space.axes:
            if axis.step is not None:
                value = axis_resolution(axis)
                if value.get('unit_origin') == 'derived' and axis.normalized_step != value:
                    counts['derived_axis_units'] += 1
                    axis.normalized_step = value
                elif axis.normalized_step.get('unit_origin') == 'derived' and value != axis.normalized_step:
                    counts['stale_axis_derivations_removed'] += 1
                    axis.normalized_step = value
    return counts


def run(source, output):
    if source.resolve() == output.resolve(): raise ValueError('Output must differ from source')
    checksum = hashlib.sha256(); output_hash = hashlib.sha256(); counts = Counter()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + '.tmp')
    try:
        with source.open('rb') as src, temporary.open('wb') as out:
            for line in src:
                checksum.update(line)
                if not line.strip(): continue
                dataset = Dataset.model_validate_json(line)
                counts.update(reinterpret(dataset)); counts['datasets'] += 1
                encoded = (dataset.model_dump_json() + '\n').encode()
                output_hash.update(encoded); out.write(encoded)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    result = {'source': str(source), 'source_sha256': checksum.hexdigest(), 'output': str(output), 'output_sha256': output_hash.hexdigest(), 'counts': dict(counts)}
    output.with_suffix(output.suffix + '.manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path); parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.output), indent=2))

if __name__ == '__main__': main()
