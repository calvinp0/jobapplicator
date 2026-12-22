"""The address the app is used at.

Unset, the app is local: the site runs on Vite's port and the API on its own.
``JOBAPPLY_PUBLIC_URL`` (``https://jobs.example.com``) says both are served
from one address, with the API under ``/api``; see :mod:`app.server`.
"""

from __future__ import annotations

import os
from typing import Optional
from urllib.parse import urlsplit

PUBLIC_URL_ENV = "JOBAPPLY_PUBLIC_URL"
API_PREFIX = "/api"
LOCAL_SITE = "http://localhost:5173"
LOCAL_API = "http://localhost:8000"
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


class PublicAddressError(ValueError):
    """``JOBAPPLY_PUBLIC_URL`` is not an address the app can be served at."""


def is_loopback(url: str) -> bool:
    return (urlsplit(url).hostname or "") in LOOPBACK_HOSTS


def public_url() -> Optional[str]:
    """The configured origin without a trailing slash, or ``None``."""
    raw = os.environ.get(PUBLIC_URL_ENV, "").strip().rstrip("/")
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise PublicAddressError(f"{PUBLIC_URL_ENV} must look like https://jobs.example.com")
    if parts.path or parts.query or parts.fragment or parts.username:
        raise PublicAddressError(f"{PUBLIC_URL_ENV} must be only the address, with no path")
    if parts.scheme != "https" and not is_loopback(raw):
        raise PublicAddressError(f"{PUBLIC_URL_ENV} must start with https://")
    return f"{parts.scheme}://{parts.netloc.lower()}"


def is_public() -> bool:
    """Whether people reach the app from outside this computer."""
    url = public_url()
    return url is not None and not is_loopback(url)


def site_url(path: str) -> str:
    """A page of the site, for links in pages the API renders itself."""
    return f"{public_url() or LOCAL_SITE}{path}"


def gmail_redirect_uri(stored: Optional[str] = None) -> str:
    """Where Google sends the browser back to.

    A stored address wins, except one that points at this computer while the
    app is used from another: the browser could never reach it.
    """
    url = public_url()
    default = f"{url}{API_PREFIX}/gmail/oauth/callback" if url else f"{LOCAL_API}/gmail/oauth/callback"
    if stored and not (is_public() and is_loopback(stored)):
        return stored
    return default
