"""The whole app on one port: the built site, and the API under ``/api``.

    uvicorn --factory app.server:create_server --port 8020

With ``JOBAPPLY_PUBLIC_URL`` set to an address other than this computer, every
request must carry Cloudflare Access's signature (:mod:`app.access_guard`) and
the app does not start without the settings to check it. Without it, only
addresses of this computer are answered.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .access_guard import HEALTH_PATH, AccessGuard, load_settings
from .data_root import project_root
from .public_address import API_PREFIX

SITE_DIR_ENV = "JOBAPPLY_SITE_DIR"
SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
)


class Site(StaticFiles):
    """The built site. A page address gets ``index.html``, which shows it."""

    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            # A missing script must stay missing: HTML in its place would fail
            # in a way that hides the reason.
            if exc.status_code != 404 or path.startswith("assets/") or Path(path).suffix:
                raise
            path = "index.html"
            response = await super().get_response(path, scope)
        # File names in assets/ change with their content; the page naming
        # them must be asked for each time.
        response.headers["cache-control"] = (
            "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        )
        return response


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", [])}
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        *(h for h in SECURITY_HEADERS if h[0] not in present),
                    ],
                }
            await send(message)

        await self.app(scope, receive, with_headers if scope["type"] == "http" else send)


def site_dir() -> Path:
    configured = os.environ.get(SITE_DIR_ENV, "").strip()
    return Path(configured) if configured else project_root() / "frontend" / "dist"


def create_server(site: Optional[Path] = None, find_key=None):
    access = load_settings()  # first: nothing starts without it
    from .main import app as api

    folder = site or site_dir()
    if not (folder / "index.html").is_file():
        raise RuntimeError(f"No built site in {folder}. Run: make build")

    @asynccontextmanager
    async def lifespan(_app):
        # A mounted app's own startup does not run by itself.
        async with api.router.lifespan_context(api):
            yield

    async def health(_request):
        return JSONResponse({"status": "ok"})

    app = Starlette(
        routes=[
            Route(HEALTH_PATH, health),
            Mount(API_PREFIX, api),
            Mount("/", Site(directory=folder, html=True)),
        ],
        lifespan=lifespan,
    )
    if access is not None:
        guarded = AccessGuard(app, access, find_key)
    else:
        guarded = TrustedHostMiddleware(app, allowed_hosts=["localhost", "127.0.0.1"])
    return SecurityHeaders(guarded)
