"""Read literal CDS request assignments without executing download scripts."""
# Import ast for use in this module.
import ast
# Import date for use in this module.
from datetime import date
# Import product for use in this module.
from itertools import product
# Import Path for use in this module.
from pathlib import Path


def read_request(path):
    # Parse only literal assignments: request scripts may contain executable
    # CDS client calls, which must not run while discovering requests.
    found = {}
    # Process each node in turn.
    for node in ast.parse(Path(path).read_text(), filename=str(path)).body:
        # Check whether isinstance(node, ast.Assign).
        if isinstance(node, ast.Assign):
            # Process each target in turn.
            for target in node.targets:
                # Check whether isinstance(target, ast.Name) and target.id in ('dataset', 'request').
                if isinstance(target, ast.Name) and target.id in ('dataset', 'request'):
                    # Update found[target.id] for the current operation.
                    found[target.id] = ast.literal_eval(node.value)
    # Check whether not isinstance(found.get('dataset'), str) or not isinstance(found.get('request'), dict).
    if not isinstance(found.get('dataset'), str) or not isinstance(found.get('request'), dict):
        # Stop this operation and report the failure to the caller.
        raise ValueError(f'{path}: expected literal dataset and request assignments')
    # Return the result to the caller.
    return found


def output_path(settings, project, download):
    # Derive a stable destination from the dataset and date range.
    # Requests mapping to the same destination are rejected by the registry.
    request = download['request']
    # Check whether download['dataset'] == 'reanalysis-era5-single-levels'.
    if download['dataset'] == 'reanalysis-era5-single-levels':
        # Count requested fields before submitting ERA5 single-level data.
        count = 1
        # Process each key in turn.
        for key in ('product_type', 'variable', 'year', 'month', 'day', 'time'):
            # Update value for the current operation.
            value = request.get(key, [])
            # Update count for the current operation.
            count *= len(value) if isinstance(value, list) else 1
        # Check whether count > 120000.
        if count > 120000:
            # Stop this operation and report the failure to the caller.
            raise ValueError(f'ERA5 request has {count} fields; documented limit is 120000')
    def values(key):
        # Update value for the current operation.
        value = request[key]
        # Return the result to the caller.
        return value if isinstance(value, list) else [value]
    # Expand all requested dates to determine the inclusive filename period.
    dates = sorted(date(int(y), int(m), int(d)) for y, m, d in product(values('year'), values('month'), values('day')))
    # Check whether not dates.
    if not dates:
        # Stop this operation and report the failure to the caller.
        raise ValueError('Request needs at least one date')
    # Update period for the current operation.
    period = dates[0].strftime('%Y%m%d')
    # Check whether len(set(dates)) > 1.
    if len(set(dates)) > 1:
        # Update period for the current operation.
        period += '-' + dates[-1].strftime('%Y%m%d')
    # Dataset names become path components, so reject directory traversal.
    dataset = download['dataset']
    # Check whether Path(dataset).name != dataset or dataset in ('.', '..').
    if Path(dataset).name != dataset or dataset in ('.', '..'):
        # Stop this operation and report the failure to the caller.
        raise ValueError('Invalid dataset name')
    # Update paths for the current operation.
    paths = settings['paths']
    # Update root for the current operation.
    root = Path(paths['root'])
    # Check whether not root.is_absolute().
    if not root.is_absolute():
        # Update root for the current operation.
        root = project / root
    # Return the result to the caller.
    return (root / paths['output'].format(dataset=dataset, period=period) / f'{dataset}_{period}.nc').resolve()
