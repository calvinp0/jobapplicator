# 173 — Add Greenhouse, Lever, and Ashby job-board fetchers

## Goal

Add a pure, well-tested module that turns a public job-board response into the normalized posting shape from the discovery contract. Keeping it free of database and scheduling concerns lets it run in parallel with task 172.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/job_discovery.md` — the normalized posting shape.
- `backend/app/url_canonicalizer.py` — canonical URL rules already used for captures.
- `backend/app/local_llm.py` — the project uses the standard-library `urllib` for outbound HTTP; do not add an HTTP dependency.

Depends on: `171-adr-assisted-job-discovery`.

## Scope

- Add `backend/app/job_boards.py` with one fetcher per provider behind a common `fetch_postings(provider, board_token, *, opener=None, timeout=20) -> BoardFetchResult`.
- Before writing each fetcher, read the vendor's current public job-board API documentation and record the endpoint used in a module docstring. Do not guess endpoint shapes from memory.
- Normalize each posting to: `provider`, `external_job_id`, `title`, `company_name`, `location`, `remote` (bool or None), `url`, `canonical_url`, `description_text` (HTML stripped to readable text), `posted_at` (or None).
- `BoardFetchResult` carries `ok`, `postings`, `error`, `error_kind` (`not_found`, `rate_limited`, `unavailable`, `bad_payload`). The function never raises on a transport or parse failure.
- Send a generic `User-Agent` (`jobapply-local/1`) with no personal details.
- Add recorded-shape JSON fixtures under `backend/tests/fixtures/job_boards/` with invented company and posting data. Tests inject a fake opener; no test touches the network.

## Allowed files

- `backend/app/job_boards.py`
- `backend/tests/test_job_boards.py`
- `backend/tests/fixtures/job_boards/**`
- `agent_tasks/173-backend-ats-board-fetchers.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Writing to the database.
- Filtering by keyword (task 174).
- Any provider that needs authentication.

## Acceptance criteria

- Each provider has a fixture-driven test covering a normal board, an empty board, and a malformed payload.
- HTTP 404 maps to `not_found`, 429 to `rate_limited`, connection errors and 5xx to `unavailable`.
- HTML descriptions are converted to plain text with paragraph and bullet breaks preserved.
- The test suite makes no network calls.

## Verification

```bash
python -m pytest backend/tests/test_job_boards.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add Greenhouse, Lever, and Ashby job-board fetchers (task 173)
```

Do not push.
