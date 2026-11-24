# Contract: Assisted Job Discovery

This document is the contract for assisted job discovery: a watchlist of
company job boards that the backend polls for new postings, and the
unconfirmed captures it files from them. The decision and its limits are in
[ADR-012](../adr/012-assisted-job-discovery.md). This contract supplies the
exact names, shapes and side effects that the backend and frontend tasks
share, so they do not drift.

It builds on the existing capture contract in
[`browser_extension_capture.md`](browser_extension_capture.md): discovery
fills the same `JobCapture` table, reuses the same URL canonicalizer, and
leaves the same `POST /captures/{id}/confirm` step in place.

Examples use neutral placeholders (`Example Corp`, `example-co`,
`<board_token>`, `example.com`).

## Rules in force

- Discovery reads only public, unauthenticated job-board endpoints of
  Greenhouse, Lever and Ashby, for boards on the user's watchlist.
- Discovered postings are unconfirmed `JobCapture` rows. They are never
  auto-confirmed. A `Job` exists only after `POST /captures/{id}/confirm`.
- Discovery inserts its `JobCapture` rows server-side. It never calls
  `POST /captures` and never reaches that endpoint's auto-confirm branch
  (`_is_complete` in `backend/app/routers/captures.py`). That branch would
  turn nearly every ATS posting straight into a `Job`.
- Submission stays manual (ADR-003). Discovery does not prefill, attach or
  submit anything.
- The browser extension's no-polling rule in
  [`browser_extension_capture.md`](browser_extension_capture.md) still
  applies to the extension. Discovery is a separate provider on the backend:
  it follows no links and reads only the boards on the watchlist, so it is not
  "background crawling" or "autonomous browsing".

## Providers

| Provider | Board URL shape |
| --- | --- |
| `greenhouse` | `https://boards.greenhouse.io/<board_token>` |
| `lever` | `https://jobs.lever.co/<board_token>` |
| `ashby` | `https://jobs.ashbyhq.com/<board_token>` |

The provider ids are lowercase and stable. They are stored in
`DiscoverySource.provider` and in `JobCapture.source_platform`, and they
match the `source_platform` values that task 176 reports for captures made
from the same vendors' pages in the extension.

