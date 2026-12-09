"""Extract exact request-variable metadata from configured official tables."""
from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser

from dataskunk.core.models.metadata import Claim, MetadataStatus, Provenance
from dataskunk.explorer.normalization.science import unit_equivalence
from dataskunk.explorer.providers.api_base import contains_redaction, scrub


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables = []; self.table = self.row = self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table' and self.table is None: self.table = []
        elif self.table is not None and tag == 'tr': self.row = []
        elif self.row is not None and tag in {'td', 'th'}: self.cell = []

    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {'td', 'th'} and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split())); self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.table.append(self.row); self.row = None
        elif tag == 'table' and self.table is not None:
            self.tables.append(self.table); self.table = None


def variable_rows(raw):
    """Only tables with explicit Name, Units and Variable name columns count."""
    parser = _Tables(); parser.feed(raw.decode('utf-8')); rows = []
    for table_index, table in enumerate(parser.tables):
        if not table: continue
        header = [value.casefold().strip() for value in table[0]]
        if not all(name in header for name in ('name', 'units', 'variable name')): continue
        for row_index, cells in enumerate(table[1:], 1):
            if len(cells) != len(header): continue
            item = dict(zip(header, cells))
            name = item['variable name']
            if re.fullmatch(r'[a-z0-9_]+', name):
                rows.append({'identifier':name, 'name':item['name'], 'units':item['units'],
                             'notes':item.get('notes',''), 'table_index':table_index, 'row_index':row_index})
    return rows


def apply(dataset, raw, source, checksum, retrieved_at, *, secrets=()):
    """Attach table claims to exactly named existing variables; preserve conflicts."""
    rows = variable_rows(raw); counts = Counter(); duplicates = Counter(row['identifier'] for row in rows)
    variables = {variable.identifier: variable for variable in dataset.variables}
    for row in rows:
        identifier = row['identifier']; variable = variables.get(identifier)
        if variable is None: continue
        if duplicates[identifier] != 1: counts['ambiguous_duplicate_rows'] += 1; continue
        # Do not resolve an explicit disagreement between height-bearing label
        # and identifier by guessing which one was intended.
        height_id = re.match(r'^(\d+)m_', identifier)
        height_label = re.search(r'\b(\d+)\s+met(?:re|er)', row['name'], re.I)
        if height_id and height_label and int(height_id.group(1)) != int(height_label.group(1)):
            counts['conflicting_height_rows'] += 1; continue
        provenance = Provenance(source=source, checksum=checksum, retrieved_at=retrieved_at,
                                path=f"table[{row['table_index']}].row[{row['row_index']}]",
                                method='official product documentation; exact request-variable identifier', scope='variable:' + identifier)
        def add(collection, claim):
            key = claim.model_dump_json()
            if all(existing.model_dump_json() != key for existing in collection): collection.append(claim); return True
            return False
        if row['name']:
            label = scrub(row['name'], secrets)
            if contains_redaction(label): counts['redacted_labels_skipped'] += 1; continue
            claim = {'value':label, 'status':'valid', 'origin':'explicit', 'kind':'product_table_label', 'provenance':provenance.model_dump(mode='json')}
            labels = variable.extensions.setdefault('provider_labels', [])
            if claim not in labels: labels.append(claim); counts['labels_added'] += 1
        if row['units']:
            unit_status = unit_equivalence(row['units'], row['units'])['status']
            valid = unit_status == 'equivalent'
            existing = [c for c in variable.units if c.status == MetadataStatus.VALID and isinstance(c.value,str)]
            conflict = any(unit_equivalence(c.value, row['units'])['status'] == 'incompatible' for c in existing)
            claim = Claim(value=row['units'], status=MetadataStatus.VALID if valid else MetadataStatus.UNKNOWN, provenance=provenance,
                          conflict=conflict, semantic_validation={'confidence':'explicit product table','udunits_status':unit_status})
            if add(variable.units, claim): counts['units_added' if valid else 'unit_unknown_added'] += 1
            if conflict: counts['unit_conflicts'] += 1
        # The manual explicitly states the SST output can be hourly while its
        # content updates daily. A selectable timestamp alone is never used.
        note = scrub(row['notes'], secrets)
        if not contains_redaction(note) and re.search(r'\beg\s+hourly\b', note, re.I):
            claim = Claim(value='PT1H', status=MetadataStatus.VALID, provenance=provenance,
                          semantic_validation={'conditional_nominal':True, 'basis':'explicit example in product notes', 'source_note':note, 'actual_availability':'unknown'})
            if add(variable.temporal.resolutions, claim): counts['nominal_resolution_added'] += 1
    return counts


