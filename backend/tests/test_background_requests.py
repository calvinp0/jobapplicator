"""Slow requests finish without their connection."""

import threading
import time

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.background_requests import BackgroundRequests

ASYNC = {"Prefer": "respond-async"}


@pytest.fixture()
def web():
    api = FastAPI()
    api.add_middleware(BackgroundRequests, wait=0.1, keep=0.5)
    api.state.release = threading.Event()
    api.state.calls = []

    @api.post("/fast")
    async def fast(request: Request):
        return {"got": (await request.body()).decode()}

    @api.post("/slow", status_code=201)
    def slow():
        api.state.calls.append(1)
        api.state.release.wait(5)
        return {"done": True}

    @api.post("/fails")
    def fails():
        api.state.release.wait(5)
        raise HTTPException(409, detail="busy")

    @api.post("/breaks")
    def breaks():
        raise ValueError("secret detail")

    outer = FastAPI()
    outer.mount("/api", api)
    with TestClient(outer) as client:
        client.state = api.state
        yield client
        api.state.release.set()


def test_a_fast_request_is_answered_as_usual(web):
    response = web.post("/api/fast", headers=ASYNC, content="hello")
    assert response.status_code == 200 and response.json() == {"got": "hello"}


def test_a_slow_one_is_collected_later(web):
    first = web.post("/api/slow", headers=ASYNC)
    assert first.status_code == 202
    url = f"/api/background-requests/{first.headers['x-background-request']}"
    assert web.get(url).status_code == 202
    web.state.release.set()
    done = web.get(url)
    assert done.status_code == 201 and done.json() == {"done": True}
    # The reply can be lost on its way to a phone, so it can be asked for again.
    assert web.get(url).json() == {"done": True}
    assert web.state.calls == [1]


def test_an_error_comes_back_as_itself(web):
    work_id = web.post("/api/fails", headers=ASYNC).headers["x-background-request"]
    web.state.release.set()
    response = web.get(f"/api/background-requests/{work_id}")
    assert response.status_code == 409 and response.json() == {"detail": "busy"}


def test_a_crash_is_a_plain_500(web):
    response = web.post("/api/breaks", headers=ASYNC)
    assert response.status_code == 500 and "secret" not in response.text


def test_without_the_header_nothing_changes(web):
    web.state.release.set()
    assert web.post("/api/slow").status_code == 201


def test_unknown_and_old_results_say_so(web):
    assert web.get("/api/background-requests/nope").status_code == 410
    work_id = web.post("/api/slow", headers=ASYNC).headers["x-background-request"]
    web.state.release.set()
    assert web.get(f"/api/background-requests/{work_id}").status_code == 201
    time.sleep(0.6)
    assert web.get(f"/api/background-requests/{work_id}").status_code == 410
