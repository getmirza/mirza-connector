"""Bearer-token verification against USSO's JWKS."""

import asyncio
import logging

import jwt
from mcp.server.auth.provider import AccessToken

logger = logging.getLogger(__name__)

_ALGORITHMS = ["RS256", "ES256", "EdDSA"]


class UssoTokenVerifier:
    """Verify USSO-issued JWT access tokens (signature and expiry).

    The verified token is kept on ``AccessToken.token`` so tools can forward it
    to ai-toolkit, which authorises and bills the same user.
    """

    def __init__(self, usso_base_url: str) -> None:
        """Create a verifier that reads keys from the USSO JWKS endpoint."""
        self._jwks = jwt.PyJWKClient(
            f"{usso_base_url}/.well-known/jwks.json", cache_keys=True, lifespan=3600
        )

    def _decode(self, token: str) -> dict:
        key = self._jwks.get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            key.key,
            algorithms=_ALGORITHMS,
            options={"require": ["exp"], "verify_aud": False},
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return the access token when valid, otherwise None."""
        try:
            claims = await asyncio.to_thread(self._decode, token)
        except jwt.PyJWTError:
            return None
        except Exception:
            logger.exception("JWKS lookup failed")
            return None
        scope = claims.get("scope") or ""
        scopes = scope.split() if isinstance(scope, str) else list(scope)
        client_id = claims.get("azp") or claims.get("client_id") or "usso"
        return AccessToken(
            token=token,
            client_id=str(client_id),
            scopes=scopes,
            expires_at=int(claims["exp"]),
        )
