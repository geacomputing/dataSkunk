"""Read literal CDS request assignments without executing download scripts."""
import ast
from datetime import date
from itertools import product
from pathlib import Path


def read_request(path):
    found = {}
    for node in ast.parse(Path(path).read_text(), filename=str(path)).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ('dataset', 'request'):
                    found[target.id] = ast.literal_eval(node.value)
    if not isinstance(found.get('dataset'), str) or not isinstance(found.get('request'), dict):
        raise ValueError(f'{path}: expected literal dataset and request assignments')
    return found


def output_path(settings, project, download):
    request = download['request']
    if download['dataset'] == 'reanalysis-era5-single-levels':
        count = 1
        for key in ('product_type', 'variable', 'year', 'month', 'day', 'time'):
            value = request.get(key, [])
            count *= len(value) if isinstance(value, list) else 1
        if count > 120000:
            raise ValueError(f'ERA5 request has {count} fields; documented limit is 120000')
    def values(key):
        value = request[key]
        return value if isinstance(value, list) else [value]
    dates = sorted(date(int(y), int(m), int(d)) for y, m, d in product(values('year'), values('month'), values('day')))
    if not dates:
        raise ValueError('Request needs at least one date')
    period = dates[0].strftime('%Y%m%d')
    if len(set(dates)) > 1:
        period += '-' + dates[-1].strftime('%Y%m%d')
    dataset = download['dataset']
    if Path(dataset).name != dataset or dataset in ('.', '..'):
        raise ValueError('Invalid dataset name')
    paths = settings['paths']
    root = Path(paths['root'])
    if not root.is_absolute():
        root = project / root
    return (root / paths['output'].format(dataset=dataset, period=period) / f'{dataset}_{period}.nc').resolve()
