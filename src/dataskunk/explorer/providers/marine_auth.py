"""Credential validation against the Marine authentication API.

The pinned Toolbox login routine does not accept a session. This uses its
published endpoint constants and the same token/userinfo flow with an injected
metered session, without persisting or returning the token.
"""
from __future__ import annotations

import time
import requests
from copernicusmarine.core_functions.credentials_utils import (
    COPERNICUS_MARINE_AUTH_SYSTEM_TOKEN_ENDPOINT,
    COPERNICUS_MARINE_AUTH_SYSTEM_USERINFO_ENDPOINT,
)
from copernicusmarine.core_functions.sessions import BearerAuth


def authenticate_marine(username, password, session, *, retries=2):
    if not username or not password: return "credentials_unavailable"
    data = {"client_id": "toolbox", "grant_type": "password", "username": username, "password": password, "scope": "openid profile email"}
    for attempt in range(retries + 1):
        try:
            response = session.post(COPERNICUS_MARINE_AUTH_SYSTEM_TOKEN_ENDPOINT, data=data, timeout=30, allow_redirects=False)
            if response.status_code in {401, 403}: return "authentication_failed"
            if response.status_code == 400:
                try: invalid = response.json().get("error") == "invalid_grant"
                except ValueError: invalid = False
                return "authentication_failed" if invalid else "connection_error"
            if 300 <= response.status_code < 400: return "connection_error"
            response.raise_for_status()
            token = response.json().get("access_token")
            if not isinstance(token, str) or not token: return "connection_error"
            info = session.get(COPERNICUS_MARINE_AUTH_SYSTEM_USERINFO_ENDPOINT, auth=BearerAuth(token), timeout=30, allow_redirects=False)
            if info.status_code in {401, 403}: return "authentication_failed"
            if 300 <= info.status_code < 400: return "connection_error"
            info.raise_for_status()
            user = info.json().get("preferred_username")
            return "authenticated" if isinstance(user, str) and user else "authentication_failed"
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as error:
            code = getattr(getattr(error, "response", None), "status_code", None)
            if attempt >= retries or (code is not None and code not in {408, 429, 500, 502, 503, 504}): return "connection_error"
            time.sleep(0.5 * (2 ** attempt))
        except (ValueError, KeyError, TypeError):
            return "connection_error"
    return "connection_error"
