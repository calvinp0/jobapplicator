"""The app on one port, and who may reach it at a public address."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

SITE = "https://jobs.example.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ACCESS = {
    "JOBAPPLY_PUBLIC_URL": SITE,
    "JOBAPPLY_ACCESS_TEAM": "example",
    "JOBAPPLY_ACCESS_AUD": "aud-tag",
    "JOBAPPLY_ACCESS_EMAILS": "Maya@example.com",
    "JOBAPPLY_ACCESS_SERVICE_TOKENS": "abc.access",
}


def token(key=KEY, algorithm="RS256", **claims):
    now = int(time.time())
    payload = {
        "type": "app",
        "aud": ["aud-tag"],
        "iss": "https://example.cloudflareaccess.com",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "email": "maya@example.com",
        **claims,
    }
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, key, algorithm=algorithm)


def signed(origin=SITE, **claims):
    headers = {"Cf-Access-Jwt-Assertion": token(**claims)}
    return {**headers, "Origin": origin} if origin else headers


@pytest.fixture()
def site(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<title>the site</title>")
    (folder / "assets" / "app-1.js").write_text("run()")
    (tmp_path / "secret.txt").write_text("private")
    return folder


@pytest.fixture()
def serve(client, site, monkeypatch):
    """``client`` first, so the API uses this test's own database."""

    def make(env=None, base_url="http://localhost", find_key=lambda _token: KEY.public_key()):
        for name in ACCESS:
            monkeypatch.delenv(name, raising=False)
        for name, value in (env or {}).items():
            monkeypatch.setenv(name, value)
        from app.server import create_server

        return TestClient(create_server(site, find_key), base_url=base_url, follow_redirects=False)

    return make


@pytest.fixture()
def public(serve):
    return serve(ACCESS, base_url=SITE)


def test_the_site_and_the_api_share_a_port(serve):
    web = serve()
    assert web.get("/api/health").json() == {"status": "ok"}
    assert web.get("/api/jobs").json() == []
    for page in ("/", "/jobs", "/jobs/123/apply", "/settings?gmail=connected"):
        response = web.get(page)
        assert response.status_code == 200 and "the site" in response.text, page
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-frame-options"] == "DENY"
    script = web.get("/assets/app-1.js")
    assert script.text == "run()" and "immutable" in script.headers["cache-control"]


def test_missing_things_are_not_answered_with_the_site(serve):
    web = serve()
    assert web.get("/assets/gone.js").status_code == 404
    assert web.get("/api/nothing").status_code == 404
    assert "private" not in web.get("/%2e%2e/secret.txt").text


def test_a_local_server_answers_only_local_addresses(serve):
    assert serve(base_url="http://attacker.example").get("/api/jobs").status_code == 400


def test_the_apis_startup_runs(serve, monkeypatch):
    from app import run_background

    calls = []
    monkeypatch.setattr(run_background, "recover_interrupted_runs", lambda: calls.append(1))
    with serve():
        assert calls == [1]


@pytest.mark.parametrize("name", ["JOBAPPLY_ACCESS_TEAM", "JOBAPPLY_ACCESS_AUD", "JOBAPPLY_ACCESS_EMAILS"])
def test_a_public_address_without_a_sign_in_does_not_start(serve, name):
    with pytest.raises(RuntimeError, match=name):
        serve({k: v for k, v in ACCESS.items() if k != name})


@pytest.mark.parametrize("url", ["http://jobs.example.com", "jobs.example.com", "https://jobs.example.com/app"])
def test_a_wrong_public_address_does_not_start(serve, url):
    with pytest.raises(ValueError, match="JOBAPPLY_PUBLIC_URL"):
        serve({**ACCESS, "JOBAPPLY_PUBLIC_URL": url})


