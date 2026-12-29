"""Jobs shared in a chat, as the extension hands them over."""

from __future__ import annotations

import sys

import pytest

GONG = "https://job-boards.greenhouse.io/gongio/jobs/46"
KLA = "https://kla.wd1.myworkdayjobs.com/Search/job/Yavne-Israel/Algorithm-Engineer_26"
INTUIT = "https://jobs.intuit.com/job/petah-tikva/ai-science-intern/27595/1049"


@pytest.fixture
def discovery_client(request):
    for name in ("app.chat_jobs", "app.discovery", "app.routers.discovery", "app.discovery_settings"):
        sys.modules.pop(name, None)
    return request.getfixturevalue("client")


@pytest.fixture
def post(discovery_client):
    from app.job_boards import BoardFetchResult, NormalizedPosting
    from app.routers.discovery import get_board_fetcher
    from app.main import app

    asked = []

    def posting(number, title, location="Tel Aviv, Israel"):
        url = f"https://job-boards.greenhouse.io/gongio/jobs/{number}"
        return NormalizedPosting(
            "greenhouse", f"gongio:{number}", title, None, location, None, url, url, "Build Python services", None
        )

    def fetch(provider, token):
        asked.append((provider, token))
        if token == "down":
            return BoardFetchResult(ok=False, error="down", error_kind="unavailable")
        return BoardFetchResult(ok=True, postings=[posting(46, "Senior Backend Engineer"), posting(47, "Seller", "Austin")])

    app.dependency_overrides[get_board_fetcher] = lambda: fetch
    discovery_client.put(
        "/discovery/filters",
        json={"include_keywords": ["python"], "exclude_keywords": ["product manager"], "locations": ["israel"], "remote_ok": False, "max_new_per_run": 50},
    ).raise_for_status()

    def send(*jobs, **extra):
        response = discovery_client.post("/discovery/chat-jobs", json={"jobs": list(jobs), **extra})
        response.raise_for_status()
        return response.json()

    send.asked = asked
    yield send
    app.dependency_overrides.pop(get_board_fetcher, None)


def test_each_kind_of_link_is_filed_with_what_is_known(discovery_client, post):
    result = post(
        {"url": GONG, "title": "Senior AI Backend Engineer", "company": "Gong"},
        {"url": KLA, "title": "Algorithm Engineer", "external_job_id": "26", "location": "Yavne, Israel", "description": "<p>Python and C++</p>"},
        {"url": INTUIT, "title": "AI Science Intern"},
    )
    assert result == {
        "status": "completed", "created": 3, "duplicate": 0, "filtered_out": 0, "over_limit": 0, "closed": 0, "unreadable": 0
    }
    rows = {row["company"]: row for row in discovery_client.get("/captures").json()}
    assert set(rows) == {"Gong", "KLA", "Intuit"}
    assert {row["capture_method"] for row in rows.values()} == {"chat_share"}
    assert not any(row["user_confirmed"] for row in rows.values())
    # The board's own title and text win over the message's.
    assert (rows["Gong"]["title"], rows["Gong"]["description_text"]) == ("Senior Backend Engineer", "Build Python services")
    assert (rows["KLA"]["source_platform"], rows["KLA"]["external_job_id"]) == ("workday", "26")
    assert rows["KLA"]["description_text"] == "Python and C++"
    assert rows["Intuit"]["description_text"] == ""


def test_known_closed_and_unwanted_jobs_are_not_filed(discovery_client, post):
    post({"url": GONG, "title": "x"})
    result = post(
        {"url": GONG + "?utm_source=whatsapp", "title": "again"},
        {"url": GONG[:-2] + "47", "title": "wrong place"},
        {"url": GONG[:-2] + "99", "title": "taken down"},
        {"url": INTUIT, "title": "Senior Product Manager"},
        {"url": "https://jobs.example.com/job/1"},
    )
    assert (result["created"], result["duplicate"], result["filtered_out"]) == (0, 1, 2)
    assert (result["closed"], result["unreadable"]) == (1, 1)
    # One request per board, however many of its jobs were shared.
    assert post.asked == [("greenhouse", "gongio")] * 2


def test_a_board_that_does_not_answer_leaves_the_title(discovery_client, post):
    assert post({"url": "https://jobs.lever.co/down/ab-1", "title": "Data Engineer"})["created"] == 1
    row = discovery_client.get("/captures").json()[0]
    assert (row["title"], row["company"]) == ("Data Engineer", "Down")


def test_jobify_jobs_are_named_as_such_and_not_filed_twice(discovery_client, post):
    post({"url": GONG, "title": "x", "company": "Gong"})  # its board calls it Senior Backend Engineer
    linkedin = {
        "url": "https://www.linkedin.com/jobs/view/4400000001",
        "title": "מפתח Python",
        "company": "Example Ltd",
        "location": "רעננה, Israel",
        "description": "Python < 3.14\n\nAnd SQL",
    }
    copy = {"url": "https://jobify360.co.il/jobs/ab12-id", "title": "senior backend engineer", "company": "GONG"}
    nameless = {"url": "https://jobify360.co.il/jobs/ab13-id", "title": "Python Developer", "location": "Israel"}
    result = post(linkedin, copy, nameless, source="jobify")
    assert (result["created"], result["duplicate"]) == (2, 1)
    rows = {row["title"]: row for row in discovery_client.get("/captures").json()}
    assert rows["מפתח Python"]["capture_method"] == "job_site_page"
    assert rows["מפתח Python"]["source_platform"] == "linkedin"
    assert rows["מפתח Python"]["description_text"] == "Python < 3.14\n\nAnd SQL"
    assert not rows["Python Developer"]["company"]  # Jobify is not the employer

    again = post(linkedin, source="jobify")
    assert (again["status"], again["created"], again["duplicate"]) == ("completed", 0, 1)


def test_a_link_must_be_a_web_address(discovery_client):
    assert discovery_client.post("/discovery/chat-jobs", json={"jobs": [{"url": "javascript:alert(1)", "title": "x"}]}).status_code == 422


def test_the_company_in_a_comeet_address():
    from app.chat_jobs import company_from_address

    assert company_from_address("https://www.comeet.com/jobs/cyera/17.008/senior-ai-researcher/2B.D67") == "Cyera"


@pytest.mark.parametrize(
    "url, board",
    [
        ("https://jobs.eu.lever.co/mobileye/ab-1/apply", ("lever", "mobileye@eu", "mobileye:ab-1")),
        ("https://jobs.ashbyhq.com/acme/ab-1", ("ashby", "acme", "acme:acme/ab-1")),
        ("https://boards.greenhouse.io/acme/jobs/7", ("greenhouse", "acme", "acme:7")),
        ("https://job-boards.greenhouse.io/acme", None),
        ("https://jobs.intuit.com/job/a/b", None),
    ],
)
def test_the_board_behind_an_address(url, board):
    from app.chat_jobs import board_of

    assert board_of(url) == board
