"""Request authentication.

- /api/v1/* needs the X-Api-Key header (constant-time compare).
- The GitHub webhook has no API key. GitHub signs the raw body with HMAC-SHA256
  (X-Hub-Signature-256), and we check that signature instead.
"""

import hashlib
import hmac

from fastapi import HTTPException, Request

API_KEY_HEADER = "X-Api-Key"
SIGNATURE_HEADER = "X-Hub-Signature-256"
SIGNATURE_PREFIX = "sha256="


async def require_api_key(request: Request) -> None:
    """FastAPI dependency for the /api/v1 routers. Fails closed when no key is set."""
    settings = request.app.state.settings
    expected = settings.api_key
    if expected is None:
        if settings.allow_unauthenticated_dev:
            return
        # A missing key is a setup error. Say so, and let nothing through.
        raise HTTPException(status_code=503, detail="API_KEY is not set on the server")
    given = request.headers.get(API_KEY_HEADER, "")
    # compare_digest takes the same time for any wrong key, so timing tells nothing.
    # The empty check is extra safety: Settings already turns an empty key into None.
    if not given or not hmac.compare_digest(given.encode(), expected.get_secret_value().encode()):
        raise HTTPException(
            status_code=401,
            detail="missing or wrong API key",
            headers={"WWW-Authenticate": API_KEY_HEADER},
        )


def github_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return SIGNATURE_PREFIX + digest


def verify_github_signature(secret: str, body: bytes, header: str | None) -> bool:
    """True only if the header is the HMAC-SHA256 of the exact raw body."""
    if not secret or not header or not header.startswith(SIGNATURE_PREFIX):
        return False  # an empty secret is a key that anyone can sign with
    return hmac.compare_digest(header.encode(), github_signature(secret, body).encode())
