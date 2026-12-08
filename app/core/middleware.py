import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from app.core.errors import error_response

logger = logging.getLogger("eduledger")


async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Give every request a server-generated id and turn unexpected errors into a safe 500."""
    request_id = uuid.uuid4().hex
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "unhandled_exception request_id=%s %s %s",
            request_id,
            request.method,
            request.url.path,
            extra={"request_id": request_id},
        )
        response = error_response(
            500, "INTERNAL_ERROR", f"Something went wrong. Quote request id {request_id}."
        )
    response.headers["X-Request-ID"] = request_id
    return response
