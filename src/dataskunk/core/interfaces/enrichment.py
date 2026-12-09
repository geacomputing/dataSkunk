"""Minimal interface implemented by provider enrichment adapters."""
from typing import Any, Protocol


class EnrichmentStrategy(Protocol):
    def enrich(self, document: dict[str, Any], url: str, cache: Any) -> list[dict[str, Any]]: ...