The board URL shapes above are the ones given in the task 172 spec. Other
host variants (for example a vendor's regional or newer host) are
**to be confirmed by task 173**.

## Source record: `DiscoverySource`

One row per watched company board.

| Field | Type | Rules |
| --- | --- | --- |
| `id` | string (36-char uuid) | Server-assigned. |
| `provider` | string | One of `greenhouse`, `lever`, `ashby`. |
| `board_token` | string | The vendor's identifier for the company board. Trimmed, non-empty. Unique together with `provider`. |
| `company_name` | string | Display name. Required. When a source is created from a board URL without a name, it defaults to `board_token`. |
| `enabled` | boolean | Default `true`. A disabled source is skipped by runs. |
| `last_polled_at` | datetime or null | Set on every attempt to poll the source, successful or not. |
| `last_error` | string or null | Message from the most recent failed poll; cleared when a later poll succeeds. |
| `created_at` | datetime | Server-assigned. |
| `updated_at` | datetime | Server-assigned, updated on change. |

Datetimes in this contract are ISO 8601 and timezone-aware (UTC).

### Endpoints

- `GET /discovery/sources` returns an array of `DiscoverySource`.
- `POST /discovery/sources` returns `201` with the created source. The body
  is either explicit fields or a board URL:
  - `{ "provider": "greenhouse", "board_token": "<board_token>", "company_name": "Example Corp" }`
    (`enabled` is optional)
  - `{ "board_url": "https://boards.greenhouse.io/<board_token>" }`
    (`company_name` and `enabled` are optional)

  Given a board URL, the server derives `provider` from the host and
  `board_token` from the first path segment.
- `PATCH /discovery/sources/{id}` changes `enabled` and `company_name`.
  `provider` and `board_token` do not change; delete and re-add instead.
- `DELETE /discovery/sources/{id}` returns `204`. Captures that the source
  produced and the run history are kept.

Errors:

| Case | Status |
| --- | --- |
| Same `provider` and `board_token` already exists | `409` |
| Board URL has an unsupported host or no token | `422`, with a message that names the supported providers (`greenhouse`, `lever`, `ashby`) |
| `provider` is not a supported value, or a required field is missing | `422` |
| Unknown source id | `404` |

A new source is not polled when it is created. It is polled by the next
run.

## Filter record

Stored as one JSON object in the `app_settings` table under the key
`discovery_filters`. `GET /discovery/filters` returns it, with the defaults
below on a fresh database. `PUT /discovery/filters` replaces it whole.

| Field | Type | Default | Rules |
| --- | --- | --- | --- |
| `include_keywords` | array of strings | `[]` | Entries are trimmed; blank entries are dropped. |
| `exclude_keywords` | array of strings | `[]` | Same. |
| `locations` | array of strings | `[]` | Same. |
| `remote_ok` | boolean | `true` | See location rule. |
| `max_new_per_run` | integer | `50` | At least `1`; otherwise `422`. Applies to a whole run, not to each source. |

Matching is deterministic, case-insensitive, and substring-based. It makes
no network call and no model call. Substring matching means `java` also
matches `javascript`.

A posting passes the filters when all three hold:

1. Include: `include_keywords` is empty, or at least one entry is a
   substring of the posting's `title` or `description_text`.
2. Exclude: no entry of `exclude_keywords` is a substring of the posting's
   `title` or `description_text`.
3. Location: `locations` is empty, or at least one entry is a substring of
   the posting's `location`, or `remote_ok` is `true` and the posting's
   `remote` is `true`.

A posting whose `location` is null can pass the location rule only through
`remote_ok`. With the defaults, every posting passes until the user sets
filters.

## Normalized posting

The board fetchers (task 173) turn each vendor response into this shape.
Nothing in it depends on the database.

| Field | Type | Rules |
| --- | --- | --- |
| `provider` | string | `greenhouse`, `lever` or `ashby`. |
| `external_job_id` | string | The vendor's id for the posting, as a string. See below. |
| `title` | string | Non-empty. |
| `company_name` | string or null | The company name when the vendor supplies one; otherwise null. |
| `location` | string or null | Display text. Null when the vendor gives none. |
| `remote` | boolean or null | `true` or `false` only when the vendor says so; otherwise null. |
| `url` | string | Absolute `http` or `https` URL of the posting page. |
| `canonical_url` | string | `canonicalize_job_url(url).canonical_url` from `backend/app/url_canonicalizer.py`. |
| `description_text` | string | Plain text. May be the empty string. |
| `posted_at` | datetime or null | When the vendor says the posting was published or updated; otherwise null. |

Rules for fetchers:

- `external_job_id` must identify the posting uniquely within its
  `provider`, because dedupe keys on `provider` plus this value. If a vendor
  only guarantees uniqueness within one board, the fetcher prefixes the id
  with the board token as `<board_token>:<id>`.
- `description_text` is the vendor's HTML converted to readable plain text,
  with paragraph and bullet breaks kept. It is `""` when the vendor's list
  response carries no description.
- A posting that lacks an id, a title or a usable URL cannot be filed or
  deduped. The fetcher leaves it out of `postings`. A response that is not
  the expected shape at all is `bad_payload`.
- A posting whose `url` is longer than 2048 characters, or whose
  `external_job_id` is longer than 256, is also left out of `postings`, so it
  never counts toward `fetched`.
- A fetcher makes the requests for a board and nothing else. It makes no
  per-posting request. If a vendor's list response does not carry
  descriptions, the posting is filed with `description_text = ""` and the
  user supplies one at confirm time (the confirm endpoint requires it).

### Fetch result: `BoardFetchResult`

`fetch_postings(provider, board_token, *, opener=None, timeout=20)` returns
a `BoardFetchResult` and never raises on a transport or parse failure.

| Field | Type | Rules |
| --- | --- | --- |
| `ok` | boolean | `true` when the board was read and parsed. An empty board is `ok` with no postings. |
| `postings` | array of normalized postings | Empty when `ok` is `false`. |
| `error` | string or null | Human-readable message when `ok` is `false`. |
| `error_kind` | string or null | `not_found` (HTTP 404), `rate_limited` (HTTP 429), `unavailable` (connection error or HTTP 5xx), `bad_payload` (response is not the expected shape). Null when `ok` is `true`. |

Requests are `GET` only, with a `User-Agent` of `jobapply-local/1`, no
cookies, no authorization header, and no personal details.

### Vendor endpoints

Every endpoint and response field below is **to be confirmed by task 173**,
which reads each vendor's current public job-board API documentation before
writing its fetcher. This contract does not assert any endpoint URL or field
name. The authoritative record, once confirmed, is the module docstring of
`backend/app/job_boards.py`, because task 173 cannot edit docs.

For each provider, task 173 records:

| Item | `greenhouse` | `lever` | `ashby` |
| --- | --- | --- | --- |
| List endpoint (method and URL) | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Whether one list response includes descriptions | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `external_job_id` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `title` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `company_name` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `location` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `remote` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `url` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `description_text` source | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Response field for `posted_at` | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |
| Whether ids are unique across boards | to be confirmed by task 173 | to be confirmed by task 173 | to be confirmed by task 173 |

## Mapping a posting to a `JobCapture`

For each new posting, the discovery run inserts one `JobCapture` row.
`source` is the `DiscoverySource` being polled.

| `JobCapture` column | Value |
| --- | --- |
| `source_platform` | `posting.provider` |
| `capture_method` | `ats_board_poll` |
| `source_url` | `posting.url` |
| `canonical_url` | `posting.canonical_url` |
| `external_url` | `posting.canonical_url` |
| `external_job_id` | `posting.external_job_id` |
| `company` | `posting.company_name`, or `source.company_name` when that is null |
| `title` | `posting.title` |
| `location` | `posting.location` |
| `description_text` | `posting.description_text` (may be `""`) |
| `application_method` | `external` |
| `raw_text`, `page_title`, `page_text`, `selected_text` | null |
| `diagnostics_json` | JSON object with the keys below |
| `captured_at` | The time the row was filed |
| `user_confirmed` | `false` |
| `dismissed_at` | null |

`diagnostics` carries exactly these keys. It holds no cookies, tokens or
other sensitive state, and no response body.

```json
{
  "provider": "greenhouse",
  "board_token": "example-co",
  "discovery_source_id": "00000000-0000-4000-8000-000000000000",
  "discovery_run_id": "00000000-0000-4000-8000-000000000001",
  "posted_at": "2025-01-01T00:00:00+00:00",
  "remote": true
}
```

`posted_at` and `remote` are null when the posting does not have them.

Notes:

- `source_platform` and `external_job_id` are set explicitly from the
  provider. `canonicalize_job_url` cannot supply them for these hosts: it
  infers the platform from the first host label (so `boards` or `jobs`) and
  derives no id.
- Text values are cut to the `JobCapture` column limits: `title`, `company`
  and `location` to 512 characters, `external_job_id` to 256. `source_url`,
  `canonical_url` and `external_url` hold 2048. A posting whose URL or id
  exceeds its limit never reaches filing: the fetcher leaves it out (see
  Normalized posting).
- The run row exists before captures are filed, so `discovery_run_id` is
  always a real run id.
- `JobCaptureRead` gains `dismissed_at` (task 172). Consumers tell
  discovered captures apart by `capture_method == "ats_board_poll"`.

## Dedupe key

A posting is a duplicate when any of the following matches. The checks run
in this order:

1. Its `canonical_url` equals `JobCapture.canonical_url`, `Job.canonical_url`
   or `Job.external_url` of an existing row. This mirrors `_find_job_by_url`
   in `backend/app/routers/captures.py` and extends it to captures.
2. Its `provider` and `external_job_id` equal `source_platform` and
   `external_job_id` of an existing `JobCapture` or `Job`. This step is
   skipped for rows whose `external_job_id` is null.

Further rules:

- Captures count whatever their state: unconfirmed, confirmed or dismissed.
  A dismissed posting is therefore not filed again.
- Postings are also deduped within one fetch, and across the sources of one
  run, so the same posting never creates two captures in a run.
- A duplicate creates nothing and does not modify the existing row.

The match on provider and id does not exist in the code today. Task 174 adds
it.

Coupling with task 176: the provider and id match against extension captures
works only if task 176 produces the same `external_job_id` form as the
fetchers (including any `<board_token>:<id>` prefix). Until it does, the
canonical URL is the only dedupe between discovered postings and extension
captures.

## Lifecycle of a discovered capture

1. `ats_board_poll` capture, `user_confirmed = false`, `dismissed_at = null`.
   It appears in the Captures review flow.
2. Either:
   - `POST /captures/{id}/confirm` (unchanged except for the dismissed-capture
     `409` below) creates the `Job` from the
     capture and sets `user_confirmed = true`. The user can edit fields in
     the confirm body, and `description_text` must be non-empty by then.
   - `POST /captures/{id}/dismiss` (task 172) sets `dismissed_at` to the
     current time and returns the capture. No `Job` is created. Dismissing
     an already dismissed capture returns it unchanged; dismissing a
     confirmed capture returns `409`.

`GET /captures` hides dismissed captures by default. With `dismissed=true`
it also returns them.

Confirming a dismissed capture returns `409`, because this contract has no
way to un-dismiss. Task 172 owns `routers/captures.py` and implements this.
Confirm is otherwise unchanged. It does not look for an existing `Job` with
the same canonical URL, so confirming a discovered posting that was already
captured by hand creates a second `Job`.

## Discovery run

A run polls the enabled sources once each and files new postings.

For each source, in order:

1. Fetch the board (one request).
2. Filter each posting (see Filter record).
3. Dedupe the rest (see Dedupe key).
4. File captures for what remains, until the run has filed
   `max_new_per_run` captures. Postings beyond that count as `over_limit`
   and create nothing.

Order is filter, then dedupe, then cap. A source that fails does not stop
the other sources: its error is recorded and the run moves on. Sources run
one after another, in the order of `created_at`.

### Run record: `DiscoveryRun`

| Field | Type | Rules |
| --- | --- | --- |
| `id` | string (36-char uuid) | Server-assigned. |
| `trigger` | string | `manual` or `scheduled`. |
| `status` | string | `running`, `completed` or `failed`. `completed` includes runs where some sources errored. `failed` means the run itself stopped early. |
| `started_at` | datetime | |
| `finished_at` | datetime or null | Null while `running`. |
| `source_results` | array of source result | One per source polled. |
| `totals` | object | Sums over `source_results`, plus `sources` (number polled) and `errors` (number of sources with `error_kind` set). |

Source result:

| Field | Type | Rules |
| --- | --- | --- |
| `source_id` | string | The `DiscoverySource` id. |
| `provider` | string | |
| `board_token` | string | |
| `company_name` | string | |
| `fetched` | integer | Number of normalized postings the fetch returned. |
| `filtered_out` | integer | Failed the filters. |
| `duplicate` | integer | Matched the dedupe key. |
| `created` | integer | Captures filed. |
| `over_limit` | integer | Cut off by `max_new_per_run`. |
| `error_kind` | string or null | The `BoardFetchResult` `error_kind`; null on success. |
| `error` | string or null | The `BoardFetchResult` `error`; null on success. |

Invariant: `fetched = filtered_out + duplicate + created + over_limit`. A
source that errored has every count at `0`. The same `error` is written to
the source's `last_error`.

`created` is the count of new captures. A UI may label it "new".

### Endpoints

- `POST /discovery/run` takes an optional body `{ "source_ids": [...] }` and
  runs with `trigger = "manual"`. Without `source_ids` it polls every enabled
  source. With them it polls those sources, skipping any that are disabled;
  an unknown id returns `404`. It waits for the run and returns `201` with the
  finished `DiscoveryRun`. While another run is `running` it returns `409`
  and starts nothing.
- `GET /discovery/runs` returns `DiscoveryRun` records, newest first. It takes
  an optional `limit` (default `20`).
- `GET /discovery/runs/{id}` returns one `DiscoveryRun`, or `404`.

## Schedule

Stored as one JSON object in the `app_settings` table under the key
`discovery_schedule`, and exposed through `GET /discovery/schedule` and
`PUT /discovery/schedule`.

| Field | Type | Default | Rules |
| --- | --- | --- | --- |
| `enabled` | boolean | `false` | With `false`, no run is ever started automatically. |
| `interval_minutes` | integer | `360` | At least `60`; a lower value returns `422`. |

A scheduled run has `trigger = "scheduled"`. Runs never overlap: a scheduled
tick that arrives while a run is `running` is skipped and logged, and a
manual run in that state returns `409`.

## Network and privacy rules

- Outbound traffic is the board requests above and nothing else: `GET`, no
  cookies, no authorization header, `User-Agent: jobapply-local/1`.
- One request per board per run. No follow-up request per posting.
- The backend sends no data about the user to a vendor. A board token is the
  only thing in a request that comes from the user's watchlist.
- The watchlist and the filters stay in the local database. They are not
  copied into docs, fixtures or tests; fixtures use invented companies and
  postings.
- Discovery does not read LinkedIn or Indeed, does not use a login, does
  not crawl search results or follow links, and does not collect profile or
  contact data.

## Out of scope

- Fit scoring of discovered postings (task 177).
- The Discover page and its client code (task 175).
- Form prefill or any submission assistance.
- Providers other than `greenhouse`, `lever` and `ashby`.
