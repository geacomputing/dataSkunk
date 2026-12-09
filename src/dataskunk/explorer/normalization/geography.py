"""Conservative normalization of geographic bounding-box conventions."""
from __future__ import annotations

import math

from dataskunk.core.models.metadata import Claim, MetadataStatus


def normalize_bbox(value):
    """Return a derived WGS84 envelope, or None when ambiguous/invalid.

    Longitude endpoints may use -180..180 or 0..360. Full longitude must be
    recognized before modulo conversion. Equal endpoints are ambiguous.
    """
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
        value = value[0]
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
        return None
    west, south, east, north = value
    # Treat only sub-nanodegree overshoot as floating-point representation
    # noise. The original source remains an invalid, preserved claim.
    tolerance = 1e-9
    if not (-90-tolerance <= south < north <= 90+tolerance): return None
    south = max(-90.0, south); north = min(90.0, north)
    if south >= north: return None
    if not (-180 <= west <= 360 and -180 <= east <= 360): return None
    if west == east: return None
    if east - west == 360:
        return [-180.0, south, 180.0, north]
    if west - east == 360: return None
    # Mixed-sign values beyond 180 or spans over a full circle are ambiguous.
    if abs(east - west) > 360 or (min(west, east) < 0 and max(west, east) > 180): return None
    if -180 <= west <= 180 and -180 <= east <= 180:
        return [west, south, east, north]
    if not (0 <= west <= 360 and 0 <= east <= 360): return None
    def signed(lon): return (lon + 180) % 360 - 180
    return [signed(west), south, signed(east), north]


def derived_bbox_claims(claims):
    derived = []
    for original in claims:
        normalized = normalize_bbox(original.value)
        if original.status != MetadataStatus.INVALID or normalized is None or original.conflict: continue
        raw = original.value[0] if isinstance(original.value, list) and len(original.value) == 1 else original.value
        if isinstance(raw, (tuple, list)) and (raw[0] > 180 or raw[2] > 180 or raw[1] < -90 or raw[3] > 90):
            derived.append(Claim(value=normalized, status=MetadataStatus.VALID,
                provenance=original.provenance.model_copy(update={"origin": "derived", "method": "WGS84 longitude convention or sub-nanodegree latitude tolerance normalization"}),
                validation_detail="Derived from published longitude convention; original claim retained"))
    return derived
