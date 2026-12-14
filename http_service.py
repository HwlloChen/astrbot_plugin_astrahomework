"""aiohttp owns HTTP parsing, persistence, framing and file response semantics."""

import asyncio
from pathlib import Path

from aiohttp import HttpVersion11, web

from .pdf_validation import MAX_PDF_BYTES
from .proxy_protocol import ProxyV2Site, is_loopback
from .webui import SHARE_HEADERS

# Deliberately independent of the plugin ID: deployed Android clients fix this prefix.
BASE = "/api/plugin/astrahomework"
ASSETS = Path(__file__).parent / "webui" / "assets"
# Deliberately not add_static(): templates, source and data are never public.
ASSET_TYPES = {
    "share.css": "text/css",
    "share.js": "text/javascript",
    "whiteboard.js": "text/javascript",
    "endfield.css": "text/css",
    "fonts/Saira.ttf": "font/ttf",
    "contours/contour-a.svg": "image/svg+xml",
    "contours/contour-b.svg": "image/svg+xml",
    "glightbox.min.js": "text/javascript",
    "glightbox.min.css": "text/css",
    "katex.min.js": "text/javascript",
    "katex.min.css": "text/css",
    **{
        f"fonts/KaTeX_{face}.{extension}": mime
        for face in (
            "AMS-Regular",
            "Caligraphic-Bold",
            "Caligraphic-Regular",
            "Fraktur-Bold",
            "Fraktur-Regular",
            "Main-Bold",
            "Main-BoldItalic",
            "Main-Italic",
            "Main-Regular",
            "Math-BoldItalic",
            "Math-Italic",
            "SansSerif-Bold",
            "SansSerif-Italic",
            "SansSerif-Regular",
            "Script-Regular",
            "Size1-Regular",
            "Size2-Regular",
            "Size3-Regular",
            "Size4-Regular",
            "Typewriter-Regular",
        )
        for extension, mime in (
            ("woff2", "font/woff2"),
            ("woff", "font/woff"),
            ("ttf", "font/ttf"),
        )
    },
}
UPLOAD_TIMEOUT = 120


async def authenticated_expect(request):
    """Reject unauthorized uploads BEFORE acknowledging Expect: 100-continue."""
    if request.version != HttpVersion11:
        raise web.HTTPExpectationFailed(text="Expect requires HTTP/1.1")
    if request.headers.get("Expect", "").lower() != "100-continue":
        raise web.HTTPExpectationFailed(text="Unsupported expectation")
    request.app[API].require_auth(request)
    if request.content_length and request.content_length > MAX_PDF_BYTES + 1024 * 1024:
        raise web.HTTPRequestEntityTooLarge(
            max_size=MAX_PDF_BYTES + 1024 * 1024, actual_size=request.content_length
        )
    await request.writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
    request.writer.output_size = 0


@web.middleware
async def request_policy(request, handler):
    # Bound upload wall time (including slow/chunked senders), not PDF/model jobs.
    if request.path == f"{BASE}/upload" and request.method == "POST":
        request.app[API].require_auth(request)
        if (
            request.content_length
            and request.content_length > MAX_PDF_BYTES + 1024 * 1024
        ):
            raise web.HTTPRequestEntityTooLarge(
                max_size=MAX_PDF_BYTES + 1024 * 1024, actual_size=request.content_length
            )
        try:
            async with asyncio.timeout(UPLOAD_TIMEOUT):
                return await handler(request)
        except TimeoutError as exc:
            raise web.HTTPRequestTimeout(text="Upload timed out") from exc
    return await handler(request)


async def asset(request):
    name = request.match_info["name"]
    if name not in ASSET_TYPES:
        raise web.HTTPNotFound()
    path = ASSETS / name
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        raise web.HTTPNotFound()
    return web.FileResponse(
        path,
        headers={
            **SHARE_HEADERS,
            "Content-Type": ASSET_TYPES[name],
        },
    )


API = web.AppKey("homework_api", object)


def create_app(api):
    """Application factory usable by the listener, reverse proxies and test servers."""
    app = web.Application(
        client_max_size=MAX_PDF_BYTES + 1024 * 1024,
        middlewares=[request_policy],
    )
    app[API] = api
    app.add_routes(
        [
            web.get(f"{BASE}/health", api.health),
            web.post(f"{BASE}/upload", api.upload, expect_handler=authenticated_expect),
            web.get(f"{BASE}/tasks/{{id}}", api.task_status),
            web.get(f"{BASE}/config", api.configuration),
            web.get("/share/assets/{name:(?:fonts|contours)/[^/]+|[^/]+}", asset),
            web.get("/share/{key}", api.share),
            web.post("/share/{key}/opened", api.opened),
            web.get("/share/{key}/whiteboard", api.whiteboard),
            web.get("/share/{key}/pdf", api.pdf),
            web.get("/share/{key}/image/{page}", api.image),
        ]
    )
    return app


class HttpService:
    """Explicit bounded listener lifecycle; aiohttp drains handlers on cleanup."""

    def __init__(self, api):
        self.api = api
        self.runner = None
        self.site = None

    async def start(self):
        if self.runner is not None:
            return
        host = str(self.api.config.get("bind_host", "127.0.0.1")).strip()
        port = int(self.api.config.get("port", 59178))
        if not host or not 1 <= port <= 65535:
            raise ValueError("Invalid homework API bind address or port")
        proxy_version = self.api.config.get("proxy_protocol_version", "disabled")
        if proxy_version not in ("disabled", "v2"):
            raise ValueError("proxy_protocol_version must be disabled or v2")
        if proxy_version == "v2" and not is_loopback(host):
            raise ValueError(
                "PROXY v2 requires a literal loopback bind_host (127.0.0.1 or ::1)"
            )
        runner = web.AppRunner(
            create_app(self.api),
            keepalive_timeout=30,
            shutdown_timeout=10,
            max_line_size=8190,
            max_field_size=8190,
            max_headers=64,
            # Do not expand compressed request bodies beyond streaming size checks.
            auto_decompress=False,
            handler_cancellation=True,
        )
        try:
            await runner.setup()
            site = (
                ProxyV2Site(runner, host, port)
                if proxy_version == "v2"
                else web.TCPSite(runner, host, port, backlog=128)
            )
            await site.start()
        except BaseException:
            await runner.cleanup()
            raise
        self.runner, self.site = runner, site

    async def stop(self):
        if self.runner is not None:
            try:
                await self.runner.cleanup()
            finally:
                self.runner = self.site = None