def test_nothing_is_served_without_a_sign_in(public):
    for path in ("/", "/assets/app-1.js", "/api/jobs", "/api/health", "/api/docs", "/api/openapi.json"):
        assert public.get(path).status_code == 401, path
    assert public.post("/api/jobs", json={}).status_code == 401
    assert public.get("/healthz").json() == {"status": "ok"}


def test_the_owner_gets_in(public):
    assert public.get("/", headers=signed(origin=None)).status_code == 200
    assert public.get("/api/jobs", headers=signed(origin=None)).json() == []
    created = public.post("/api/jobs", headers=signed(), json={"source_platform": "manual", "company": "Acme", "title": "Engineer", "description_text": "x"})
    assert created.status_code == 201


@pytest.mark.parametrize(
    "claims",
    [
        {"email": "someone@example.com"},
        {"email": None},
        {"aud": ["another-app"]},
        {"iss": "https://other.cloudflareaccess.com"},
        {"exp": int(time.time()) - 3600},
        {"exp": None},
        {"nbf": int(time.time()) + 3600},
        {"type": "org"},
        {"key": OTHER_KEY},
        {"email": None, "common_name": "unknown.access"},
    ],
)
def test_other_sign_ins_are_refused(public, claims):
    assert public.get("/api/jobs", headers=signed(**claims)).status_code == 403


def test_unsigned_and_wrongly_signed_tokens_are_refused(public):
    for value in (token(None, "none"), token("x" * 32, "HS256"), "nonsense", ""):
        response = public.get("/api/jobs", headers={"Cf-Access-Jwt-Assertion": value})
        assert response.status_code == 403, value


def test_two_tokens_are_refused(public):
    headers = [("Cf-Access-Jwt-Assertion", token()), ("Cf-Access-Jwt-Assertion", "x")]
    assert public.get("/api/jobs", headers=headers).status_code == 401


def test_writes_from_other_sites_are_refused(public):
    job = {"source_platform": "manual", "company": "Acme", "title": "Engineer", "description_text": "x"}
    for origin in ("https://attacker.example", "null", "moz-extension://abc", None):
        assert public.post("/api/jobs", headers=signed(origin), json=job).status_code == 403, origin
    assert public.get("/api/jobs", headers=signed()).json() == []


def test_the_extension_uses_its_own_token(public):
    ext = {"email": None, "sub": "", "common_name": "abc.access"}
    job = {"source_platform": "manual", "company": "Acme", "title": "Engineer", "description_text": "x"}
    assert public.post("/api/jobs", headers=signed("moz-extension://abc", **ext), json=job).status_code == 201
    assert public.post("/api/jobs", headers=signed("https://attacker.example", **ext), json=job).status_code == 403


def test_unreadable_keys_close_the_app(serve):
    def fail(_token):
        raise jwt.PyJWKClientConnectionError("offline")

    assert serve(ACCESS, SITE, fail).get("/api/jobs", headers=signed()).status_code == 503


def test_files_do_not_open_on_the_server(public, monkeypatch):
    from app.routers import files

    monkeypatch.setattr(files, "_spawn_open_command", lambda _p: pytest.fail("opened"))
    assert public.post("/api/files/open", headers=signed(), json={"path": "/x"}).status_code == 409


def test_google_sends_the_browser_back_to_the_address_in_use(monkeypatch):
    from app.public_address import gmail_redirect_uri, site_url

    local = "http://localhost:8000/gmail/oauth/callback"
    monkeypatch.delenv("JOBAPPLY_PUBLIC_URL", raising=False)
    assert gmail_redirect_uri() == gmail_redirect_uri(local) == local
    assert site_url("/settings") == "http://localhost:5173/settings"
    monkeypatch.setenv("JOBAPPLY_PUBLIC_URL", SITE + "/")
    public = SITE + "/api/gmail/oauth/callback"
    assert gmail_redirect_uri() == gmail_redirect_uri(local) == public
    assert gmail_redirect_uri("https://mine.example.com/cb") == "https://mine.example.com/cb"
    assert site_url("/settings") == SITE + "/settings"
