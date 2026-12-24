"""Connections from LinkedIn's file, matched to jobs, and the asks recorded (ADR-019)."""

from __future__ import annotations

import pytest

from app import introductions

FILE = """\ufeffNotes:
"When exporting your connection data, you may notice that some of the email addresses are missing."

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Dana,Example,https://www.linkedin.com/in/dana-example,dana@example.com,Acme Ltd.,"Senior Software Engineer, Backend",12 Dec 2024
Noa,Sample,https://www.linkedin.com/in/noa-sample,,ACME,Talent Acquisition Partner,01 Jan 2023
Avi,Test,https://evil.example/in/avi,,Acme (Israel),Account Manager,
Tal,Other,,,Acme Robotics,ML Engineer,03 Mar 2022
Lee,Else,,,Different Co,Data Scientist,03 Mar 2022
,,,,,,05 May 2021
"""


def _job(client, company="Acme", title="ML Engineer"):
    import sys

    db = sys.modules["app.db"].SessionLocal()
    try:
        job = sys.modules["app.models"].Job(
            source_platform="lever", company=company, title=title, description_text="x", canonical_url="https://jobs.example.com/1"
        )
        db.add(job)
        db.commit()
        return job.id
    finally:
        db.close()


def test_the_file_is_read_past_its_notes_and_without_emails():
    people = introductions.read_connections(FILE)
    assert [p.name for p in people] == ["Dana Example", "Noa Sample", "Avi Test", "Tal Other", "Lee Else"]
    assert people[0].position == "Senior Software Engineer, Backend"
    assert people[0].connected_on.isoformat() == "2024-12-12"
    assert people[2].linkedin_url is None and people[2].connected_on is None
    assert "dana@example.com" not in repr(people)


@pytest.mark.parametrize("text", ["", "a,b\n1,2\n", "First Name,Last Name,Company,Position\n"])
def test_another_file_is_refused(text):
    with pytest.raises(introductions.ConnectionsFileError):
        introductions.read_connections(text)


@pytest.mark.parametrize(
    ("theirs", "wanted", "match"),
    [
        ("Intel Corporation", "Intel", "yes"),
        ("NVIDIA", "Nvidia (careers site)", "yes"),
        ("Amazon Web Services (AWS)", "Amazon", "yes"),
        ("Mobileye", "mobileye", "yes"),
        ("Via Transportation", "Via", "maybe"),
        ("Unit 8200", "unit", "maybe"),
        ("Viasat", "Via", None),
        ("", "Via", None),
        ("Israel Ltd", "Global Inc", None),
    ],
)
def test_company_names_are_compared_by_word(theirs, wanted, match):
    assert introductions.same_employer(theirs, wanted) == match


@pytest.mark.parametrize(
    ("position", "field"),
    [
        ("Senior Software Engineer", "technical"), ("Head of AI", "technical"), ("DevOps Team Lead", "technical"),
        ("Technical Recruiter", "recruiting"), ("HR Business Partner", "recruiting"),
        ("Mechanical Engineer", "other"), ("Account Executive", "other"), ("Maintenance", "other"), ("", "other"),
    ],
)
def test_the_field_comes_from_the_job_title(position, field):
    assert introductions.field_of(position) == field


def test_a_file_without_companies_says_why_it_is_no_use(client):
    text = 'Notes:\n"This file contains your LinkedIn connections."\n\nFirst Name,Last Name,URL,Connected On\nDana,Example,,12 Dec 2024\n'
    refused = client.put("/contacts", json={"csv": text})
    assert refused.status_code == 422
    assert "20 December 2026" in refused.json()["detail"]["message"]


def test_connections_at_the_jobs_company_your_field_first(client):
    job = _job(client)
    assert client.get(f"/jobs/{job}/introductions").json() == {"connections": 0, "contacts": [], "introductions": [], "introducers": []}
    assert client.put("/contacts", json={"csv": FILE}).json()["total"] == 5
    view = client.get(f"/jobs/{job}/introductions").json()
    assert [(c["name"], c["field"], c["match"]) for c in view["contacts"]] == [
        ("Dana Example", "technical", "yes"), ("Noa Sample", "recruiting", "yes"),
        ("Avi Test", "other", "yes"), ("Tal Other", "technical", "maybe"),
    ]
    assert client.get("/jobs/nope/introductions").status_code == 404


