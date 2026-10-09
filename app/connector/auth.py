"""Bearer-token verification against USSO's JWKS."""

import asyncio
import logging

import jwt
from mcp.server.auth.provider import AccessToken

logger = logging.getLogger(__name__)

_ALGORITHMS = ["RS256", "ES256", "EdDSA"]
# USSO sets ``aud`` to the OAuth client id. Clients registered through
# /oauth/register (and other admin-created clients) get ``uc_`` ids, so this
# rejects session tokens and tokens minted for first-party apps such as
# mirza-flow, which this connector must not accept.
_CLIENT_AUDIENCE_PREFIX = "uc_"


class UssoTokenVerifier:
    """Verify USSO OAuth access tokens issued to registered agent clients.

    The verified token is kept on ``AccessToken.token`` so tools can forward it
    to ai-toolkit, which authorises and bills the same user.
    """

    def __init__(self, usso_base_url: str) -> None:
        """Create a verifier that reads keys from the USSO JWKS endpoint."""
        self._issuer = usso_base_url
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
        if claims.get("token_type") != "access" or not any(
            a.startswith(_CLIENT_AUDIENCE_PREFIX) for a in audiences
        ):
            raise jwt.InvalidAudienceError("Token was not issued to an OAuth client")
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