def parameter_rows(raw, table_indices):
    """Read explicit CDS identifier/GRIB identity columns from selected tables."""
    parser = _Tables(); parser.feed(raw.decode('utf-8')); rows = []
    for table_index in table_indices:
        if table_index >= len(parser.tables): continue
        table = parser.tables[table_index]
        if not table: continue
        header = [value.casefold().strip() for value in table[0]]
        required = ('name', 'units', 'variable name in cds', 'shortname', 'paramid')
        if not all(name in header for name in required): continue
        for row_index, cells in enumerate(table[1:], 1):
            if len(cells) != len(header): continue
            row = dict(zip(header, cells))
            if re.fullmatch(r'[a-z0-9_]+', row['variable name in cds']) and row['paramid'].isdigit() and re.fullmatch(r'[a-zA-Z0-9_]+', row['shortname']):
                rows.append({'identifier':row['variable name in cds'], 'name':row['name'], 'units':row['units'],
                             'shortname':row['shortname'], 'param_id':int(row['paramid']), 'table_index':table_index, 'row_index':row_index})
    return rows


class _Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts = []
    def handle_data(self, data): self.parts.append(data)


def apply_parameters(dataset, raw, source, checksum, retrieved_at, table_indices, parameter_cache, *, secrets=()):
    """Attach independently published parameter identities and units by exact ID."""
    rows = parameter_rows(raw, table_indices); by_variable = {}
    for row in rows: by_variable.setdefault(row['identifier'], []).append(row)
    counts = Counter()
    for variable in dataset.variables:
        matches = by_variable.get(variable.identifier, [])
        if not matches: continue
        # A conflicting table row cannot be resolved by selecting the first.
        if len({(r['param_id'],r['shortname'],r['units']) for r in matches}) != 1:
            counts['ambiguous_parameter_rows'] += 1; continue
        row = matches[0]
        if any(contains_redaction(scrub(row[key], secrets)) for key in ('identifier','name','units','shortname')):
            counts['redacted_parameter_rows_skipped'] += 1; continue
        provenance = Provenance(source=source, checksum=checksum, retrieved_at=retrieved_at,
            path=f"table[{row['table_index']}].row[{row['row_index']}]", method='official product parameter table exact CDS variable identifier', scope='variable:'+variable.identifier)
        alias = {'value': row['shortname'], 'relation': 'parameter_identity', 'status':'valid', 'param_id':row['param_id'], 'provenance':provenance.model_dump(mode='json')}
        aliases = variable.extensions.setdefault('semantic_aliases', [])
        existing_alias = next((item for item in aliases if item == alias), None)
        if existing_alias is None: aliases.append(alias); counts['parameter_aliases_added'] += 1
        else: alias = existing_alias
        unit = row['units']; validity = unit_equivalence(unit,unit)['status'] if unit else 'unknown'
        if unit:
            conflict = any(unit_equivalence(c.value,unit)['status']=='incompatible' for c in variable.units if c.status == MetadataStatus.VALID and isinstance(c.value,str))
            claim = Claim(value=unit,status=MetadataStatus.VALID if validity=='equivalent' else MetadataStatus.UNKNOWN,
                          provenance=provenance, conflict=conflict, semantic_validation={'udunits_status':validity,'param_id':row['param_id']})
            if all(c.model_dump_json()!=claim.model_dump_json() for c in variable.units):
                variable.units.append(claim); counts['parameter_units_added' if validity=='equivalent' else 'parameter_units_unknown'] += 1
        url = f"https://codes.ecmwf.int/parameter-database/api/v1/param/{row['param_id']}/"
        parameter = parameter_cache.json(url, fetch=False)
        if not isinstance(parameter,dict) or parameter.get('id') != row['param_id'] or not parameter.get('published') or parameter.get('retired'):
            continue
        if parameter.get('shortname') != row['shortname']:
            alias['status'] = 'unknown'; counts['parameter_alias_conflicts'] += 1; continue
        description = parameter.get('description')
        if isinstance(description,str) and description.strip():
            parser = _Text(); parser.feed(description); text = scrub(' '.join(' '.join(parser.parts).split()), secrets)
            if contains_redaction(text): counts['redacted_descriptions_skipped'] += 1; continue
            source_meta = parameter_cache.sources.get(url,{})
            param_provenance = Provenance(source=url, checksum=source_meta.get('sha256'), retrieved_at=source_meta.get('retrieved_at'),
                path='description', method='ECMWF parameter database by documented parameter ID', scope='variable:'+variable.identifier)
            claim = Claim(value=text,status=MetadataStatus.VALID,provenance=param_provenance,
                          semantic_validation={'param_id':row['param_id'],'binding_source':source,'binding_checksum':checksum})
            if all(c.model_dump_json()!=claim.model_dump_json() for c in variable.descriptions):
                variable.descriptions.append(claim); counts['parameter_descriptions_added'] += 1
    return counts
