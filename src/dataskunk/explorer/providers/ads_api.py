"""ADS metadata API adapter."""
from dataskunk.explorer.providers.ecmwf_api import ECMWFAdapter


class ADSAdapter(ECMWFAdapter):
    def __init__(self, credentials, limiter, client_kind="datastores"):
        super().__init__("ads", credentials, limiter, client_kind)
