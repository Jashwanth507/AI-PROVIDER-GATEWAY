"""Google ID-token verification for "Sign in with Google".

The browser obtains an ID token (JWT) from Google Identity Services using the
public client id; the backend verifies it with Google's tokeninfo endpoint and
checks audience, issuer and verified email before issuing a gateway JWT.

No client secret is involved in this flow. The client id is public.
"""

from __future__ import annotations

import httpx

from app.core.config import settings

TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
VALID_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


class GoogleNotConfigured(Exception):
    """GOOGLE_CLIENT_ID is not set on the server."""


class GoogleAuthError(Exception):
    """The Google credential is invalid or not usable for login."""


async def verify_google_credential(
    credential: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict:
    """Return the verified token claims (email, aud, iss, ...)."""
    if not settings.google_client_id:
        raise GoogleNotConfigured("GOOGLE_CLIENT_ID is not configured")
    if not credential or len(credential) < 20:
        raise GoogleAuthError("Missing or malformed credential")

    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            response = await client.get(TOKENINFO_URL, params={"id_token": credential})
    except httpx.HTTPError as exc:
        raise GoogleAuthError("Could not reach Google token verification") from exc

    if response.status_code != 200:
        raise GoogleAuthError("Google rejected the credential")
    try:
        payload = response.json()
    except ValueError as exc:
        raise GoogleAuthError("Google returned an invalid response") from exc

    if payload.get("aud") != settings.google_client_id:
        raise GoogleAuthError("Token audience mismatch")
    if payload.get("iss") not in VALID_ISSUERS:
        raise GoogleAuthError("Invalid token issuer")
    if str(payload.get("email_verified", "")).lower() != "true":
        raise GoogleAuthError("Google email is not verified")
    if not payload.get("email"):
        raise GoogleAuthError("Google token has no email")
    return payload
