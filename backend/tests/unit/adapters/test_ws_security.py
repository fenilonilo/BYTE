from __future__ import annotations

from app.adapters.onvif.ws_security import password_digest, security_header

NONCE = b"0123456789abcdef"
CREATED = "2026-12-07T10:00:00Z"
DIGEST = "oJxheVqnCkY4RGK/PpsC6ZP1f2o="


def test_digest_is_deterministic() -> None:
    assert password_digest(NONCE, CREATED, "secret") == DIGEST


def test_header_carries_digest_nonce_and_created() -> None:
    h = security_header("admin", "secret", nonce=NONCE, created=CREATED)
    assert f"{DIGEST}</Password>" in h
    assert "MDEyMzQ1Njc4OWFiY2RlZg==" in h
    assert CREATED in h and "<Username>admin</Username>" in h
    assert "secret" not in h
