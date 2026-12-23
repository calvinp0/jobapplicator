ALLOWED_ORIGIN = "http://localhost:5173"
DISALLOWED_ORIGIN = "https://evil.example"


def test_cors_simple_request_echoes_allowed_origin(client):
    response = client.get("/jobs", headers={"Origin": ALLOWED_ORIGIN})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


def test_cors_preflight_allows_get_from_allowed_origin(client):
    response = client.options(
        "/jobs",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN
    assert "GET" in response.headers.get("access-control-allow-methods", "")


def test_cors_disallowed_origin_is_not_echoed(client):
    response = client.get("/jobs", headers={"Origin": DISALLOWED_ORIGIN})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") != DISALLOWED_ORIGIN


def test_cors_allows_firefox_extension_origin(client):
    moz_origin = "moz-extension://12345678-1234-1234-1234-1234567890ab"
    response = client.options(
        "/captures",
        headers={
            "Origin": moz_origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == moz_origin


def test_cors_allows_chrome_extension_origin(client):
    chrome_origin = "chrome-extension://aaaabbbbccccddddeeeeffff00001111"
    response = client.options(
        "/captures",
        headers={
            "Origin": chrome_origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == chrome_origin


def test_the_site_can_read_the_id_of_slow_work(client):
    """On its own port the site saw "202" but not the id, and took the "still
    working" answer for the result."""
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})
    exposed = response.headers["access-control-expose-headers"].lower().split(", ")
    assert "x-background-request" in exposed
    assert "content-disposition" in exposed
