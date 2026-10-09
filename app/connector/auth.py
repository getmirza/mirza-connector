"""Bearer-token verification against USSO's JWKS."""

import asyncio
import logging

import jwt
from mcp.server.auth.provider import AccessToken

logger = logging.getLogger(__name__)

_ALGORITHMS = ["RS256", "ES256", "EdDSA"]


class UssoTokenVerifier:
    """Verify USSO OAuth access tokens issued for this connector.

    USSO adds the connector URL to ``aud`` of tokens issued to openly registered
    clients (OAUTH_DYNAMIC_CLIENT_AUDIENCES). Session tokens and tokens minted
    for other apps, e.g. mirza-flow, lack it and are rejected.
    The verified token is kept on ``AccessToken.token`` so tools can forward it
    to ai-toolkit, which authorises and bills the same user.
    """

    def __init__(self, usso_base_url: str, resource_url: str) -> None:
        """Create a verifier that reads keys from the USSO JWKS endpoint."""
        self._issuer = usso_base_url
        self._resource = resource_url
        self._jwks = jwt.PyJWKClient(
            f"{usso_base_url}/.well-known/jwks.json", cache_keys=True, lifespan=3600
        )

    def _decode(self, token: str) -> dict:
        key = self._jwks.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=_ALGORITHMS,
            issuer=self._issuer,
            options={
                "require": ["exp", "iss", "aud"],
                "verify_aud": False,
            },
        )
        audience = claims["aud"]
        audiences = [audience] if isinstance(audience, str) else list(audience)
        if claims.get("token_type") != "access" or self._resource not in audiences:
            raise jwt.InvalidAudienceError("Token was not issued for this connector")
        return claims

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return the access token when valid, otherwise None."""
        try:
            claims = await asyncio.to_thread(self._decode, token)
        except jwt.PyJWTError:
            return None
        except Exception:
            logger.exception("JWKS lookup failed")
            return None
        scopes = claims.get("scopes") or []
        return AccessToken(
            token=token,
            client_id=str(claims.get("client_id") or claims["aud"]),
            scopes=[scopes] if isinstance(scopes, str) else list(scopes),
            expires_at=int(claims["exp"]),
        )
