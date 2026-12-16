"""Verify a Google ID token (signature, issuer, expiry and audience) for sign-in."""

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.core.config import GOOGLE_CLIENT_IDS


class InvalidGoogleToken(Exception):
    pass


def verify_google_token(token: str) -> dict:
    """Blocking (fetches Google's public keys): call through `run_in_threadpool`."""
    try:
        claims = id_token.verify_oauth2_token(token, google_requests.Request(), audience=GOOGLE_CLIENT_IDS)
    except ValueError as ex:
        raise InvalidGoogleToken("token rejected") from ex
    if not claims.get("email"):
        raise InvalidGoogleToken("no email in token")
    return claims
