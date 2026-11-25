# 204 — Add Comeet as a discovery provider

## Goal

Most Israeli companies publish their openings through Comeet, which discovery cannot read. Add Comeet as a fourth watchlist provider so those companies can be watched like Greenhouse, Lever and Ashby boards.

## Background

Read these first:

- `docs/adr/012-assisted-job-discovery.md` and `docs/contracts/job_discovery.md`.
- `backend/app/job_boards.py` and `backend/tests/test_job_boards.py` — the fetcher pattern, limits and fixtures.
- `backend/app/routers/discovery.py` (`parse_board_url`, sources CRUD), `backend/app/models.py` (`DiscoverySource`), `backend/app/db.py` (`ensure_runtime_columns`), `backend/app/discovery.py`.
- `frontend/src/components/discover/WatchlistSection.tsx`, `discoverModel.ts`, `frontend/src/api/types.ts`.

Facts about Comeet, confirmed against the live service on 2026-11-25 (do not re-check them over the network):

- Comeet publishes a Careers API for listing a company's published positions on its own site. One request lists them: `GET https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions?token={token}&details=true`. It needs no login, cookie or header.
- `company_uid` looks like `E6.001`. `token` is an uppercase hex string of about 37 characters. Both are public: Comeet's script embeds them in the company's careers page, and Comeet's hosted page `https://www.comeet.com/jobs/{slug}/{company_uid}` contains them in page JSON as `"company_uid": "E6.001", "token": "…"`. A position's hosted page `https://www.comeet.com/jobs/{slug}/{company_uid}/{position-slug}/{position_uid}` contains the same pair.
- The response is a JSON list. Each position has `name`, `uid` (like `CC.372`), `company_name`, `department`, `location` (`name`, `country`, `city`, `is_remote`), `workplace_type`, `employment_type`, `experience_level`, `time_updated` (ISO, UTC), `url_active_page`, `url_comeet_hosted_page`, and with `details=true` a `details` list of sections, each with a name and an HTML value.
- A wrong uid or token gives HTTP 400 with a JSON `message`. A company with nothing published gives an empty list. Comeet throttles by IP when many requests arrive quickly.

## Scope

### Backend

- Add provider `comeet` to `fetch_postings`. One GET per company per run, same user agent, timeout, size cap and no-redirect rule as the other providers.
- Normalize: title from `name`; company from `company_name`; location from `location.name`; `remote` true when `location.is_remote` is true or `workplace_type` is remote; URL from `url_active_page`, falling back to `url_comeet_hosted_page` (http or https only); description from the `details` sections converted from HTML to text with the section names as headings; `posted_at` from `time_updated`. External id is `<company_uid>:<position uid>`, the same shape the other providers use.
- A source now needs the Comeet token as well as the company uid. Add a nullable column to `DiscoverySource` for it (through `ensure_runtime_columns`), required for `comeet` and rejected for the other providers. The uid is the `board_token`. Uniqueness stays on provider plus `board_token`.
- The token is not a secret, but treat it with care: never log it, never put it in run records, error messages or diagnostics, and return it from the API only masked (last four characters) so the UI can show that one is set.
- Adding a source: accept either explicit `provider`, `board_token` and the token, or a `board_url` on `www.comeet.com` of the form `/jobs/{slug}/{company_uid}` (with or without a position path). For the URL form, make one GET to that hosted page on `www.comeet.com` and read `company_uid`, `token` and the company name from it. This lookup talks only to `www.comeet.com` over https, follows no redirect to another host, has the usual timeout and size cap, and happens only when the user adds the source. If the page has no token, return 422 with a message that says to enter the uid and token by hand.
- Errors: HTTP 400 from the API becomes the existing invalid-source error kind for that source; throttling or 5xx becomes the existing unavailable kind. Other sources in the run are unaffected.

### Frontend

- The watchlist accepts a Comeet URL, shows the provider as "Comeet", and offers the uid and token fields when the provider is Comeet and no URL is given. Show the masked token, never the full one.
- Add a short hint: where to find a company's Comeet link (open any job on the company's careers page; the address is on `comeet.com/jobs/…`).

### Documents

- `docs/adr/012-assisted-job-discovery.md`: under Notes, one line saying Comeet's Careers API is added as a fourth source of the same kind, and that adding a Comeet source by URL makes one lookup request to Comeet's hosted page. Change nothing else.
- `docs/contracts/job_discovery.md`: the provider, endpoint, field mapping, id form, token handling and the add-by-URL lookup.

## Allowed files

- `backend/app/job_boards.py`
- `backend/app/discovery.py`
- `backend/app/routers/discovery.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/app/schemas.py`
- `backend/tests/test_job_boards.py`
- `backend/tests/test_discovery_sources.py`
- `backend/tests/test_discovery_run.py`
- `backend/tests/test_discovery_comeet.py`
- `backend/tests/fixtures/job_boards/**`
- `frontend/src/components/discover/**`
- `frontend/src/api/index.ts`
- `frontend/src/api/types.ts`
- `frontend/src/test/discoverPage.test.tsx`
- `docs/adr/012-assisted-job-discovery.md` (the one Notes line only)
- `docs/contracts/job_discovery.md`
- `agent_tasks/204-discovery-comeet-provider.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Fetching a company's own careers site to find its Comeet id. Only `www.comeet.com` is contacted for the lookup.
- Extension capture of Comeet pages with a matching id (follow-up).
- Other vendors (Workable, SmartRecruiters, Workday).

## Constraints on building and testing

- No network request of any kind while building or testing: not to Comeet, not to any company site. Tests inject a fake opener, as the existing board tests do.
- Fixtures are invented (Example Corp, uid `ZZ.001`, an invented hex token, example.com URLs), shaped as described under Background.
- Never read the real database, `candidate_context/` or `runs/`.

## Acceptance criteria

- An invented Comeet response normalizes to postings with title, company, location, remote flag, URL, text description and `ZZ.001:<position uid>` ids.
- A discovery run over a Comeet source files captures and dedupes like any other provider.
- Adding by hosted URL performs exactly one request, to `www.comeet.com`, and stores uid, token and company name; a URL on any other host is rejected without a request.
- The token never appears in logs, run records, error text or unmasked API responses.
- An existing database upgrades without manual steps, and existing sources and tests are unchanged.
- The watchlist shows Comeet sources and can add one by URL or by uid and token.

## Verification

```bash
python -m pytest backend/tests/test_job_boards.py backend/tests/test_discovery_comeet.py backend/tests/test_discovery_sources.py
python -m pytest backend/tests
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add Comeet as a discovery provider (task 204)
```

Do not push.