def test_a_new_file_replaces_the_list_and_a_wrong_one_does_not(client):
    client.put("/contacts", json={"csv": FILE})
    bad = client.put("/contacts", json={"csv": "a,b\n1,2"})
    assert bad.status_code == 422 and "Connections.csv" in bad.json()["detail"]["message"]
    assert client.get("/contacts").json()["total"] == 5
    client.put("/contacts", json={"csv": "First Name,Last Name,Company,Position\nNew,Person,Acme,CTO\n"})
    assert client.get("/contacts").json()["total"] == 1
    assert client.delete("/contacts").status_code == 204
    assert client.get("/contacts").json() == {"total": 0, "imported_at": None}


def test_asks_are_recorded_followed_and_kept_without_the_contacts(client):
    job, other = _job(client), _job(client, company="Different Co")
    made = client.post("/introductions", json={"job_id": job, "connector_name": " Sam Friend ", "employee_name": "Dana Example"})
    assert made.status_code == 201, made.text
    row = made.json()
    assert (row["connector_name"], row["company"], row["status"], row["job_title"]) == ("Sam Friend", "Acme", "to_ask", "ML Engineer")
    # An ask about the company alone shows on its jobs, and on no other's.
    client.post("/introductions", json={"company": "Acme Ltd", "connector_name": "Sam Friend"})
    assert len(client.get(f"/jobs/{job}/introductions").json()["introductions"]) == 2
    assert client.get(f"/jobs/{other}/introductions").json()["introductions"] == []

    asked = client.patch(f"/introductions/{row['id']}", json={"status": "asked", "note": "Sent a message"}).json()
    assert asked["status"] == "asked" and asked["status_at"] > row["status_at"] and asked["note"] == "Sent a message"
    again = client.patch(f"/introductions/{row['id']}", json={"status": "asked"}).json()
    assert again["status_at"] == asked["status_at"]
    client.delete("/contacts")
    assert len(client.get("/introductions").json()) == 2
    assert client.delete(f"/introductions/{row['id']}").status_code == 204
    assert client.delete(f"/introductions/{row['id']}").status_code == 404


def test_an_ask_needs_a_person_and_a_company(client):
    assert client.post("/introductions", json={"company": "Acme", "connector_name": "  "}).status_code == 422
    assert client.post("/introductions", json={"connector_name": "Sam"}).status_code == 422
    assert client.post("/introductions", json={"job_id": "nope", "connector_name": "Sam"}).status_code == 404
    assert client.patch("/introductions/nope", json={"status": "asked"}).status_code == 404


SEARCH = "https://www.linkedin.com/search/results/people/?keywords=Acme&network=%5B%22S%22%5D&connectionOf="


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        (SEARCH + "%5B%22ACoAAExample_-1%22%5D", "ACoAAExample_-1"),
        (SEARCH + "ACoAAExample_-1", "ACoAAExample_-1"),
        (SEARCH + "%5B%22ACoAAExample1%22%2C%22ACoAAExample2%22%5D", None),
        (SEARCH, None),
        (SEARCH.replace("www.linkedin.com", "linkedin.com.evil.example") + "ACoAAExample1", None),
        ("https://www.linkedin.com/in/dana-example", None),
        ("https://[bad", None),
    ],
)
def test_the_person_a_search_is_limited_to(link, expected):
    assert introductions.member_id_from(link) == expected


def test_introducers_are_saved_once_and_shown_on_every_job(client):
    refused = client.post("/introducers", json={"name": "Sam Friend", "link": "https://www.linkedin.com/in/sam"})
    assert refused.status_code == 422 and "Connections of" in refused.json()["detail"]["message"]
    link = SEARCH + "%5B%22ACoAAExample1%22%5D"
    client.post("/introducers", json={"name": "Sam", "link": link})
    saved = client.post("/introducers", json={"name": "Sam Friend", "link": link}).json()
    assert [(p["name"], p["member_id"]) for p in saved] == [("Sam Friend", "ACoAAExample1")]
    assert client.get(f"/jobs/{_job(client)}/introductions").json()["introducers"] == saved
    assert client.delete(f"/introducers/{saved[0]['id']}").status_code == 204
    assert client.get("/introducers").json() == []
    assert client.delete(f"/introducers/{saved[0]['id']}").status_code == 404
