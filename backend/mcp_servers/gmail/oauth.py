"""
Gmail OAuth helper — encrypts/decrypts tokens stored in Connector table.

Token encryption: Fernet with key derived from JWT_SECRET + fixed salt.
Never use JWT_SECRET directly as a symmetric key.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

# Fixed salt — changing this invalidates all stored tokens
_CONNECTOR_SALT = b"caro-connector-token-v1"

# Legacy Gmail-only scopes (kept for backward compat with existing connectors)
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
]

# Unified Google scopes — covers Gmail + Calendar in a single OAuth consent.
# openid / userinfo scopes are always returned by Google regardless; include
# them here so oauthlib's scope-change check doesn't raise a Warning.
GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]


def _derive_key(jwt_secret: str) -> bytes:
    """Derive a Fernet key from JWT_SECRET + fixed salt via PBKDF2."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_CONNECTOR_SALT,
        iterations=100_000,
    )
    return base64.urlsafe_b64encode(kdf.derive(jwt_secret.encode()))


def _get_jwt_secret() -> str:
    """Read JWT_SECRET from pydantic settings (preferred) or os.environ (fallback)."""
    # Pydantic Settings loads .env but doesn't put values into os.environ.
    # Import here to avoid circular imports from mcp_servers package.
    try:
        from caro.config import get_settings  # type: ignore[import-not-found]

        return get_settings().jwt_secret
    except Exception:
        # Fallback for tests / scripts that run outside the FastAPI app
        return os.environ["JWT_SECRET"]


def encrypt_token(token_data: dict[str, Any]) -> str:
    """Encrypt a token dict to a Fernet-encrypted string."""
    key = _derive_key(_get_jwt_secret())
    f = Fernet(key)
    plaintext = json.dumps(token_data).encode()
    return f.encrypt(plaintext).decode()


def decrypt_token(encrypted: str) -> dict[str, Any]:
    """Decrypt a Fernet-encrypted token string to a dict."""
    key = _derive_key(_get_jwt_secret())
    f = Fernet(key)
    plaintext = f.decrypt(encrypted.encode())
    return json.loads(plaintext)  # type: ignore[no-any-return]


def build_oauth_flow(
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    scopes: list[str] | None = None,
) -> Any:
    """Build a Google OAuth2 flow.

    Pass ``scopes`` to override the default Gmail scopes (e.g. for Calendar).
    """
    from google_auth_oauthlib.flow import Flow  # type: ignore[import-untyped]

    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=scopes if scopes is not None else GMAIL_SCOPES,
        redirect_uri=redirect_uri,
        # Confidential client (we hold client_secret), so PKCE is not required.
        # authorize and callback are separate requests and the PKCE code_verifier
        # isn't persisted between them, which otherwise causes
        # "invalid_grant: Missing code verifier" at token exchange.
        autogenerate_code_verifier=False,
    )
