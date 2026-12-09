"""Provider adapters behind the common enrichment interface."""
from dataskunk.explorer.enrichment import ads, cds, cmems

STRATEGIES = {"cds": cds, "ads": ads, "cmems": cmems}


def strategy(provider):
    try:
        return STRATEGIES[provider]
    except KeyError as error:
        raise ValueError(f"Unsupported provider: {provider}") from error
