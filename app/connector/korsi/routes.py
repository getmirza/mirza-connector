"""HTTP endpoints Korsi calls on the Mirza plugin (see korsi-plugin.yaml)."""

import logging

from korsi_plugin import SIGNATURE_HEADER, KorsiError, KorsiPlugin, RequestRejected
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

log = logging.getLogger(__name__)


def lifecycle_endpoint(plugin: KorsiPlugin):
    """``POST {base_url}/korsi/lifecycle``: Korsi installs or removes the plugin."""

    async def lifecycle(request: Request) -> Response:
        body = await request.body()
        try:
            result = await plugin.lifecycle(body, request.headers.get(SIGNATURE_HEADER))
        except RequestRejected as exc:
            log.warning("korsi lifecycle rejected: %s %s", exc.status, exc.code)
            return JSONResponse(
                {"code": exc.code, "detail": str(exc)}, status_code=exc.status
            )
        except KorsiError as exc:
            # Korsi did not confirm the credential (down or refused): keep nothing,
            # answer an error so Korsi delivers ``installed`` again.
            log.warning("korsi lifecycle unconfirmed: %r", exc)
            return JSONResponse({"detail": "korsi_unconfirmed"}, status_code=502)
        log.info(
            "korsi lifecycle: status=%s installation=%s",
            result.status,
            result.installation_id,
        )
        return JSONResponse({"status": result.status})

    return lifecycle
