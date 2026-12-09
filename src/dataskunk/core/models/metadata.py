"""Loss-aware common model: claims are never silently collapsed."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Availability(str, Enum):
    UNKNOWN = "unknown"
    DECLARED_AVAILABLE = "declared_available"
    VERIFIED_AVAILABLE = "verified_available"
    CONFIRMED_UNAVAILABLE = "confirmed_unavailable"


class CatalogueStatus(str, Enum):
    UNKNOWN = "unknown"
    LISTED = "listed"
    NOT_LISTED = "not_listed"


class ServiceMetadataStatus(str, Enum):
    UNKNOWN = "unknown"
    PUBLISHED = "published"
    NOT_PUBLISHED_IN_RESPONSE = "not_published_in_response"


class MetadataStatus(str, Enum):
    VALID = "valid"
    INVALID = "invalid"
    MISSING = "missing"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class Provenance(BaseModel):
    source: str | None = None
    path: str | None = None
    retrieved_at: datetime | None = None
    checksum: str | None = None
    method: str | None = None
    origin: str = "explicit"
    scope: str = "dataset"


class Claim(BaseModel):
    value: Any = None
    status: MetadataStatus = MetadataStatus.UNKNOWN
    provenance: Provenance = Field(default_factory=Provenance)
    conflict: bool = False
    validation_detail: str | None = None
    semantic_validation: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_claim_has_value(self):
        if self.status == MetadataStatus.VALID and self.value is None:
            raise ValueError("A valid claim must contain a value")
        return self


class Provider(BaseModel):
    identifier: str
    name: str | None = None


class Product(BaseModel):
    identifier: str | None = None
    claims: dict[str, list[Claim]] = Field(default_factory=dict)


class Axis(BaseModel):
    name: str
    kind: str | None = None
    axis: str | None = None
    values: list[Any] | None = None
    extent: list[Any] | None = None
    unit: str | None = None
    step: Any = None
    reference_system: Any = None
    standard_name: str | None = None
    positive: str | None = None
    vertical_interpretation: dict[str, Any] = Field(default_factory=dict)
    normalized_step: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance = Field(default_factory=Provenance)
    extensions: dict[str, Any] = Field(default_factory=dict)


class Spatial(BaseModel):
    bounding_boxes: list[Claim] = Field(default_factory=list)
    geometries: list[Claim] = Field(default_factory=list)
    crs: list[Claim] = Field(default_factory=list)
    resolutions: list[Claim] = Field(default_factory=list)
    grid_types: list[Claim] = Field(default_factory=list)
    axes: list[Axis] = Field(default_factory=list)


class Temporal(BaseModel):
    extents: list[Claim] = Field(default_factory=list)
    resolutions: list[Claim] = Field(default_factory=list)
    axes: list[Axis] = Field(default_factory=list)


class Variable(BaseModel):
    identifier: str
    identifier_provenance: list[Provenance] = Field(default_factory=list)
    descriptions: list[Claim] = Field(default_factory=list)
    units: list[Claim] = Field(default_factory=list)
    standard_names: list[Claim] = Field(default_factory=list)
    spatial: Spatial = Field(default_factory=Spatial)
    temporal: Temporal = Field(default_factory=Temporal)
    vertical: list[Axis] = Field(default_factory=list)
    availability: Availability = Availability.UNKNOWN
    availability_evidence: list[Claim] = Field(default_factory=list)
    unit_validation: dict[str, Any] = Field(default_factory=dict)
    dimension_names: list[str] = Field(default_factory=list)
    extensions: dict[str, Any] = Field(default_factory=dict)


class Dataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identifier: str
    provider: Provider
    product: Product | None = None
    versions: list[Claim] = Field(default_factory=list)
    variables: list[Variable] = Field(default_factory=list)
    spatial: Spatial = Field(default_factory=Spatial)
    temporal: Temporal = Field(default_factory=Temporal)
    vertical: list[Axis] = Field(default_factory=list)
    access_methods: list[Claim] = Field(default_factory=list)
    request_constraints: list[Claim] = Field(default_factory=list)
    availability: Availability = Availability.UNKNOWN
    availability_evidence: list[Claim] = Field(default_factory=list)
    catalogue_status: CatalogueStatus = CatalogueStatus.UNKNOWN
    catalogue_status_evidence: list[Claim] = Field(default_factory=list)
    declared_retirement: str | None = None
    service_metadata_status: ServiceMetadataStatus = ServiceMetadataStatus.UNKNOWN
    service_availability: Availability = Availability.UNKNOWN
    service_metadata_evidence: list[Claim] = Field(default_factory=list)
    successor_candidates: list[dict[str, Any]] = Field(default_factory=list)
    classifications: list[dict[str, str]] = Field(default_factory=list)
    claims: dict[str, list[Claim]] = Field(default_factory=dict)
    extensions: dict[str, Any] = Field(default_factory=dict)
