from __future__ import annotations

import base64
import hashlib
import os
from datetime import UTC, datetime

WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PROFILE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0"


def password_digest(nonce: bytes, created: str, password: str) -> str:
    return base64.b64encode(
        hashlib.sha1(nonce + created.encode() + password.encode()).digest()  # noqa: S324 - ONVIF mandates SHA-1
    ).decode()


def security_header(
    user: str, password: str, *, nonce: bytes | None = None, created: str | None = None
) -> str:
    nonce = os.urandom(16) if nonce is None else nonce
    created = created or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        f'<Security xmlns="{WSSE}" xmlns:wsu="{WSU}"><UsernameToken>'
        f"<Username>{user}</Username>"
        f'<Password Type="{PROFILE}#PasswordDigest">'
        f"{password_digest(nonce, created, password)}</Password>"
        f'<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/'
        f'oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode()}</Nonce>"
        f"<wsu:Created>{created}</wsu:Created></UsernameToken></Security>"
    )
