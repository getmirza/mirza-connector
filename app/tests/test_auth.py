"""Token verification against a locally generated signing key."""

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from connector.auth import UssoTokenVerifier

ISSUER = "https://sso.example.test"
RESOURCE = "https://example.test/mcp"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _verifier() -> UssoTokenVerifier:
    verifier = UssoTokenVerifier(ISSUER, RESOURCE)
    verifier._jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key())
    )
    return verifier


def _token(key=KEY, **overrides) -> str:
    claims = {
        "iss": ISSUER,
        "aud": ["uc_agent123", RESOURCE],
        "token_type": "access",
        "exp": int(time.time()) + 600,
        "scopes": ["openid", "read"],
        "client_id": "uc_agent123",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


async def test_accepts_oauth_client_token_and_reads_scopes() -> None:
    access = await _verifier().verify_token(_token())
    assert access is not None
    assert access.client_id == "uc_agent123"
    assert access.scopes == ["openid", "read"]


@pytest.mark.parametrize(
    "token",
    [
        _token(key=OTHER_KEY),
        _token(exp=int(time.time()) - 10),
        _token(iss="https://evil.example"),
        _token(iss=None),
        _token(aud=None),
        _token(aud="mirza-flow"),
        _token(aud="uc_agent123"),
        _token(aud=["uc_agent123", "https://other.example/mcp"]),
        _token(token_type="refresh"),
        "not-a-jwt",
    ],
)
async def test_rejects_untrusted_tokens(token: str) -> None:
    assert await _verifier().verify_token(token) is None
