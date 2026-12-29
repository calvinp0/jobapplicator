"""Tests for the discovery run: filter, dedupe, cap, and file unconfirmed captures.

No test reaches the network. An autouse guard makes socket connections and the
job-board module's default opener raise ``AssertionError``, and every run takes
a fake fetch function (or the real fetcher with a fake opener).
"""

from __future__ import annotations

import ast
import importlib
import io
import itertools
import json
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import job_boards
from app.job_boards import BoardFetchResult, NormalizedPosting

FIXTURES = Path(__file__).parent / "fixtures" / "job_boards"
UTC = timezone.utc
NOW = datetime(2025, 3, 1, 12, 0, 0, tzinfo=UTC)

# Captured before the autouse guard replaces it.
_REAL_FETCH_POSTINGS = job_boards.fetch_postings

DIAGNOSTIC_KEYS = {
    "provider",
    "board_token",
    "discovery_source_id",
    "discovery_run_id",
    "posted_at",
    "remote",
}


# ---------------------------------------------------------------------------
# Guard, fixtures and fakes
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly on any socket or default-opener use.

    A run records per-source exceptions instead of raising them, so the guard
    also logs each hit and the fixture fails the test at teardown if any were
    swallowed.
    """
    hits: list[str] = []

    def blocked(*args, **kwargs):
        hits.append("blocked")
        raise AssertionError("network access attempted in a discovery run test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(job_boards, "_default_opener", blocked)
    yield hits
    assert not hits, "a test tried to reach the network"


@pytest.fixture()
def discovery_client(request):
    """Fresh client whose discovery modules are bound to this test's database.

    ``conftest.client`` reloads a fixed list of modules that leaves out the
    discovery ones, so drop them here to rebind them to the new engine.
    """
    for mod_name in (
        "app.discovery",
        "app.routers.discovery",
        "app.discovery_settings",
    ):
        sys.modules.pop(mod_name, None)
    return request.getfixturevalue("client")


def _mod(name: str):
    return importlib.import_module(name)


def session():
    return sys.modules["app.db"].SessionLocal()


class FakeFetch:
    """Fetch function scripted per board token; records every call."""

    def __init__(self, script=None):
        self.script = dict(script or {})
        self.calls: list[tuple[str, str]] = []

    def __call__(self, provider, board_token, **kwargs):
        self.calls.append((provider, board_token))
        outcome = self.script.get(board_token, BoardFetchResult(ok=True))
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            return outcome(provider, board_token)
        return outcome


def posting(n=1, **overrides) -> NormalizedPosting:
    base = dict(
        provider="greenhouse",
        external_job_id=f"example-co:{n}",
        title=f"Engineer {n}",
        company_name=None,
        location="Example City",
        remote=None,
        url=f"https://example.com/example-co/jobs/{n}",
        canonical_url=f"https://example.com/example-co/jobs/{n}",
        description_text=f"Build things {n}.",
        posted_at=None,
    )
    base.update(overrides)
    return NormalizedPosting(**base)


def board(*postings) -> BoardFetchResult:
    return BoardFetchResult(ok=True, postings=list(postings))


def failure(kind="unavailable", message="board unreachable") -> BoardFetchResult:
    return BoardFetchResult(ok=False, error=message, error_kind=kind)


_source_seq = itertools.count()


def add_source(
    provider="greenhouse",
    token="example-co",
    name="Example Corp",
    enabled=True,
    created_at=None,
) -> str:
    models = _mod("app.models")
    with session() as db:
        src = models.DiscoverySource(
            provider=provider,
            board_token=token,
            company_name=name,
            enabled=enabled,
        )
        # Insertion order is creation order unless a test says otherwise.
        src.created_at = created_at or (
            NOW - timedelta(days=1) + timedelta(seconds=next(_source_seq))
        )
        db.add(src)
        db.commit()
        return src.id


def set_filters(client, **filters):
    r = client.put("/discovery/filters", json=filters)
    assert r.status_code == 200, r.text


def run(fetch, **kwargs) -> dict:
    """Call ``run_discovery`` and return a plain snapshot of the run."""
    discovery = _mod("app.discovery")
    kwargs.setdefault("now", NOW)
    with session() as db:
        result = discovery.run_discovery(db, again=True, fetch=fetch, **kwargs)
        return {
            "id": result.id,
            "trigger": result.trigger,
            "status": result.status,
            "finished_at": result.finished_at,
            "results": result.source_results,
            "totals": result.totals,
        }


def captures(**filters):
    models = _mod("app.models")
    with session() as db:
        q = db.query(models.JobCapture)
        for key, value in filters.items():
            q = q.filter(getattr(models.JobCapture, key) == value)
        return q.order_by(models.JobCapture.created_at, models.JobCapture.id).all()


def count(model_name: str) -> int:
    models = _mod("app.models")
    with session() as db:
        return db.query(getattr(models, model_name)).count()


def add_capture(**overrides) -> str:
    models = _mod("app.models")
    base = dict(
        source_platform="greenhouse",
        capture_method="browser_extension_current_page",
        external_url="https://example.com/other/1",
        canonical_url="https://example.com/other/1",
        external_job_id=None,
        description_text="x",
        user_confirmed=False,
    )
    base.update(overrides)
    with session() as db:
        row = models.JobCapture(**base)
        db.add(row)
        db.commit()
        return row.id


def add_job(**overrides) -> str:
    models = _mod("app.models")
    base = dict(
        source_platform="greenhouse",
        external_url="https://example.com/other/2",
        canonical_url="https://example.com/other/2",
        external_job_id=None,
        company="Example Corp",
        title="Existing",
        description_text="x",
    )
    base.update(overrides)
    with session() as db:
        row = models.Job(**base)
        db.add(row)
        db.commit()
        return row.id


def add_run(status="running", started_at=NOW, trigger="manual") -> str:
    models = _mod("app.models")
    with session() as db:
        row = models.DiscoveryRun(trigger=trigger, status=status, started_at=started_at)
        db.add(row)
        db.commit()
        return row.id


def run_row(run_id: str) -> dict:
    models = _mod("app.models")
    with session() as db:
        row = db.get(models.DiscoveryRun, run_id)
        return {"status": row.status, "finished_at": row.finished_at}


def source_row(source_id: str) -> dict:
    models = _mod("app.models")
    with session() as db:
        row = db.get(models.DiscoverySource, source_id)
        return {"last_polled_at": row.last_polled_at, "last_error": row.last_error}


def snapshot(rows) -> list[dict]:
    return [
        {c.name: getattr(r, c.name) for c in r.__table__.columns} for r in rows
    ]


def assert_invariant(results):
    for r in results:
        assert r["fetched"] == (
            r["filtered_out"] + r["duplicate"] + r["created"] + r["over_limit"]
        ), r


# ---- fixture-board fake opener (real fetcher, fake transport) ----


class _Resp:
    status = 200

    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self, n=-1):
        return self._buf.read(n)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Opener:
    def __init__(self, path: Path):
        self.path = path
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        return _Resp(self.path.read_bytes())


def fixture_fetch(opener: _Opener):
    def fetch(provider, board_token, **kwargs):
        return _REAL_FETCH_POSTINGS(provider, board_token, opener=opener, **kwargs)

    return fetch


# ---------------------------------------------------------------------------
# Network guard
# ---------------------------------------------------------------------------


def test_guard_blocks_real_fetch(no_network):
    with pytest.raises(AssertionError, match="network access attempted"):
        _REAL_FETCH_POSTINGS("greenhouse", "example-co")
    assert no_network == ["blocked"]
    no_network.clear()  # the hit was the point of this test


def test_discovery_module_never_uses_capture_auto_confirm_path(discovery_client):
    path = Path(__file__).resolve().parents[1] / "app" / "discovery.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            imported.add(n.module or "")
            imported |= {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            imported |= {a.name for a in n.names}
    for banned in ("create_capture", "_is_complete"):
        assert banned not in names, banned
    # Querying Job for dedupe is fine; constructing one is not.
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            func = n.func
            callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            assert callee != "Job", "discovery must never construct a Job"
    assert not any("routers" in i or "captures" in i for i in imported)
    assert "user_confirmed" in source


# ---------------------------------------------------------------------------
# Filing
# ---------------------------------------------------------------------------


def test_first_run_files_unconfirmed_captures_from_fixture_board(discovery_client):
    source_id = add_source()
    opener = _Opener(FIXTURES / "greenhouse_board.json")
    expected = _REAL_FETCH_POSTINGS(
        "greenhouse", "example-co", opener=_Opener(FIXTURES / "greenhouse_board.json")
    ).postings
    assert expected

    result = run(fixture_fetch(opener))

    assert result["status"] == "completed"
    assert len(opener.requests) == 1
    [src_result] = result["results"]
    assert src_result["created"] == len(expected)
    assert src_result["fetched"] == len(expected)
    rows = captures()
    assert len(rows) == len(expected)
    by_id = {r.external_job_id: r for r in rows}
    for p in expected:
        row = by_id[p.external_job_id]
        assert row.source_platform == "greenhouse"
        assert row.capture_method == "ats_board_poll"
        assert row.source_url == p.url
        assert row.canonical_url == p.canonical_url
        assert row.external_url == p.canonical_url
        assert row.company == "Example Corp"
        assert row.title == p.title
        assert row.location == p.location
        assert row.description_text == p.description_text
        assert row.application_method == "external"
        assert row.raw_text is None
        assert row.page_title is None
        assert row.page_text is None
        assert row.selected_text is None
        assert row.user_confirmed is False
        assert row.dismissed_at is None
        assert json.loads(row.diagnostics_json)["discovery_source_id"] == source_id
    assert count("Job") == 0


def test_capture_mapping_uses_posting_company_and_captured_at(discovery_client):
    add_source()
    p = posting(1, company_name="Example Holdings", description_text="")
    run(FakeFetch({"example-co": board(p)}))
    [row] = captures()
    assert row.company == "Example Holdings"
    assert row.description_text == ""
    captured = row.captured_at
    if captured.tzinfo is None:
        captured = captured.replace(tzinfo=UTC)
    assert captured == NOW


def test_capture_diagnostics_have_exact_keys_and_real_run_id(discovery_client):
    source_id = add_source()
    posted = datetime(2025, 1, 1, tzinfo=UTC)
    run_result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(1, posted_at=posted, remote=True), posting(2)
                )
            }
        )
    )
    rows = captures()
    assert len(rows) == 2
    diags = {r.external_job_id: json.loads(r.diagnostics_json) for r in rows}
    for d in diags.values():
        assert set(d) == DIAGNOSTIC_KEYS
        assert d["provider"] == "greenhouse"
        assert d["board_token"] == "example-co"
        assert d["discovery_source_id"] == source_id
        assert d["discovery_run_id"] == run_result["id"]
    first = diags["example-co:1"]
    assert datetime.fromisoformat(first["posted_at"]) == posted
    assert datetime.fromisoformat(first["posted_at"]).tzinfo is not None
    assert first["remote"] is True
    second = diags["example-co:2"]
    assert second["posted_at"] is None
    assert second["remote"] is None


def test_run_row_is_committed_before_filing(discovery_client):
    add_source()
    seen = {}

    def fetch(provider, token):
        with session() as other:
            models = _mod("app.models")
            rows = other.query(models.DiscoveryRun).all()
            seen["statuses"] = [r.status for r in rows]
        return board(posting(1))

    run(FakeFetch({"example-co": fetch}))
    assert seen["statuses"] == ["running"]


def test_second_run_creates_nothing(discovery_client):
    add_source()
    opener = _Opener(FIXTURES / "greenhouse_board.json")
    fetch = fixture_fetch(opener)
    first = run(fetch)
    n = len(captures())
    second = run(fetch)
    [r] = second["results"]
    assert first["results"][0]["created"] == n > 0
    assert r["created"] == 0
    assert r["duplicate"] == r["fetched"] == n
    assert len(captures()) == n


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------


def test_exclude_keyword_counts_filtered_and_creates_nothing(discovery_client):
    add_source()
    set_filters(discovery_client, exclude_keywords=["Sales"])
    result = run(
        FakeFetch({"example-co": board(posting(1, title="Sales Lead"), posting(2))})
    )
    [r] = result["results"]
    assert (r["fetched"], r["filtered_out"], r["created"]) == (2, 1, 1)
    assert [c.title for c in captures()] == ["Engineer 2"]


def test_include_keywords_match_title_or_description_case_insensitive(
    discovery_client,
):
    add_source()
    set_filters(discovery_client, include_keywords=["PYTHON"])
    result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(1, title="python developer", description_text=""),
                    posting(2, title="Engineer", description_text="Uses Python daily"),
                    posting(3, title="Engineer", description_text="Uses Go"),
                )
            }
        )
    )
    [r] = result["results"]
    assert (r["created"], r["filtered_out"]) == (2, 1)
    assert {c.external_job_id for c in captures()} == {"example-co:1", "example-co:2"}


def test_exclude_matches_description_too(discovery_client):
    add_source()
    set_filters(discovery_client, exclude_keywords=["clearance"])
    result = run(
        FakeFetch(
            {"example-co": board(posting(1, description_text="Needs Clearance"))}
        )
    )
    assert result["results"][0]["filtered_out"] == 1
    assert captures() == []


def test_substring_match_java_matches_javascript(discovery_client):
    add_source()
    set_filters(discovery_client, include_keywords=["java"])
    result = run(
        FakeFetch({"example-co": board(posting(1, title="JavaScript Engineer"))})
    )
    assert result["results"][0]["created"] == 1


def test_location_rule(discovery_client):
    add_source()
    set_filters(discovery_client, locations=["springfield"], remote_ok=True)
    p_loc = posting(1, location="Springfield, Example Land")
    p_remote = posting(2, location=None, remote=True)
    p_null = posting(3, location=None, remote=None)
    p_remote_false = posting(4, location="Elsewhere", remote=False)
    p_other = posting(5, location="Elsewhere", remote=None)
    result = run(
        FakeFetch(
            {"example-co": board(p_loc, p_remote, p_null, p_remote_false, p_other)}
        )
    )
    [r] = result["results"]
    assert r["created"] == 2
    assert r["filtered_out"] == 3
    assert {c.external_job_id for c in captures()} == {"example-co:1", "example-co:2"}


def test_location_rule_remote_ok_false_ignores_remote_flag(discovery_client):
    add_source()
    set_filters(discovery_client, locations=["springfield"], remote_ok=False)
    result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(1, location="Elsewhere", remote=True),
                    posting(2, location="Springfield"),
                )
            }
        )
    )
    [r] = result["results"]
    assert (r["created"], r["filtered_out"]) == (1, 1)
    assert captures()[0].external_job_id == "example-co:2"


def test_empty_locations_pass_everything(discovery_client):
    add_source()
    result = run(
        FakeFetch({"example-co": board(posting(1, location=None, remote=None))})
    )
    assert result["results"][0]["created"] == 1


# ---------------------------------------------------------------------------
# Dedupe
# ---------------------------------------------------------------------------


def test_duplicate_of_existing_job_by_canonical_url(discovery_client):
    add_source()
    p = posting(1)
    add_job(canonical_url=p.canonical_url, external_url=None)
    result = run(FakeFetch({"example-co": board(p)}))
    [r] = result["results"]
    assert (r["duplicate"], r["created"]) == (1, 0)
    assert captures() == []


def test_duplicate_of_existing_job_by_external_url(discovery_client):
    add_source()
    p = posting(1)
    add_job(canonical_url=None, external_url=p.canonical_url)
    result = run(FakeFetch({"example-co": board(p)}))
    assert result["results"][0]["duplicate"] == 1
    assert captures() == []


def test_duplicate_of_existing_capture_by_canonical_url(discovery_client):
    add_source()
    p = posting(1)
    add_capture(canonical_url=p.canonical_url, external_url="https://example.com/x")
    result = run(FakeFetch({"example-co": board(p)}))
    assert result["results"][0]["duplicate"] == 1
    assert len(captures()) == 1


@pytest.mark.parametrize("holder", ["capture", "job"])
def test_duplicate_by_provider_and_external_job_id(discovery_client, holder):
    add_source()
    p = posting(1)
    kwargs = dict(
        source_platform="greenhouse",
        external_job_id=p.external_job_id,
        canonical_url="https://example.com/different",
        external_url="https://example.com/different",
    )
    if holder == "capture":
        add_capture(**kwargs)
    else:
        add_job(**kwargs)
    result = run(FakeFetch({"example-co": board(p)}))
    assert result["results"][0]["duplicate"] == 1
    assert result["results"][0]["created"] == 0


def test_same_external_id_under_another_provider_is_not_duplicate(discovery_client):
    add_source()
    p = posting(1)
    add_capture(
        source_platform="lever",
        external_job_id=p.external_job_id,
        canonical_url="https://example.com/different",
        external_url="https://example.com/different",
    )
    result = run(FakeFetch({"example-co": board(p)}))
    assert result["results"][0]["created"] == 1


def test_null_external_job_id_rows_do_not_match(discovery_client):
    add_source()
    p = posting(1)
    add_capture(
        external_job_id=None,
        canonical_url="https://example.com/different",
        external_url="https://example.com/different",
    )
    add_job(
        external_job_id=None,
        canonical_url="https://example.com/different-2",
        external_url="https://example.com/different-2",
    )
    result = run(FakeFetch({"example-co": board(p)}))
    assert result["results"][0]["created"] == 1


def test_confirmed_and_dismissed_captures_block_refiling_and_are_unchanged(
    discovery_client,
):
    add_source()
    p1, p2, p3 = posting(1), posting(2), posting(3)
    add_capture(
        canonical_url=p1.canonical_url,
        external_url=p1.canonical_url,
        user_confirmed=True,
    )
    add_capture(
        canonical_url=p2.canonical_url,
        external_url=p2.canonical_url,
        dismissed_at=NOW,
    )
    add_capture(
        canonical_url=p3.canonical_url,
        external_url=p3.canonical_url,
        user_confirmed=False,
    )
    before = snapshot(captures())
    result = run(FakeFetch({"example-co": board(p1, p2, p3)}))
    [r] = result["results"]
    assert (r["duplicate"], r["created"]) == (3, 0)
    assert snapshot(captures()) == before


def test_dedupe_within_one_fetch(discovery_client):
    add_source()
    p = posting(1)
    same_id_other_url = posting(
        1,
        url="https://example.com/example-co/jobs/other",
        canonical_url="https://example.com/example-co/jobs/other",
    )
    result = run(FakeFetch({"example-co": board(p, p, same_id_other_url)}))
    [r] = result["results"]
    assert (r["fetched"], r["created"], r["duplicate"]) == (3, 1, 2)
    assert len(captures()) == 1


def test_dedupe_across_sources_in_one_run(discovery_client):
    add_source(token="one", name="One")
    add_source(token="two", name="Two", created_at=NOW + timedelta(minutes=1))
    p = posting(1)
    result = run(FakeFetch({"one": board(p), "two": board(p, posting(2))}))
    first, second = result["results"]
    assert (first["created"], first["duplicate"]) == (1, 0)
    assert (second["created"], second["duplicate"]) == (1, 1)
    assert len(captures()) == 2


def test_filtered_posting_does_not_block_a_later_copy(discovery_client):
    # Filter runs before dedupe: a filtered posting is never "seen".
    add_source()
    set_filters(discovery_client, exclude_keywords=["blocked"])
    result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(1, title="blocked role"), posting(1, title="open role")
                )
            }
        )
    )
    [r] = result["results"]
    assert (r["filtered_out"], r["created"], r["duplicate"]) == (1, 1, 0)


# ---------------------------------------------------------------------------
# Cap
# ---------------------------------------------------------------------------


def test_max_new_per_run_caps_whole_run_across_sources(discovery_client):
    add_source(token="one", name="One")
    add_source(token="two", name="Two", created_at=NOW + timedelta(minutes=1))
    set_filters(discovery_client, max_new_per_run=3)
    result = run(
        FakeFetch(
            {
                "one": board(posting(1), posting(2)),
                "two": board(posting(3), posting(4), posting(5)),
            }
        )
    )
    first, second = result["results"]
    assert (first["created"], first["over_limit"]) == (2, 0)
    assert (second["created"], second["over_limit"]) == (1, 2)
    assert len(captures()) == 3
    assert result["totals"]["over_limit"] == 2
    assert_invariant(result["results"])


def test_cap_is_shared_in_turns_so_a_late_board_is_not_starved(discovery_client):
    add_source(token="one", name="One")
    add_source(token="two", name="Two", created_at=NOW + timedelta(minutes=1))
    add_source(token="three", name="Three", created_at=NOW + timedelta(minutes=2))
    set_filters(discovery_client, max_new_per_run=5)
    result = run(
        FakeFetch(
            {
                "one": board(*(posting(n) for n in range(1, 7))),
                "two": board(posting(11)),
                "three": board(posting(21), posting(22), posting(23)),
            }
        )
    )
    one, two, three = result["results"]
    # Turns: one, two, three; one, three. The cap of 5 is reached there.
    assert (one["created"], one["over_limit"]) == (2, 4)
    assert (two["created"], two["over_limit"]) == (1, 0)
    assert (three["created"], three["over_limit"]) == (2, 1)
    assert len(captures()) == 5
    assert_invariant(result["results"])


def test_postings_cut_by_the_cap_are_filed_by_the_next_run(discovery_client):
    add_source(token="one", name="One")
    set_filters(discovery_client, max_new_per_run=2)
    fetch = FakeFetch({"one": board(posting(1), posting(2), posting(3))})
    first = run(fetch)
    assert first["totals"]["over_limit"] == 1
    second = run(fetch)
    [r] = second["results"]
    assert (r["duplicate"], r["created"], r["over_limit"]) == (2, 1, 0)
    assert len(captures()) == 3


def test_order_is_filter_then_dedupe_then_cap(discovery_client):
    add_source()
    set_filters(discovery_client, exclude_keywords=["nope"], max_new_per_run=1)
    dup = posting(1)
    add_capture(canonical_url=dup.canonical_url, external_url=dup.canonical_url)
    result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(2, title="nope"),
                    dup,
                    posting(3),
                    posting(4),
                )
            }
        )
    )
    [r] = result["results"]
    assert (r["filtered_out"], r["duplicate"], r["created"], r["over_limit"]) == (
        1,
        1,
        1,
        1,
    )
    assert_invariant(result["results"])


def test_invariant_holds_for_every_source_result(discovery_client):
    add_source(token="one", name="One")
    add_source(token="two", name="Two", created_at=NOW + timedelta(minutes=1))
    add_source(token="three", name="Three", created_at=NOW + timedelta(minutes=2))
    set_filters(discovery_client, exclude_keywords=["nope"], max_new_per_run=2)
    dup = posting(9)
    add_capture(canonical_url=dup.canonical_url, external_url=dup.canonical_url)
    result = run(
        FakeFetch(
            {
                "one": board(posting(1), posting(2, title="nope"), dup, posting(1)),
                "two": board(posting(3), posting(4), posting(5)),
                "three": failure(),
            }
        )
    )
    assert_invariant(result["results"])
    totals = result["totals"]
    assert totals["fetched"] == sum(r["fetched"] for r in result["results"])
    assert totals["sources"] == 3
    assert totals["errors"] == 1


# ---------------------------------------------------------------------------
# Errors and source state
# ---------------------------------------------------------------------------


def test_failing_source_records_error_and_other_source_still_files(discovery_client):
    bad = add_source(token="bad", name="Bad")
    good = add_source(
        token="good", name="Good", created_at=NOW + timedelta(minutes=1)
    )
    result = run(
        FakeFetch(
            {
                "bad": failure("rate_limited", "too many requests"),
                "good": board(posting(1)),
            }
        )
    )
    assert result["status"] == "completed"
    bad_r, good_r = result["results"]
    assert bad_r["source_id"] == bad
    assert bad_r["error_kind"] == "rate_limited"
    assert bad_r["error"] == "too many requests"
    for key in ("fetched", "filtered_out", "duplicate", "created", "over_limit"):
        assert bad_r[key] == 0
    assert good_r["source_id"] == good
    assert good_r["error_kind"] is None and good_r["error"] is None
    assert good_r["created"] == 1
    assert source_row(bad)["last_error"] == "too many requests"
    assert source_row(good)["last_error"] is None
    assert result["totals"]["errors"] == 1
    assert len(captures()) == 1


def test_source_result_carries_identity_fields(discovery_client):
    add_source(provider="lever", token="example-co", name="Example Corp")
    result = run(FakeFetch({"example-co": board()}))
    [r] = result["results"]
    assert r["provider"] == "lever"
    assert r["board_token"] == "example-co"
    assert r["company_name"] == "Example Corp"
    assert r["fetched"] == 0


def test_fetch_raising_value_error_does_not_crash_run(discovery_client):
    # A row with a provider or token the fetcher rejects (inserted directly,
    # bypassing the API's validation).
    add_source(provider="bogus", token="x", name="Bogus")
    good = add_source(
        token="good", name="Good", created_at=NOW + timedelta(minutes=1)
    )

    def fetch(provider, board_token, **kwargs):
        if provider == "bogus":
            return _REAL_FETCH_POSTINGS(provider, board_token)  # raises ValueError
        return board(posting(1))

    # The real fetcher raises ValueError before reaching any opener.
    result = run(fetch)
    bad_r, good_r = result["results"]
    assert bad_r["error_kind"] == "invalid_source"
    assert "bogus" in bad_r["error"]
    assert good_r["created"] == 1
    assert source_row(good)["last_error"] is None


def test_blank_board_token_does_not_crash_run(discovery_client):
    add_source(token="   ", name="Blank")
    result = run(_real_fetch_without_network)
    [r] = result["results"]
    assert r["error_kind"] == "invalid_source"
    assert result["status"] == "completed"


def _real_fetch_without_network(provider, board_token, **kwargs):
    return _REAL_FETCH_POSTINGS(provider, board_token)


def test_fetch_raising_other_exception_is_recorded(discovery_client):
    bad = add_source(token="bad", name="Bad")
    add_source(token="good", name="Good", created_at=NOW + timedelta(minutes=1))
    result = run(
        FakeFetch({"bad": RuntimeError("boom"), "good": board(posting(1))})
    )
    bad_r, good_r = result["results"]
    assert bad_r["error_kind"] == "unavailable"
    assert "boom" in bad_r["error"]
    assert source_row(bad)["last_error"] == bad_r["error"]
    assert good_r["created"] == 1
    assert result["status"] == "completed"


def test_last_polled_at_set_on_every_attempt_and_success_clears_last_error(
    discovery_client,
):
    ok_id = add_source(token="ok", name="Ok")
    bad_id = add_source(token="bad", name="Bad", created_at=NOW + timedelta(minutes=1))
    models = _mod("app.models")
    with session() as db:
        db.get(models.DiscoverySource, ok_id).last_error = "old failure"
        db.commit()
    assert source_row(ok_id)["last_polled_at"] is None

    run(FakeFetch({"ok": board(), "bad": failure()}))

    for sid in (ok_id, bad_id):
        polled = source_row(sid)["last_polled_at"]
        assert polled is not None
        if polled.tzinfo is None:
            polled = polled.replace(tzinfo=UTC)
        assert polled == NOW
    assert source_row(ok_id)["last_error"] is None
    assert source_row(bad_id)["last_error"] == "board unreachable"


def test_sources_polled_in_created_at_order(discovery_client):
    add_source(token="late", name="Late", created_at=NOW + timedelta(hours=2))
    add_source(token="early", name="Early", created_at=NOW)
    add_source(token="middle", name="Middle", created_at=NOW + timedelta(hours=1))
    fetch = FakeFetch()
    result = run(fetch)
    assert [t for _, t in fetch.calls] == ["early", "middle", "late"]
    assert [r["board_token"] for r in result["results"]] == [
        "early",
        "middle",
        "late",
    ]


def test_disabled_sources_skipped(discovery_client):
    add_source(token="on", name="On")
    off = add_source(token="off", name="Off", enabled=False)
    fetch = FakeFetch()
    result = run(fetch)
    assert [t for _, t in fetch.calls] == ["on"]
    assert result["totals"]["sources"] == 1
    assert source_row(off)["last_polled_at"] is None


def test_source_ids_limit_run_and_skip_disabled(discovery_client):
    add_source(token="a", name="A")
    b = add_source(token="b", name="B", created_at=NOW + timedelta(minutes=1))
    c = add_source(
        token="c", name="C", enabled=False, created_at=NOW + timedelta(minutes=2)
    )
    fetch = FakeFetch()
    result = run(fetch, source_ids=[b, c, b])
    assert [t for _, t in fetch.calls] == ["b"]
    assert result["totals"]["sources"] == 1


def test_unknown_source_id_raises_and_creates_no_run(discovery_client):
    add_source()
    discovery = _mod("app.discovery")
    fetch = FakeFetch()
    with session() as db:
        with pytest.raises(discovery.UnknownDiscoverySource):
            discovery.run_discovery(db, source_ids=["nope"], fetch=fetch)
    assert fetch.calls == []
    assert count("DiscoveryRun") == 0


def test_default_fetch_is_looked_up_at_call_time(discovery_client, monkeypatch):
    add_source()
    discovery = _mod("app.discovery")
    fake = FakeFetch({"example-co": board(posting(1))})
    monkeypatch.setattr(job_boards, "fetch_postings", fake)
    with session() as db:
        discovery.run_discovery(db, now=NOW)
    assert fake.calls == [("greenhouse", "example-co")]
    assert len(captures()) == 1


# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------


def test_text_is_cut_to_column_limits(discovery_client):
    add_source()
    long = "x" * 600
    p = posting(
        1,
        title=long,
        company_name=long,
        location=long,
        external_job_id="y" * 300,
    )
    run(FakeFetch({"example-co": board(p)}))
    [row] = captures()
    assert len(row.title) == 512
    assert len(row.company) == 512
    assert len(row.location) == 512
    assert len(row.external_job_id) == 256


def test_cut_external_job_id_is_what_dedupe_compares(discovery_client):
    add_source()
    p = posting(1, external_job_id="y" * 300)
    other_url = posting(
        1,
        external_job_id="y" * 300,
        url="https://example.com/another",
        canonical_url="https://example.com/another",
    )
    result = run(FakeFetch({"example-co": board(p, other_url)}))
    assert (result["results"][0]["created"], result["results"][0]["duplicate"]) == (1, 1)
    # Second run: the stored (cut) id still matches.
    again = run(FakeFetch({"example-co": board(other_url)}))
    assert again["results"][0]["duplicate"] == 1


def test_overlong_url_is_not_counted_or_filed(discovery_client):
    add_source()
    too_long = "https://example.com/" + "a" * 2100
    result = run(
        FakeFetch(
            {
                "example-co": board(
                    posting(1, url=too_long, canonical_url=too_long), posting(2)
                )
            }
        )
    )
    [r] = result["results"]
    assert (r["fetched"], r["created"]) == (1, 1)
    assert_invariant(result["results"])


# ---------------------------------------------------------------------------
# Overlap and recovery
# ---------------------------------------------------------------------------


def test_reentrant_run_is_rejected(discovery_client):
    add_source()
    discovery = _mod("app.discovery")
    seen = {}

    def inner(provider, token):
        with session() as db:
            try:
                discovery.run_discovery(db, fetch=FakeFetch(), now=NOW)
            except discovery.DiscoveryRunInProgress as exc:
                seen["error"] = exc
        return board(posting(1))

    result = run(FakeFetch({"example-co": inner}))
    assert "error" in seen
    assert result["status"] == "completed"
    assert count("DiscoveryRun") == 1


def test_fresh_running_row_blocks_a_run(discovery_client):
    add_source()
    discovery = _mod("app.discovery")
    running = add_run("running", started_at=NOW - timedelta(minutes=5))
    fetch = FakeFetch()
    with session() as db:
        with pytest.raises(discovery.DiscoveryRunInProgress) as info:
            discovery.run_discovery(db, fetch=fetch, now=NOW)
    assert info.value.run_id == running
    assert fetch.calls == []
    assert count("DiscoveryRun") == 1
    assert run_row(running)["status"] == "running"


def test_stale_running_row_is_marked_failed_and_new_run_proceeds(discovery_client):
    add_source()
    discovery = _mod("app.discovery")
    stale = add_run(
        "running", started_at=NOW - discovery.STALE_RUN_AFTER - timedelta(minutes=1)
    )
    result = run(FakeFetch({"example-co": board(posting(1))}))
    assert result["status"] == "completed"
    old = run_row(stale)
    assert old["status"] == "failed"
    assert old["finished_at"] is not None
    assert count("DiscoveryRun") == 2
    assert len(captures()) == 1


def test_unexpected_error_marks_run_failed_and_next_run_can_start(
    discovery_client, monkeypatch
):
    add_source(token="one", name="One")
    two_id = add_source(token="two", name="Two", created_at=NOW + timedelta(minutes=1))
    discovery = _mod("app.discovery")
    real = discovery.capture_from_posting
    state = {"calls": 0}

    def boom(*args, **kwargs):
        state["calls"] += 1
        if state["calls"] == 2:
            raise RuntimeError("unexpected")
        return real(*args, **kwargs)

    monkeypatch.setattr(discovery, "capture_from_posting", boom)
    result = run(
        FakeFetch({"one": board(posting(1)), "two": board(posting(2))})
    )
    assert result["status"] == "failed"
    assert result["finished_at"] is not None
    assert run_row(result["id"])["status"] == "failed"
    # Both boards were read before filing began, and their screening is kept.
    # Filing is one step at the end, so a failure there files nothing.
    assert [r["board_token"] for r in result["results"]] == ["one", "two"]
    assert all(r["created"] == 0 for r in result["results"])
    assert len(captures()) == 0
    # The attempt on the source that was being polled when the run broke is
    # still recorded.
    polled = source_row(two_id)["last_polled_at"]
    assert polled is not None
    assert polled.replace(tzinfo=UTC) == NOW

    monkeypatch.setattr(discovery, "capture_from_posting", real)
    again = run(FakeFetch({"one": board(posting(1)), "two": board(posting(2))}))
    assert again["status"] == "completed"
    assert len(captures()) == 2


@pytest.mark.parametrize("trigger", ["cron", "Scheduled", ""])
def test_unknown_trigger_is_rejected_before_anything_is_written(
    discovery_client, trigger
):
    add_source()
    fetch = FakeFetch({"example-co": board(posting(1))})
    with pytest.raises(ValueError):
        run(fetch, trigger=trigger)
    assert fetch.calls == []
    assert captures() == []
    models = _mod("app.models")
    with session() as db:
        assert db.query(models.DiscoveryRun).count() == 0


def test_scheduled_trigger_is_accepted(discovery_client):
    add_source()
    assert run(FakeFetch(), trigger="scheduled")["trigger"] == "scheduled"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@pytest.fixture()
def use_fetch(discovery_client):
    def install(fetch):
        router = _mod("app.routers.discovery")
        discovery_client.app.dependency_overrides[router.get_board_fetcher] = (
            lambda: fetch
        )

    yield install
    discovery_client.app.dependency_overrides.clear()


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    return parsed


@pytest.mark.parametrize("body", [None, {}, {"source_ids": None}])
def test_post_run_returns_201_with_finished_run(discovery_client, use_fetch, body):
    add_source()
    use_fetch(FakeFetch({"example-co": board(posting(1), posting(2))}))
    r = (
        discovery_client.post("/discovery/run")
        if body is None
        else discovery_client.post("/discovery/run", json=body)
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert len(data["id"]) == 36
    assert data["trigger"] == "manual"
    assert data["status"] == "completed"
    assert _aware(data["started_at"]) <= _aware(data["finished_at"])
    [res] = data["source_results"]
    assert res["created"] == 2
    assert set(res) == {
        "source_id",
        "provider",
        "board_token",
        "company_name",
        "fetched",
        "filtered_out",
        "duplicate",
        "created",
        "over_limit",
        "error_kind",
        "error",
    }
    assert data["totals"] == {
        "fetched": 2,
        "filtered_out": 0,
        "duplicate": 0,
        "created": 2,
        "over_limit": 0,
        "sources": 1,
        "errors": 0,
    }


def test_post_run_with_source_ids(discovery_client, use_fetch):
    a = add_source(token="a", name="A")
    add_source(token="b", name="B", created_at=NOW + timedelta(minutes=1))
    fetch = FakeFetch()
    use_fetch(fetch)
    r = discovery_client.post("/discovery/run", json={"source_ids": [a]})
    assert r.status_code == 201, r.text
    assert [t for _, t in fetch.calls] == ["a"]


def test_post_run_unknown_source_id_returns_404_and_creates_no_run(
    discovery_client, use_fetch
):
    add_source()
    fetch = FakeFetch()
    use_fetch(fetch)
    r = discovery_client.post("/discovery/run", json={"source_ids": ["missing"]})
    assert r.status_code == 404, r.text
    assert fetch.calls == []
    assert count("DiscoveryRun") == 0


def test_post_run_returns_409_while_fresh_run_running(discovery_client, use_fetch):
    add_source()
    fetch = FakeFetch()
    use_fetch(fetch)
    running = add_run("running", started_at=datetime.now(UTC) - timedelta(minutes=1))
    r = discovery_client.post("/discovery/run")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["run_id"] == running
    assert count("DiscoveryRun") == 1
    assert fetch.calls == []


def test_post_run_recovers_from_stale_running_row(discovery_client, use_fetch):
    add_source()
    use_fetch(FakeFetch({"example-co": board(posting(1))}))
    stale = add_run("running", started_at=datetime.now(UTC) - timedelta(hours=3))
    r = discovery_client.post("/discovery/run")
    assert r.status_code == 201, r.text
    assert run_row(stale)["status"] == "failed"


def test_list_runs_newest_first_default_limit_20_and_limit_param(discovery_client):
    ids = [
        add_run("completed", started_at=NOW + timedelta(minutes=i)) for i in range(21)
    ]
    r = discovery_client.get("/discovery/runs")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 20
    assert [d["id"] for d in data] == list(reversed(ids))[:20]
    assert data[0]["source_results"] == []
    assert data[0]["totals"]["sources"] == 0
    limited = discovery_client.get("/discovery/runs", params={"limit": 3}).json()
    assert [d["id"] for d in limited] == list(reversed(ids))[:3]
    assert discovery_client.get("/discovery/runs", params={"limit": 0}).status_code == 422


def test_get_run_by_id_and_unknown_run_404(discovery_client, use_fetch):
    add_source()
    use_fetch(FakeFetch({"example-co": board(posting(1))}))
    created = discovery_client.post("/discovery/run").json()
    r = discovery_client.get(f"/discovery/runs/{created['id']}")
    assert r.status_code == 200
    assert {**r.json(), "alerts": None} == created
    assert discovery_client.get("/discovery/runs/does-not-exist").status_code == 404


def test_discovered_capture_listed_and_only_confirm_creates_job(
    discovery_client, use_fetch
):
    add_source()
    use_fetch(FakeFetch({"example-co": board(posting(1))}))
    assert discovery_client.post("/discovery/run").status_code == 201
    assert count("Job") == 0

    listed = discovery_client.get("/captures").json()
    [cap] = listed
    assert cap["capture_method"] == "ats_board_poll"
    assert cap["user_confirmed"] is False
    assert cap["job_id"] is None

    confirm = discovery_client.post(f"/captures/{cap['id']}/confirm")
    assert confirm.status_code == 201, confirm.text
    assert count("Job") == 1
    assert confirm.json()["created_from_capture_id"] == cap["id"]


# ---------------------------------------------------------------------------
# Workday: narrowed on the site, described only when filed
# ---------------------------------------------------------------------------

WORKDAY_TOKEN = "acme.wd5.myworkdayjobs.com/External"


def workday_posting(n: int, **overrides) -> NormalizedPosting:
    url = f"https://acme.wd5.myworkdayjobs.com/External/job/Israel-Yokneam/Engineer-{n}_JR{n:04d}"
    fields = dict(
        provider="workday",
        external_job_id=f"JR{n:04d}",
        location="Israel, Yokneam",
        url=url,
        canonical_url=url,
        description_text="",
    )
    fields.update(overrides)
    return posting(n, **fields)


def test_workday_source_is_narrowed_by_the_filters_and_described_when_filed(discovery_client):
    set_filters(
        discovery_client,
        include_keywords=["python"],
        exclude_keywords=["manager"],
        locations=["israel"],
        max_new_per_run=2,
    )
    add_source(provider="workday", token=WORKDAY_TOKEN, name="Acme")
    # Already a job, the way the extension files it: same site, same requisition id.
    add_capture(source_platform="workday", external_job_id="JR0001", canonical_url=None)
    described: list[str] = []
    asked: list[dict] = []

    def describe(item: NormalizedPosting) -> str:
        described.append(item.external_job_id)
        return f"Full text of {item.external_job_id}."

    def fetch(provider, board_token, **kwargs):
        asked.append(kwargs)
        return BoardFetchResult(
            ok=True,
            postings=[
                workday_posting(1),
                workday_posting(2, title="Kernel Engineer"),  # "python" is only in its description
                workday_posting(3, title="Engineering Manager"),
                workday_posting(4, location="US, CA, Santa Clara"),
                workday_posting(5),
                workday_posting(6),
            ],
            describe=describe,
        )

    result = run(fetch)
    # The site searched by the keywords and places; they are passed on to it.
    assert asked == [{"locations": ["israel"], "keywords": ["python"]}]
    entry = result["results"][0]
    assert (entry["fetched"], entry["duplicate"], entry["filtered_out"], entry["created"], entry["over_limit"]) == (
        6, 1, 2, 2, 1,
    )
    # One description request per posting filed, none for the rest.
    assert described == ["JR0002", "JR0005"]
    filed = captures(source_platform="workday", capture_method="ats_board_poll")
    assert [(c.external_job_id, c.title, c.company, c.description_text) for c in filed] == [
        ("JR0002", "Kernel Engineer", "Acme", "Full text of JR0002."),
        ("JR0005", "Engineer 5", "Acme", "Full text of JR0005."),
    ]


def test_a_board_read_in_full_is_passed_over_for_a_day(discovery_client):
    add_source(token="full", name="Full")
    add_source(token="more", name="More", created_at=NOW + timedelta(minutes=1))
    add_source(token="down", name="Down", created_at=NOW + timedelta(minutes=2))
    set_filters(discovery_client, max_new_per_run=2)
    down = BoardFetchResult(ok=False, postings=[], error="no", error_kind="unavailable")
    discovery = _mod("app.discovery")

    def read(hours, **kwargs):
        fetch = FakeFetch({"full": board(posting(1)), "more": board(posting(2), posting(3), posting(4)), "down": down})
        with session() as db:
            discovery.run_discovery(db, fetch=fetch, now=NOW + timedelta(hours=hours), **kwargs)
        return [token for _, token in fetch.calls]

    assert read(0) == ["full", "more", "down"]
    # "More" still had jobs waiting and "down" failed: both are read again.
    assert read(1) == ["more", "down"]
    assert read(2) == ["down"]
    assert read(3, again=True) == ["full", "more", "down"]
    assert read(24) == ["full", "more", "down"]
    set_filters(discovery_client, max_new_per_run=5)
    assert read(25) == ["full", "more", "down"]


def test_descriptions_are_read_a_few_at_a_time_and_a_refused_one_is_not_filed(discovery_client, monkeypatch):
    add_source(provider="workday", token=WORKDAY_TOKEN, name="Acme")
    monkeypatch.setattr(_mod("app.discovery"), "MAX_DESCRIBED", 3)

    def fetch(provider, board_token, **kwargs):
        return BoardFetchResult(
            ok=True,
            postings=[workday_posting(n) for n in range(1, 6)],
            describe=lambda item: "" if item.external_job_id == "JR0002" else "Text.",
        )

    entry = run(fetch)["results"][0]
    assert (entry["created"], entry["over_limit"]) == (2, 3)
    filed = captures(source_platform="workday", capture_method="ats_board_poll")
    assert [c.external_job_id for c in filed] == ["JR0001", "JR0003"]


def test_workday_security_check_is_the_sources_error_and_other_sources_go_on(discovery_client):
    add_source(provider="workday", token=WORKDAY_TOKEN, name="Acme")
    add_source(token="example-co")
    fetch = FakeFetch({
        WORKDAY_TOKEN: failure("rate_limited", "rate limited by the vendor (HTTP 429)"),
        "example-co": board(posting(1)),
    })
    result = run(fetch)
    assert [(r["provider"], r["error_kind"], r["created"]) for r in result["results"]] == [
        ("workday", "rate_limited", 0),
        ("greenhouse", None, 1),
    ]


# ---- Postings a board stops listing ----------------------------------------


def _gone() -> dict[str, bool]:
    return {c.title: c.gone_at is not None for c in captures()}


def test_a_posting_its_board_no_longer_lists_leaves_the_review_list(discovery_client):
    add_source()
    run(lambda *_: board(posting(1), posting(2), posting(3)))
    first = captures(title="Engineer 3")[0].id
    discovery_client.post(f"/captures/{first}/dismiss")

    run(lambda *_: board(posting(1)))
    assert _gone() == {"Engineer 1": False, "Engineer 2": True, "Engineer 3": False}
    assert discovery_client.get("/inbox-shortlist").json()["waiting"] == 1
    row = next(c for c in discovery_client.get("/captures").json() if c["title"] == "Engineer 2")
    assert row["gone_at"].startswith("2025-03-01T12:00:00")

    # Listed again: back on the list, not filed twice.
    run(lambda *_: board(posting(1), posting(2)))
    assert _gone()["Engineer 2"] is False
    assert len(captures()) == 3


def test_only_a_full_answer_from_the_same_board_retires_a_posting(discovery_client):
    add_source()
    run(lambda *_: board(posting(1)))
    for answer in (failure(), board()):
        run(lambda *_: answer)
        assert _gone() == {"Engineer 1": False}
    other = add_source(token="other-co", name="Other Corp")
    run(lambda *_: board(posting(9, external_job_id="other-co:9")), source_ids=[other])
    assert _gone()["Engineer 1"] is False


def test_a_board_read_by_search_retires_nothing(discovery_client):
    add_source(provider="amazon", token="ISR", name="Amazon")
    run(lambda *_, **__: board(posting(1, provider="amazon")))
    run(lambda *_, **__: board(posting(2, provider="amazon")))
    assert not any(_gone().values())
