"""Conservative distinctions for scientifically qualified variable claims."""
from __future__ import annotations

import re
import math


QUALIFIERS = {
    'anomaly': r'(?:^|_)(?:anomaly|anom|anomalies)(?:_|$)',
    'uncertainty': r'(?:^|_)(?:uncertainty|error|stderr|std|stdev|stddev|variance)(?:_|$)',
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


def height_qualification_supported(variable):
    """A height-marked identifier needs coordinate evidence for generic CF matching."""
    match = re.match(r'^(\d+(?:\.\d+)?)m_', variable.identifier.casefold())
    if not match: return True
    from dataskunk.explorer.normalization.science import convert_coordinate
    expected = float(match.group(1))
    for axis in variable.vertical:
        if (axis.standard_name or '').lower() != 'height' or (axis.positive and axis.positive.lower() != 'up') or not axis.unit: continue
        try:
            if any(math.isclose(convert_coordinate(v,axis.unit,'m'),expected,abs_tol=1e-8) for v in (axis.values or []) if v is not None): return True
        except (ValueError,TypeError,RuntimeError): continue
    return False
