"""Normalize source claims without assuming every variable shares one grid."""
from __future__ import annotations

import json
from pathlib import Path

from dataskunk.core.models.metadata import Axis, Claim, Dataset, MetadataStatus, Product, Provenance, Provider, Spatial, Temporal, Variable
from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.normalization.classification import classify
from dataskunk.explorer.normalization.geography import derived_bbox_claims
from dataskunk.explorer.normalization.science import axis_resolution, unit_equivalence, vertical_kind


def status(value):
    return {"explicit_valid": MetadataStatus.VALID, "explicit_invalid": MetadataStatus.INVALID, "missing": MetadataStatus.MISSING, "not_applicable": MetadataStatus.NOT_APPLICABLE}.get(value, MetadataStatus.UNKNOWN)


def normalize(entry, doc, sources):
    source_url = entry["source_url"]
    by_cache = {digest(url.encode()) + ".json": url for url in sources}
    claims = {}
    for field, base in entry["baseline"].items():
        evidence = json.loads(base["provenance"])
        claims[field] = []
        for value in evidence:
            path = value.get("source") or ""
            url = by_cache.get(Path(path).name, source_url)
            source = sources.get(url, {})
            claims[field].append(Claim(value=value.get("value"), status=status(base["status"]), provenance=Provenance(source=url, path=value.get("path"), checksum=source.get("sha256"), retrieved_at=source.get("retrieved_at"), method="baseline audit extraction"), validation_detail=base.get("reason")))
        if not evidence:
            claims[field].append(Claim(status=status(base["status"]), provenance=Provenance(source=source_url), validation_detail=base.get("reason")))
    for candidate in entry["candidates"]:
        source = sources.get(candidate["source_endpoint"], {})
        checksum = None if candidate.get("source_checksum_unavailable") else source.get("sha256")
        claims.setdefault(candidate["field"], []).append(Claim(value=candidate["value"], status=status(candidate["validation_status"]), provenance=Provenance(source=candidate["source_endpoint"], path=candidate["extraction_method"], retrieved_at=candidate.get("retrieval_timestamp"), checksum=checksum, method=candidate["extraction_method"], origin=candidate["value_origin"], scope=candidate["scope"]), conflict=candidate["conflict"], validation_detail=candidate.get("validation_detail"), semantic_validation=candidate.get("cf_validation") or {}))
    # Keep the source claim and its original validation; publish a separate
    # derived envelope only when the longitude convention is unambiguous.
    claims.setdefault("bounding_box", []).extend(derived_bbox_claims(claims.get("bounding_box", [])))
    props = doc.get("properties") or {}
    dimensions = props.get("cube:dimensions") or doc.get("cube:dimensions") or {}
    dimensions_path = "properties.cube:dimensions" if props.get("cube:dimensions") else "cube:dimensions"
    axes = {}
    for name, value in dimensions.items():
        if not isinstance(value, dict): continue
        axes[name] = Axis(name=name, kind=value.get("type"), axis=value.get("axis"), values=value.get("values"), extent=value.get("extent"), unit=value.get("unit"), step=value.get("step"), reference_system=value.get("reference_system"), standard_name=value.get("standard_name"), positive=value.get("positive"), provenance=Provenance(source=source_url, path=f"{dimensions_path}.{name}", checksum=sources.get(source_url, {}).get("sha256")), extensions={k:v for k,v in value.items() if k not in {"type", "axis", "values", "extent", "unit", "step", "reference_system", "standard_name", "positive"}})
    spatial_axes = [a for a in axes.values() if a.axis in {"x", "y"}]
    temporal_axes = [a for a in axes.values() if a.kind == "temporal" or a.axis == "t"]
    vertical_axes = [a for a in axes.values() if a.axis == "z"]
    for axis in axes.values():
        if axis.axis == "z": axis.vertical_interpretation = vertical_kind(axis)
        if axis.step is not None: axis.normalized_step = axis_resolution(axis)
    variables = []
    cube = props.get("cube:variables") or doc.get("cube:variables") or {}
    cube_path = "properties.cube:variables" if props.get("cube:variables") else "cube:variables"
    for name, value in cube.items():
        if not isinstance(value, dict): continue
        dims = value.get("dimensions") if isinstance(value.get("dimensions"), list) else []
        def claim(key, val):
            return Claim(value=val, status=MetadataStatus.VALID, provenance=Provenance(source=source_url, path=f"{cube_path}.{name}.{key}", checksum=sources.get(source_url, {}).get("sha256"), scope=f"variable:{name}"))
        unit_key = next((key for key in ("unit", "units") if value.get(key)), None)
        standard_key = next((key for key in ("standardName", "standard_name") if value.get(key)), None)
        description_key = next((key for key in ("name", "description") if value.get(key)), None)
        units = [claim(unit_key, value[unit_key])] if unit_key else []
        standard = [claim(standard_key, value[standard_key])] if standard_key else []
        if standard:
            standard[0].semantic_validation = next((check for check in entry.get("cf_standard_name_checks", []) if check.get("variable") == name), {})
        desc = [claim(description_key, value[description_key])] if description_key else []
        for c in entry["candidates"]:
            if c["scope"] != "variable:" + name: continue
            claim_obj = next((x for x in claims.get(c["field"], []) if x.provenance.source == c["source_endpoint"] and x.provenance.path == c["extraction_method"] and x.provenance.scope == c["scope"] and x.value == c["value"]), None)
            if claim_obj:
                if c["field"] == "variable_units": units.append(claim_obj)
                if c["field"] == "cf_standard_names": standard.append(claim_obj)
                if c["field"] == "variable_descriptions": desc.append(claim_obj)
        validation = standard[0].semantic_validation if standard else {}
        observed_unit = units[0].value if units and isinstance(units[0].value, str) else None
        unit_check = unit_equivalence(observed_unit, validation.get("canonical_units"), modifier=validation.get("modifier"), cell_methods=value.get("cell_methods"))
        variables.append(Variable(identifier=name, identifier_provenance=[Provenance(source=source_url, path=f"{cube_path}.{name}", checksum=sources.get(source_url, {}).get("sha256"), scope=f"variable:{name}")], units=units, standard_names=standard, descriptions=desc, dimension_names=dims, spatial=Spatial(axes=[a for a in spatial_axes if a.name in dims]), temporal=Temporal(axes=[a for a in temporal_axes if a.name in dims]), vertical=[a for a in vertical_axes if a.name in dims], unit_validation=unit_check, extensions=value))
    known = {v.identifier for v in variables}
    for c in claims.get("variables", []):
        if c.provenance.scope == "dataset" and isinstance(c.value, list):
            for name in c.value:
                if isinstance(name, str) and name not in known:
                    variables.append(Variable(identifier=name, identifier_provenance=[c.provenance], extensions={"meaning": "provider request option"})); known.add(name)
    product_id = doc.get("collection")
    product_claims = {key: [c for c in value if c.provenance.scope == "product"] for key,value in claims.items() if any(c.provenance.scope == "product" for c in value)}
    def dataset_claims(field):
        return [c for c in claims.get(field, []) if c.provenance.scope == "dataset"]
    return Dataset(identifier=entry["identifier"], provider=Provider(identifier=entry["provider"]), product=Product(identifier=product_id, claims=product_claims) if product_id or product_claims else None, versions=dataset_claims("version"), variables=variables, spatial=Spatial(bounding_boxes=dataset_claims("bounding_box"), geometries=dataset_claims("geometry"), crs=dataset_claims("crs"), resolutions=dataset_claims("spatial_resolution"), grid_types=dataset_claims("grid_type"), axes=spatial_axes), temporal=Temporal(extents=dataset_claims("temporal_extent"), resolutions=dataset_claims("temporal_resolution"), axes=temporal_axes), vertical=vertical_axes, access_methods=dataset_claims("access_methods"), request_constraints=dataset_claims("request_constraints"), classifications=classify(doc), claims=claims, extensions={"source_url": source_url, "stac_type": doc.get("type"), "provider_properties": props, "stac_extensions": doc.get("stac_extensions", [])})
