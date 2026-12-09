"""CDS metadata API adapter."""
from dataskunk.explorer.providers.ecmwf_api import ECMWFAdapter


class CDSAdapter(ECMWFAdapter):
    def __init__(self, credentials, limiter, client_kind="datastores"):
        super().__init__("cds", credentials, limiter, client_kind)
