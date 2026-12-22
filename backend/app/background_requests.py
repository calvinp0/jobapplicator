"""Let a slow request finish without holding its connection open.

Cloudflare ends a request that is silent for about two minutes, and a phone
drops its connections when the screen locks. Scoring, searching and drafting
can take longer than that. A client that sends ``Prefer: respond-async`` gets
the ordinary response when it is ready within ``wait`` seconds, and otherwise
``202`` with an id. It then asks ``GET /background-requests/{id}``, which
answers with the original response once there is one. The work itself carries
on either way, whether or not anyone is still listening.

Endpoints need to know nothing about this. Results are kept in memory, for one
server process and for ``KEEP_SECONDS``; a restart loses them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from starlette.datastructures import Headers

logger = logging.getLogger(__name__)

PATH = "/background-requests/"
ID_HEADER = b"x-background-request"
WAIT_SECONDS = 20.0
KEEP_SECONDS = 15 * 60


@dataclass
class _Work:
    messages: list[dict] = field(default_factory=list)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    finished_at: Optional[float] = None
    task: Optional[asyncio.Task] = None

    def finish(self) -> None:
        if not self.done.is_set():
            self.finished_at = time.monotonic()
            self.done.set()


def _json_messages(status: int, body: dict, headers: tuple = ()) -> list[dict]:
    raw = json.dumps(body).encode()
    return [
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(raw)).encode()),
                (b"cache-control", b"no-store"),
                *headers,
            ],
        },
        {"type": "http.response.body", "body": raw},
    ]


class BackgroundRequests:
    def __init__(self, app, wait: float = WAIT_SECONDS, keep: float = KEEP_SECONDS):
        self.app = app
        self.wait = wait
        self.keep = keep
        self.work: dict[str, _Work] = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        if scope["method"] == "GET" and path.startswith(PATH):
            return await self._collect(path[len(PATH):], send)
        prefer = Headers(scope=scope).get("prefer", "")
        if "respond-async" not in prefer.lower():
            return await self.app(scope, receive, send)

        body = await _read_body(receive)
        if body is None:  # the client left before it finished sending
            return None
        self._forget_old()
        work_id = uuid.uuid4().hex
        work = self.work[work_id] = _Work()
        work.task = asyncio.create_task(self._run(dict(scope), body, work))
        await self._answer(work_id, work, send)

    async def _run(self, scope, body: bytes, work: _Work) -> None:
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            # Never "http.disconnect": the work goes on when the client leaves.
            await asyncio.Event().wait()

        async def send(message):
            work.messages.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                work.finish()

        try:
            await self.app(scope, receive, send)
        except Exception:
            logger.exception("a background request failed: %s %s", scope["method"], scope["path"])
            if not work.done.is_set():
                work.messages = _json_messages(500, {"detail": "Internal Server Error"})
        finally:
            work.finish()

    async def _collect(self, work_id: str, send) -> None:
        self._forget_old()
        work = self.work.get(work_id)
        if work is None:
            detail = "The app restarted before this finished. Check whether it was done, then try again."
            return await _send_all(_json_messages(410, {"detail": detail}), send)
        await self._answer(work_id, work, send)

    async def _answer(self, work_id: str, work: _Work, send) -> None:
        """The response if it comes in time, else ``202``. The result is kept
        after it was sent: the reply to a phone can be lost on the way."""
        try:
            await asyncio.wait_for(work.done.wait(), self.wait)
        except TimeoutError:
            pending = _json_messages(
                202, {"background_request": work_id}, ((ID_HEADER, work_id.encode()),)
            )
            return await _send_all(pending, send)
        await _send_all(work.messages, send)

    def _forget_old(self) -> None:
        cutoff = time.monotonic() - self.keep
        for work_id, work in list(self.work.items()):
            if work.finished_at is not None and work.finished_at < cutoff:
                del self.work[work_id]


async def _read_body(receive) -> Optional[bytes]:
    chunks = []
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        chunks.append(message.get("body", b""))
        if not message.get("more_body"):
            return b"".join(chunks)


async def _send_all(messages: list[dict], send) -> None:
    for message in messages:
        await send(message)
