"""``JOBAPPLY_MAX_RUNS`` drafts are written at once, the rest wait."""

import threading
import time

import pytest

from app import run_background


@pytest.mark.parametrize("limit, together", [("1", 1), ("2", 2), ("", 3)])
def test_drafts_wait_for_a_place(monkeypatch, limit, together):
    monkeypatch.setenv(run_background.MAX_RUNS_ENV, limit)
    lock, now, most, done, restarted = threading.Lock(), [0], [0], [], []

    def work(run_id):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.1)
        with lock:
            now[0] -= 1
            done.append(run_id)

    monkeypatch.setattr(run_background, "_work", work)
    monkeypatch.setattr(run_background, "_record", lambda run_id, _apply: restarted.append(run_id))
    threads = [threading.Thread(target=run_background._execute, args=(str(n),)) for n in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert most[0] == together
    assert sorted(done) == ["0", "1", "2"]
    assert len(restarted) == 3 - together


def test_a_crash_gives_its_place_back(monkeypatch):
    monkeypatch.setenv(run_background.MAX_RUNS_ENV, "1")

    def crash(_run_id):
        raise RuntimeError("no")

    monkeypatch.setattr(run_background, "_work", crash)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            run_background._execute("x")
    assert run_background._working == 0
