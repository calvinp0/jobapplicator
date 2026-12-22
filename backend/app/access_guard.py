"""Only the owner gets in when the app has a public address.

Cloudflare Access asks people to sign in before a request reaches this
computer, and signs each request it lets through. That signature is checked
here again, so a mistake in the Cloudflare settings, or anything else that can
reach the port, does not open the app.

    JOBAPPLY_ACCESS_TEAM            your team name or <team>.cloudflareaccess.com
    JOBAPPLY_ACCESS_AUD             the application's audience tag
    JOBAPPLY_ACCESS_EMAILS          who may sign in, separated by commas
    JOBAPPLY_ACCESS_SERVICE_TOKENS  client ids of service tokens (optional)

See ``docs/adr/018-one-address-behind-cloudflare-access.md``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

import jwt
from starlette.requests import Request
from starlette.responses import JSONResponse

from .public_address import is_public, public_url

logger = logging.getLogger(__name__)

ASSERTION_HEADER = "cf-access-jwt-assertion"
HEALTH_PATH = "/healthz"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
EXTENSION_ORIGIN = re.compile(r"^(moz|chrome)-extension://[A-Za-z0-9_\-{}.]+$")
CLOCK_LEEWAY_SECONDS = 30


class AccessConfigError(RuntimeError):
    """The app has a public address and nothing to protect it with."""


class AccessDenied(Exception):
    """The request does not prove who sent it."""


class KeysUnavailable(Exception):
    """Cloudflare's public keys could not be read."""


@dataclass(frozen=True)
class AccessSettings:
    issuer: str
    audience: str
    emails: frozenset[str]
    service_tokens: frozenset[str]
    origin: str


@dataclass(frozen=True)
class Visitor:
    email: Optional[str] = None
    service_token: Optional[str] = None


def _values(name: str) -> frozenset[str]:
    return frozenset(v.strip().lower() for v in os.environ.get(name, "").split(",") if v.strip())


def load_settings() -> Optional[AccessSettings]:
    """The settings, or ``None`` when the app is used only on this computer.

    Raises :class:`AccessConfigError` for a public address without complete
    settings, so the app does not start unprotected.
    """
    if not is_public():
        return None
    team = os.environ.get("JOBAPPLY_ACCESS_TEAM", "").strip().lower()
    team = team.removeprefix("https://").rstrip("/").removesuffix(".cloudflareaccess.com")
    audience = os.environ.get("JOBAPPLY_ACCESS_AUD", "").strip()
    emails = _values("JOBAPPLY_ACCESS_EMAILS")
    missing = [
        name
        for name, value in (
            ("JOBAPPLY_ACCESS_TEAM", team),
            ("JOBAPPLY_ACCESS_AUD", audience),
            ("JOBAPPLY_ACCESS_EMAILS", emails),
        )
        if not value
    ]
    if missing:
        raise AccessConfigError(
            f"JOBAPPLY_PUBLIC_URL is set, so {', '.join(missing)} must be set too. "
            "Without them anyone could open the app."
        )
    if not re.fullmatch(r"[a-z0-9-]+", team):
        raise AccessConfigError("JOBAPPLY_ACCESS_TEAM must be a Cloudflare team name")
    return AccessSettings(
        issuer=f"https://{team}.cloudflareaccess.com",
        audience=audience,
        emails=emails,
        service_tokens=_values("JOBAPPLY_ACCESS_SERVICE_TOKENS"),
        origin=public_url() or "",
    )


def cloudflare_keys(issuer: str) -> Callable[[str], object]:
    """Find the key a token was signed with. Cached, and read again for a key
    id it has not seen, which is how Cloudflare's key changes are followed."""
    client = jwt.PyJWKClient(
        f"{issuer}/cdn-cgi/access/certs",
        cache_jwk_set=True,
        lifespan=3600,
        headers={"User-Agent": "jobapply"},
        timeout=10,
    )
    return lambda token: client.get_signing_key_from_jwt(token).key


def identify(token: str, settings: AccessSettings, find_key: Callable[[str], object]) -> Visitor:
    """Who a signed token belongs to. Raises :class:`AccessDenied`."""
    try:
        key = find_key(token)
    except jwt.PyJWKClientConnectionError as exc:
        raise KeysUnavailable(str(exc)) from exc
    except jwt.PyJWTError as exc:
        raise AccessDenied(f"no key for this token: {exc}") from exc
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.audience,
            issuer=settings.issuer,
            leeway=CLOCK_LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise AccessDenied(str(exc)) from exc
    if claims.get("type") != "app":
        raise AccessDenied("not an application token")
    email = str(claims.get("email") or "").strip().lower()
    if email:
        if email in settings.emails:
            return Visitor(email=email)
        raise AccessDenied("this address is not allowed")
    client_id = str(claims.get("common_name") or "").strip().lower()
    if client_id and client_id in settings.service_tokens:
        return Visitor(service_token=client_id)
    raise AccessDenied("no allowed person or service token")


def origin_allowed(method: str, origin: Optional[str], visitor: Visitor, site: str) -> bool:
    """Whether a page at ``origin`` may make this request.

    The sign-in cookie goes along with requests other sites make, so a write
    must come from the app's own pages. Browsers always name the origin of a
    write. Only the extension, which signs in with its own token, may write
    from elsewhere.
    """
    if visitor.service_token:
        return origin is None or origin == site or bool(EXTENSION_ORIGIN.match(origin))
    return method in SAFE_METHODS or origin == site


class AccessGuard:
    """ASGI middleware around the whole app, site and API alike."""

    def __init__(self, app, settings: AccessSettings, find_key: Optional[Callable] = None):
        self.app = app
        self.settings = settings
        self.find_key = find_key or cloudflare_keys(settings.issuer)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # the app has no web sockets
            return None
        request = Request(scope)
        if scope["path"] == HEALTH_PATH:
            return await self.app(scope, receive, send)
        refusal = await self._refusal(request)
        if refusal is None:
            return await self.app(scope, receive, send)
        return await refusal(scope, receive, send)

    async def _refusal(self, request: Request) -> Optional[JSONResponse]:
        tokens = request.headers.getlist(ASSERTION_HEADER)
        if len(tokens) != 1:
            return JSONResponse({"detail": "Sign in to use this app."}, 401)
        try:
            # Reading the keys can wait on the network.
            visitor = await asyncio.to_thread(identify, tokens[0], self.settings, self.find_key)
        except KeysUnavailable:
            logger.warning("could not read Cloudflare's public keys")
            return JSONResponse({"detail": "The sign-in could not be checked. Try again."}, 503)
        except AccessDenied as exc:
            logger.warning("refused a request: %s", exc)
            return JSONResponse({"detail": "You do not have access to this app."}, 403)
        if not origin_allowed(
            request.method, request.headers.get("origin"), visitor, self.settings.origin
        ):
            return JSONResponse({"detail": "This request came from another site."}, 403)
        return None
