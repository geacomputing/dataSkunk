"""Conservative distinctions for scientifically qualified variable claims."""
from __future__ import annotations

import re


QUALIFIERS = {
    'anomaly': r'(?:^|_)(?:anomaly|anom|anomalies)(?:_|$)',
    'uncertainty': r'(?:^|_)(?:uncertainty|error|stderr|std|stdev|variance)(?:_|$)',
    'percentile': r'(?:^|_)(?:percentile\d*|quantile\d*|probability)(?:_|$)',
    'trend': r'(?:^|_)(?:trend|slope)(?:_|$)',
}


def statistical_qualifiers(identifier):
    value = str(identifier).casefold()
    return {name for name, pattern in QUALIFIERS.items() if re.search(pattern, value)}


def comparable_unqualified(variable, requested):
    """A source identifier can warn of a derivative; it cannot prove one.

    Conservatively refuse to confirm an unqualified CF-name query if the
    source identifier explicitly signals an unrequested derivative. This never
    excludes the variable or asserts that the source standard name is wrong.
    """
    return not (statistical_qualifiers(variable.identifier) - statistical_qualifiers(requested))
