"""Add browser security headers to every HTTP response."""

from typing import Final

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import get_settings

# JSON responses never load scripts, styles, or frames.
API_POLICY: Final = "default-src 'none'; frame-ancestors 'none'"
# Swagger UI and ReDoc are HTML pages that FastAPI builds with an inline start-up script and
# assets from jsDelivr, ReDoc's fonts from Google Fonts, and favicons from FastAPI's site. They
# show only this API's own schema, so 'unsafe-inline' is accepted on these pages only.
DOCS_POLICY: Final = "; ".join(
    [
        "default-src 'none'",
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net",
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly",
        "connect-src 'self'",
        "worker-src 'self' blob:",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    ]
)
HSTS: Final = "max-age=31536000; includeSubDomains"
_COMMON_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def is_docs_path(path: str) -> bool:
    """Report whether a path serves the interactive documentation or its schema."""

    return path in {"/docs", "/redoc", "/openapi.json"} or path.startswith("/docs/")


class SecurityHeadersMiddleware:
    """Set security headers on each response, including errors and streamed answers."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the ASGI application."""

        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Add the headers when the response starts, without buffering the body."""

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        policy = DOCS_POLICY if is_docs_path(scope["path"]) else API_POLICY
        # HSTS is only meaningful over HTTPS, which Vercel always serves.
        strict_transport = get_settings().serverless

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _COMMON_HEADERS.items():
                    headers[name] = value
                headers["Content-Security-Policy"] = policy
                if strict_transport:
                    headers["Strict-Transport-Security"] = HSTS
            await send(message)

        await self.app(scope, receive, send_with_headers)
