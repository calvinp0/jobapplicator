# Contract: Assisted Job Discovery

This document is the contract for assisted job discovery: a watchlist of
company job boards that the backend polls for new postings, and the
unconfirmed captures it files from them. The decision and its limits are in
[ADR-012](../adr/012-assisted-job-discovery.md). This contract supplies the
exact names, shapes and side effects that the backend and frontend tasks
share, so they do not drift.

Discovery has three intake paths. A board run polls the watchlist
(ADR-012). An operator import files postings that the operator's own tools
found (ADR-014, Path B). A job-alert check reads LinkedIn job-alert emails
in the operator's own Gmail (ADR-014, Path A). All three file unconfirmed
`JobCapture` rows through the same pipeline.

It builds on the existing capture contract in
[`browser_extension_capture.md`](browser_extension_capture.md): discovery
fills the same `JobCapture` table, reuses the same URL canonicalizer, and
leaves the same `POST /captures/{id}/confirm` step in place.

Examples use neutral placeholders (`Example Corp`, `example-co`,
`<board_token>`, `example.com`).

## Rules in force

- A board run reads only public, unauthenticated job-board endpoints of
  Greenhouse, Lever, Ashby, Comeet and Workday, for boards on the user's watchlist.
- The app never reads LinkedIn: no request from the backend, the frontend
  or the extension, and no stored LinkedIn session (ADR-014). LinkedIn
  postings arrive only through a job-alert email or an operator import.
- Discovered postings are unconfirmed `JobCapture` rows. They are never
  auto-confirmed. A `Job` exists only after `POST /captures/{id}/confirm`.
- Discovery inserts its `JobCapture` rows server-side. It never calls
  `POST /captures` and never reaches that endpoint's auto-confirm branch
  (`_is_complete` in `backend/app/routers/captures.py`). That branch would
  turn nearly every ATS posting straight into a `Job`. This holds for
  `ats_board_poll`, `gmail_job_alert` and `operator_import` alike.
- Submission stays manual (ADR-003). Discovery does not prefill, attach or
  submit anything.
- The browser extension's no-polling rule in
  [`browser_extension_capture.md`](browser_extension_capture.md) still
  applies to the extension. Discovery is a separate provider on the backend:
  it follows no links and reads only the boards on the watchlist, so it is not
  "background crawling" or "autonomous browsing".

## Capture methods

| `capture_method` | Filed by | Decision |
| --- | --- | --- |
| `ats_board_poll` | A board run over the watchlist. | ADR-012 |
| `gmail_job_alert` | A job-alert check over LinkedIn alert emails in the operator's Gmail. | ADR-014 |
| `operator_import` | `POST /discovery/import`, with a list the operator's own tools produced. | ADR-014 |

Consumers tell software-filed captures from hand captures by
`capture_method`. A capture the user starts in the browser extension keeps
its own method (for example `browser_extension_current_page`).

## Providers

| Provider | Board URL shape |
| --- | --- |
| `greenhouse` | `https://boards.greenhouse.io/<board_token>` |
| `lever` | `https://jobs.lever.co/<board_token>`, or `https://jobs.eu.lever.co/<name>` for a board on Lever's European server, stored as `<name>@eu`. `https://careers.mobileye.com/` is read as `mobileye@eu`. Posting ids never carry `@eu` |
| `ashby` | `https://jobs.ashbyhq.com/<board_token>` |
| `comeet` | `https://www.comeet.com/jobs/<slug>/<company_uid>` (the company's hosted page; a position path may follow) |
| `amazon` | `https://www.amazon.jobs/en/search?country=<ISO3>`; `board_token` is one to ten three-letter country codes, `ISR` or `ISR,AUS` (see below) |
| `jsearch` | Not a board: a search. `board_token` is `<country>:<query>` (ADR-016; see below) |
| `wpjobmanager` | A WordPress job board on the backend's list, such as `https://www.nbn.org.il/jobboard/`; `board_token` is `<host>/<path>` (see below) |
| `deloitte` | Deloitte Israel's careers site, `https://careers.deloitte.co.il/`; `board_token` is `careers.deloitte.co.il` (ADR-017, see below) |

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
| `provider` | string | One of `greenhouse`, `lever`, `ashby`, `comeet`, `workday`, `eightfold`, `amazon`, `jsearch`. |
| `board_token` | string | The vendor's identifier for the company board. Trimmed, non-empty. Unique together with `provider`. For `comeet` it is the company uid, upper case, such as `E6.001`. |
| `company_name` | string | Display name. Required. When a source is created from a board URL without a name, it defaults to `board_token`. |
| `enabled` | boolean | Default `true`. A disabled source is skipped by runs. |
| `last_polled_at` | datetime or null | Set on every attempt to poll the source, successful or not. |
| `last_error` | string or null | Message from the most recent failed poll; cleared when a later poll succeeds. |
| `api_token` | string or null | Stored only. The Comeet company token, upper case hex of 16 to 64 characters. Required for `comeet` and null for every other provider. A nullable column added to existing databases at startup; existing sources read null. Never returned by the API. |
| `api_token_masked` | string or null | API only. For a source with a token, an ellipsis and the token's last four characters (`…BCDE`); null otherwise. |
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
  - `{ "provider": "comeet", "board_token": "<company_uid>", "api_token": "<token>", "company_name": "Example Corp" }`
    (`enabled` is optional). `api_token` is required for `comeet` and not
    accepted for any other provider.
  - `{ "board_url": "https://www.comeet.com/jobs/<slug>/<company_uid>" }`
    (`company_name` and `enabled` are optional), with or without a position
    path after the uid.

  Given a board URL, the server derives `provider` from the host and
  `board_token` from the first path segment. A Comeet URL is handled by the
  add-by-URL lookup described under "Comeet" below. `board_url` cannot be
  combined with `provider`, `board_token` or `api_token`.
- `PATCH /discovery/sources/{id}` changes `enabled` and `company_name`.
  `provider`, `board_token` and `api_token` do not change; delete and re-add
  instead.
- Every endpoint above returns `api_token_masked`, never `api_token`.
- `DELETE /discovery/sources/{id}` returns `204`. Captures that the source
  produced and the run history are kept.

Errors:

| Case | Status |
| --- | --- |
| Same `provider` and `board_token` already exists | `409` |
| Board URL has an unsupported host or no token | `422`, with a message that names the supported providers (`greenhouse`, `lever`, `ashby`, `comeet`, `workday`) |
| `provider` is not a supported value, or a required field is missing | `422` |
| Comeet uid is not of the form `E6.001`, or the Comeet token is missing or not 16 to 64 hex characters | `422`. The message never contains the token. |
| `api_token` is given for a provider other than `comeet` | `422` |
| Comeet URL is not `https`, is not on `www.comeet.com` or `comeet.com`, has user info or a port, or does not have the path `/jobs/<slug>/<company_uid>` | `422`, with no lookup request |
| Comeet lookup failed (HTTP error, redirect, unreadable or oversized page), the page has no token, or the page's uid differs from the URL's | `422`, with a message that says to enter the uid and token by hand. Nothing is stored. |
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
| `max_new_per_run` | integer | `1000` | At least `1`; otherwise `422`. Applies to a whole run, not to each source. |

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

Missing fields. A missing `description_text` is the empty string, so the
include and exclude rules look at the `title` alone. A missing `company`
takes no part in filtering. An imported posting and a posting from a job alert have no `remote` flag
(it is null), so `remote_ok` never lets them pass: with a non-empty
`locations`, such a posting passes only when its `location` text contains an
entry. A
location text such as `Remote` passes only if an entry matches it, and a null
`location` always fails a non-empty `locations`.

## Normalized posting

The board fetchers (task 173) turn each vendor response into this shape.
Nothing in it depends on the database.

| Field | Type | Rules |
| --- | --- | --- |
| `provider` | string | `greenhouse`, `lever`, `ashby`, `comeet` or `workday`. |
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
- Workday is the exception. An employer's Workday site can list thousands of
  postings and its list carries no descriptions, so:
  - the list is narrowed on the site: the run passes the filters' `locations`
    and `include_keywords` to the fetcher (`locations=`, `keywords=`), which
    applies the site's own location filter and makes one site search per
    keyword. Because the site searched the descriptions, the run does not
    apply `include_keywords` again to a Workday posting (it has only the
    title to go by); `exclude_keywords` and `locations` still apply.
  - `BoardFetchResult.describe` reads one posting's description. The run
    calls it only for a posting it files (new, passing the filters, within
    `max_new_per_run`), so a run costs at most that many description
    requests.
  - requests go one at a time with a pause; a `rate_limited` answer ends the
    fetch and no request follows it.
  - `board_token` is `<tenant>.<wdN>.myworkdayjobs.com/<site>` and
    `external_job_id` is the requisition id with no prefix.

### Fetch result: `BoardFetchResult`

`fetch_postings(provider, board_token, *, api_token=None, opener=None, timeout=20)`
returns a `BoardFetchResult` and never raises on a transport or parse failure.
`api_token` is the Comeet token: required for `comeet`, rejected (`ValueError`)
for every other provider. A run passes it only for a source that has one, so
the fetch function of the other providers is still called with two arguments.

| Field | Type | Rules |
| --- | --- | --- |
| `ok` | boolean | `true` when the board was read and parsed. An empty board is `ok` with no postings. |
| `postings` | array of normalized postings | Empty when `ok` is `false`. |
| `error` | string or null | Human-readable message when `ok` is `false`. |
| `error_kind` | string or null | `not_found` (HTTP 404), `rate_limited` (HTTP 429), `unavailable` (connection error or HTTP 5xx), `bad_payload` (response is not the expected shape), `invalid_source` (Comeet only: HTTP 400, a wrong uid or token). Null when `ok` is `true`. Comeet maps throttling to `unavailable`. |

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

### Comeet

Comeet publishes a Careers API that lists a company's published positions.

| Item | Value |
| --- | --- |
| List endpoint | `GET https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions?token={token}&details=true`. No login, cookie or header is needed. |
| Descriptions in the list response | Yes, with `details=true`. |
| `external_job_id` | `<company_uid>:<position uid>`, for example `E6.001:CC.372`. |
| `title` | `name` |
| `company_name` | `company_name` |
| `location` | `location.name` |
| `remote` | `true` when `location.is_remote` is true or `workplace_type` is `Remote` (any case). `false` when `location.is_remote` is false or `workplace_type` is `Hybrid` or `On-site`. Null when neither says. `Hybrid` is never `true`. |
| `url` | `url_active_page`, else `url_comeet_hosted_page` (http or https only) |
| `description_text` | The `details` sections that are objects with a non-empty HTML `value`, each as its `name` followed by the value converted to text. Other entries are skipped. |
| `posted_at` | `time_updated` |
| Ids unique across boards | Not stated, so the `<company_uid>:` prefix is applied. |

The position's e-mail alias, street address fields, arrival instructions and
referral reward fields are never read, stored or shown.

Errors: HTTP 400 (a wrong uid or token) is `invalid_source`; 404 and 410 are
`not_found`; any other status, throttling and 5xx included, and any
connection error is `unavailable`; a response that is not a JSON list is
`bad_payload`. Comeet throttles by IP when requests arrive quickly, which is
one reason a run makes one request per company.

Token handling. The company uid and the token are public: Comeet's script
embeds both in the company's careers page. The token is still treated with
care. It is in the query string of the request, so no error text, `last_error`,
run record, capture diagnostic or log line contains the request URL, a
`token=` query or the token, and a Comeet failure is logged without a
traceback. The API returns only `api_token_masked`.

Add by URL. For a `board_url` on `www.comeet.com` (or `comeet.com`, read as
`www.comeet.com`) of the form `/jobs/<slug>/<company_uid>`, optionally followed
by a position path, the server makes one request: `GET
https://www.comeet.com/jobs/<slug>/<company_uid>`, rebuilt from the parsed
slug and uid and never the pasted string. It uses the same `User-Agent`,
timeout and size cap as a board request, follows no redirect, and talks only to
`www.comeet.com` over https. The request is made only when the user adds the
source, after the URL and the duplicate check have passed. The page is treated
as untrusted text and is neither stored nor shown: the server reads the
`company_uid`, `token` and company name from it, the page's uid must equal the
uid in the URL, and the token must be the one next to it. A page without a
token, or any lookup failure, returns `422` with a message that says to enter
the uid and token by hand. The company name is the one in the request, else the
one on the page, else the slug.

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
  discovered captures apart by `capture_method`: `ats_board_poll`,
  `gmail_job_alert` or `operator_import`.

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
- An import is deduped the same way, with the item's `source_platform` as the
  provider and its canonical URL. Items repeated within one request file once.

A discovery run never modifies an existing row. `POST /captures` may later
fill in a software-filed row (see Fill-in rule).

For LinkedIn postings, the key and the canonical URL form are in "LinkedIn
dedupe key" under "LinkedIn intake (ADR-014)" below.

The provider and id match against extension captures relies on the extension
sending the same `external_job_id` form as the fetchers, including the
`<board_token>:<id>` prefix for Greenhouse, Lever and Ashby, and the
`<company_uid>:<position uid>` form for Comeet (see
`docs/contracts/browser_extension_capture.md`).

## Lifecycle of a discovered capture

1. `ats_board_poll` capture, `user_confirmed = false`, `dismissed_at = null`.
   It appears in the Captures review flow.
2. Either:
   - `POST /captures/{id}/confirm` creates the `Job` from the capture and
     sets `user_confirmed = true`. The user can edit fields in the confirm
     body, and `description_text` must be non-empty by then. If a `Job` for
     the posting already exists (same `source_platform` and
     `external_job_id`, or the same canonical URL), confirm links the capture
     to it instead: it sets `user_confirmed = true`, returns that `Job` and
     creates no second one. See Fill-in rule.
   - `POST /captures/{id}/dismiss` (task 172) sets `dismissed_at` to the
     current time and returns the capture. No `Job` is created. Dismissing
     an already dismissed capture returns it unchanged; dismissing a
     confirmed capture returns `409`.

`GET /captures` hides dismissed captures by default. With `dismissed=true`
it also returns them.

Confirming a dismissed capture returns `409`, because this contract has no
way to un-dismiss.

## Discovery run

A run polls the enabled sources once each and files new postings. This is
the board run. An import and an alert check are also recorded as a
`DiscoveryRun` and follow the same order of filter, dedupe and cap (see
LinkedIn intake).

For each source, in order:

1. Fetch the board (one request).
2. Filter each posting (see Filter record).
3. Dedupe the rest (see Dedupe key).

Then the run files captures for what remains, in turns: one new posting from
each source per turn, in source order, until the run has filed
`max_new_per_run` captures. Postings left after that count as `over_limit` on
their own source and create nothing; a later run offers them again. Taking
turns keeps the sources added first from taking the whole cap.
JSearch results are the exception: a search asks only for recent postings, so
one left behind may not be offered again. They are all filed, on top of the
cap (at most one page per search).

A site whose descriptions are read one at a time (`BoardFetchResult.describe`)
gives at most 40 postings per run, and a posting whose description it refuses
is not filed. Both count as `over_limit` and are offered again.

A JSearch search rests for 60 hours after it was read (`resting` on the
source), so a daily run sends each about every third day. Runs pass over a
resting search and record nothing for it. One that failed last time, or that
is named in `source_ids`, is sent.

A board rests for 20 hours after it was read in full: no error, and nothing
left `over_limit`. `POST /discovery/run {"again": true}` reads resting boards
too, but not resting searches. The extension's plan leaves resting boards out.
Changing the filters ends every board's rest.

### Companies with no board (added 2026-12-24)

- `GET /discovery/unwatched-companies`: `[{company, jobs, example}]`, at most
  30, for companies whose postings came from alert emails, searches or saved
  pages and match no source by name.
- `POST /discovery/find-board {company}`: tries the company's name as a board
  address on Greenhouse, Lever and Ashby (at most six requests) and answers
  `[{provider, board_token, jobs, in_your_places, examples}]`. It adds
  nothing: another company may use the name, so the user confirms.
Filing is one step at the end of the run: if the run stops while filing, it
files nothing, and the next run offers the same postings again.

Order is filter, then dedupe, then cap. A source that fails does not stop
the other sources: its error is recorded and the run moves on. Sources are
read one after another, in the order of `created_at`.

### Run record: `DiscoveryRun`

| Field | Type | Rules |
| --- | --- | --- |
| `id` | string (36-char uuid) | Server-assigned. |
| `trigger` | string | `manual` or `scheduled` for a board run. `import` for `POST /discovery/import`. `alert_check` for `POST /discovery/alerts/check`. |
| `status` | string | `running`, `completed` or `failed`. `completed` includes runs where some sources errored. `failed` means the run itself stopped early. |
| `started_at` | datetime | |
| `finished_at` | datetime or null | Null while `running`. |
| `source_results` | array of source result | One per source polled. |
| `totals` | object | Sums over `source_results`, plus `sources` (number polled) and `errors` (number of sources with `error_kind` set). |

Source result:

| Field | Type | Rules |
| --- | --- | --- |
| `source_id` | string or null | The `DiscoverySource` id. Null for an import and an alert check. |
| `provider` | string | The board provider. For an import or an alert check, the capture method (`operator_import`, `gmail_job_alert`). |
| `board_token` | string or null | Null for an import and an alert check. |
| `company_name` | string | The source's company name. For an import, the `source_label`; for an alert check, `LinkedIn job alerts`. |
| `fetched` | integer | Number of normalized postings the fetch returned. |
| `filtered_out` | integer | Failed the filters. |
| `duplicate` | integer | Matched the dedupe key. |
| `created` | integer | Captures filed. |
| `over_limit` | integer | Cut off by `max_new_per_run`. |
| `error_kind` | string or null | The `BoardFetchResult` `error_kind`; null on success. |
| `error` | string or null | The `BoardFetchResult` `error`; null on success. |
| `skipped` | integer | Alert check only; absent from every other result. Job links with no recoverable title. |

Invariant: `fetched = filtered_out + duplicate + created + over_limit`. A
source that errored has every count at `0`. The same `error` is written to
the source's `last_error`.

`created` is the count of new captures. A UI may label it "new".

### Endpoints

- `POST /discovery/run {"alerts": true}` (what **Find new jobs** sends) reads the
  job-alert emails after a completed run, in the same request, so closing the
  page does not lose them. The answer then has `alerts`: `run`, the check's own
  run, or `error`, the `status` and `detail` that `POST /discovery/alerts/check`
  would have given. A failed check never changes the run's own result.
- `POST /discovery/run` takes an optional body `{ "source_ids": [...] }` and
  runs with `trigger = "manual"`. Without `source_ids` it polls every enabled
  source. With them it polls those sources, skipping any that are disabled;
  an unknown id returns `404`. It waits for the run and returns `201` with the
  finished `DiscoveryRun`. While another run is `running` it returns `409`
  and starts nothing.
- All three kinds of run share one lock. While a run is `running`,
  `POST /discovery/run`, `POST /discovery/import` and
  `POST /discovery/alerts/check` each return `409` and start nothing.
- `GET /discovery/runs` returns `DiscoveryRun` records, newest first. It takes
  an optional `limit` (default `20`).
- `GET /discovery/runs/{id}` returns one `DiscoveryRun`, or `404`.

## LinkedIn intake (ADR-014)

Two intake paths put LinkedIn postings into the Discover inbox. Neither
sends a request to LinkedIn. Both file unconfirmed `JobCapture` rows through
the same pipeline as a board run: filters, dedupe, `max_new_per_run` cap and
the run lock all apply.

The import, the alert check and the fill-in rule are built.

### Operator import: `POST /discovery/import`

Request body:

| Field | Type | Rules |
| --- | --- | --- |
| `source_label` | string | Short free text for the run record. Trimmed, 1 to 120 characters. Blank or longer returns `422`. |
| `postings` | array of import items | 1 to 200 items. More than 200 returns `422`. |

Import item:

| Field | Type | Rules |
| --- | --- | --- |
| `source_platform` | string | Required. One of `linkedin`, `greenhouse`, `lever`, `ashby`; any other value returns `422`. |
| `external_job_id` | string | Required, trimmed, 1 to 256 characters. For `linkedin` it must match `^\d+$`, the numeric job id. For an ATS platform, send the id in the form the board fetcher stores, `<board_token>:<id>`; without that prefix the posting dedupes against board-run captures by canonical URL only. A number instead of a string returns `422`. |
| `title` | string | Required, trimmed, 1 to 512 characters. |
| `external_url` | string | Required, trimmed. `http` or `https` with a host, at most 2048 characters, and at most 2048 characters after canonicalizing. |
| `company` | string or null | Optional, trimmed, at most 512 characters. Blank is stored as null. |
| `location` | string or null | Optional, trimmed, at most 512 characters. Blank is stored as null. |
| `description_text` | string or null | Optional, at most 100,000 characters. A longer value returns `422`; it is not cut. |
| `posted_at` | datetime or null | Optional. A value without a time zone is taken as UTC. |

Rules:

- Unknown fields, in the body or in an item, are rejected. One invalid item
  rejects the whole request with `422`, and nothing is filed and no run is
  recorded.
- The URL is canonicalized with `canonicalize_job_url`, so tracking
  parameters are dropped. For `linkedin`, `external_url` must canonicalize to
  a LinkedIn posting with the same id as `external_job_id`. A URL that
  carries a different id, no id, or a non-LinkedIn host makes the item
  invalid (`422`). The URL is never built from the id.
- The endpoint waits for the import and returns `201` with the finished
  `DiscoveryRun`, trigger `import`. While another run is `running` it
  returns `409` with the same body as `POST /discovery/run` and files nothing.
- The import is one transaction. If filing fails part-way, every capture of
  that import is rolled back and the run is recorded as `failed` with no
  source result.
- The endpoint makes no outbound request of any kind.

### Job-alert check: `POST /discovery/alerts/check`

No request body. It waits for the check and returns `201` with the finished
`DiscoveryRun`, trigger `alert_check`.

| Case | Result |
| --- | --- |
| Gmail is not configured | `409` with `detail` `{"message": "Gmail is not configured. Set up Gmail in Settings before checking job alerts.", "missing": [<env var names>]}`. No run is recorded. |
| Gmail is not connected (no token, or a token with a write scope) | `409` with `detail` `{"message": "Gmail is not connected. Connect Gmail in Settings before checking job alerts."}`. No run is recorded. |
| Another run is `running` | `409`, same body as `POST /discovery/run`. Nothing is read from Gmail. |
| A Gmail API call fails | `201` with a `failed` run, no source result, no captures and no processed message ids. |

The configured and connected checks happen before the run is recorded and
before any Gmail call. The failed run is the same one an import records when
filing fails: the whole check is one transaction.

Limits and rules:

- Look-back window: 14 days (`gmail_job_alerts.LOOKBACK_DAYS`). At most 50
  messages are fetched per check (`MAX_MESSAGES_PER_CHECK`). The check lists
  up to 200 message ids and fetches the first 50 that are not processed, so
  processed messages do not push older unprocessed ones out of the window.
- The Gmail query is `from:(<allowlisted senders joined by OR>) newer_than:14d`,
  so Gmail returns only allowlisted senders. The `From` header of each fetched
  message is parsed (`email.utils.parseaddr`), lower-cased and compared by
  exact match against the same allowlist, and a message that fails is skipped
  without being parsed. A display name that contains an allowlisted address
  does not pass.
- The allowlist is the constant `gmail_job_alerts.ALERT_SENDERS`, the one
  place to change it. The addresses are the ones commonly documented for
  LinkedIn job alerts and are **not verified against a live alert**; the list
  is in [`gmail_integration.md`](gmail_integration.md). If the check files
  nothing although alerts are arriving, compare the list with the `From`
  address of a real alert.
- A message that was already processed is not fetched again. Processed
  message ids are rows of the table `gmail_alert_messages`, which holds the
  Gmail message id and the time it was processed and nothing else. The rows
  are written in the same transaction as the captures.
- A message is marked processed unless one of its postings came back
  `over_limit`. A message cut by `max_new_per_run` is therefore fetched again
  by the next check, whose dedupe counts its already filed postings as
  `duplicate` and files the rest. A message from a sender outside the
  allowlist, and a message with no job link, is marked processed so it is not
  fetched again. A message the parser raised on is not marked processed.
- The same job id in several links of one message is one posting. The same
  job id in several messages of one check is filed once, by the first message
  that carries it, and each repeat in a later message counts as `duplicate`
  (the run's own dedupe). A message whose postings are all repeats is still
  marked processed.
- A link counts only when its scheme is `http` or `https`, its host is
  `linkedin.com` or a subdomain of it (an exact suffix match on the parsed
  host, so `linkedin.com.example.com` and `evil-linkedin.com` do not count),
  it has no userinfo (`@` in the authority) and no backslash, and its path contains `jobs/view/<1 to 19 digits>` followed by `/` or the end
  of the path, which includes the `/comm/jobs/view/<digits>` form. The digits
  are the `external_job_id`. Every other link is ignored, including slug-form
  URLs (`/jobs/view/<title>-<digits>`) and redirect wrappers on other hosts
  that carry a LinkedIn URL in their query. `canonicalize_job_url` matches
  only paths that start with `/jobs/view/`, so the check extracts the id
  itself and canonicalizes `https://www.linkedin.com/jobs/view/<id>`. Query
  parameters are dropped.
- Title, company and location come from the text around the link. The title
  is the text of the first link to that id that has text other than a label
  such as "View job". The company and the location are the next two lines of
  text after it and before the next job link, skipping such labels; a line
  `Company · Location` is split at the `·`. For a text-only message the lines
  of the paragraph before the URL give the title, company and location in
  that order. This is best effort, written against invented alerts and
  **unverified against a live alert**: a real alert may lay the text out
  differently, and a posting with no recoverable title is then skipped. Each
  value is cut to 512 characters. A line that contains an e-mail address, or
  that starts a footer (such as "This email was intended for" or "You are
  receiving"), is never used as a title, company or location. The lines after
  such a footer line belong to no posting: in HTML they are not attached to the
  last posting, and in text the rest of that paragraph, links included, is
  dropped and the paragraph is never the title of a following link. A
  text paragraph that opens with a greeting ("Hi", "Hello", "Dear") supplies
  no title, company or location, even when it holds the job link.
- A posting with no recoverable title is skipped and counted. The count is the
  `skipped` key of the alert check's source result (below), and only that
  result has it. It is not part of `fetched`.
- A message is read as HTML, or as text when the HTML part has no job link
  with a title. At most 100 postings are taken from one message.
- No link in an email is fetched or followed.
- The check runs only on a user action. Scheduling it is task 189.

Source result of an alert check: `source_id` and `board_token` are null,
`provider` is `gmail_job_alert`, `company_name` is `LinkedIn job alerts`,
`error_kind` and `error` are null, the counts are the usual five, and
`skipped` is the number of job links with no recoverable title. Board and
import source results have no `skipped` key.

Filters. A posting from an alert has no description and no `remote` flag, so
the include and exclude keywords match its title alone, `remote_ok` never
admits it, and a non-empty `locations` passes it only when its location text
contains an entry (text such as `Remote` matches an entry `remote`). A null
location fails a non-empty `locations`. This is the rule for an import too
(see Filter record).

### Mapping to a `JobCapture`

For both methods the row is filed by the run, not by `POST /captures`.

| `JobCapture` column | `operator_import` | `gmail_job_alert` |
| --- | --- | --- |
| `source_platform` | The item's `source_platform`. | `linkedin` |
| `capture_method` | `operator_import` | `gmail_job_alert` |
| `external_job_id` | The item's `external_job_id`. | The numeric id from the link. |
| `canonical_url` | `canonicalize_job_url(external_url).canonical_url`, for every item. | `https://www.linkedin.com/jobs/view/<id>` |
| `external_url` | Same as `canonical_url`. | Same as `canonical_url`. |
| `source_url` | The canonical URL. | Same as `canonical_url`. |
| `company` | The item's `company`, or null when absent. | From the email text, or null. |
| `title` | The item's `title`. | From the email text. |
| `location` | The item's `location`. | From the email text, or null. |
| `description_text` | The item's value, or `""`. | `""` |
| `application_method` | null | null. A LinkedIn posting may be an Easy Apply one, so no method is claimed. |
| `raw_text`, `page_title`, `page_text`, `selected_text` | null | null |
| `captured_at` | The time the row was filed. | The time the row was filed. |
| `user_confirmed` | `false` | `false` |
| `dismissed_at` | null | null |

`canonical_url` and `external_url` hold the canonical URL for every platform,
as board runs and `POST /captures` do, so no tracking parameter is kept and
the URL check matches an extension capture of the same posting. An imported
item does not keep the URL as received: all three URL columns hold the
canonical URL, as an alert row does. `application_method` is null for an
import because a LinkedIn posting may be an Easy Apply one.

`diagnostics_json` holds a small JSON object. It never holds an email body,
subject or sender, cookies, tokens or a response body.

| Method | Keys |
| --- | --- |
| `operator_import` | `discovery_run_id`, `source_label`, `posted_at` |
| `gmail_job_alert` | `discovery_run_id`, `gmail_message_id` |

For an import, `diagnostics_json` holds exactly the three keys above.
`posted_at` is an ISO 8601 UTC string, or null when the item has none. For an
alert posting it holds exactly the two keys of its row, `gmail_message_id`
being the Gmail id of the message that carried the posting.

### LinkedIn dedupe key

The key is `('linkedin', '<digits>')`: `source_platform` `linkedin` and the
numeric job id as `external_job_id`. These are the values the extension
sends for a LinkedIn capture. `extension/src/parser.js` takes the id from
`/jobs/view/<id>` or from `?currentJobId=<id>`, and sends null when the URL
has neither.

The second key is the canonical URL `https://www.linkedin.com/jobs/view/<id>`,
with no trailing slash. That is what `canonicalize_job_url` produces, and
what the extension's captures store. The existing dedupe order applies (see
Dedupe key). Either match makes a duplicate, so the order does not change
the result.

A LinkedIn capture from the extension whose URL has no job id has a null
`external_job_id`. It dedupes by canonical URL only.

### Fill-in rule

An alert or imported posting has no description. When the operator captures
the same posting with the extension, `POST /captures` updates the existing
row instead of adding one. `POST /captures/{id}/confirm` links to an existing
`Job` instead of creating a second one.

**Matching.** `POST /captures` resolves `source_platform` and
`external_job_id` as it always has (the payload value, else the
canonicalizer's). When the id is not blank, the candidates are the captures
with that `(source_platform, external_job_id)`. If there are none, or the id
is blank, the candidates are the captures whose `canonical_url` equals the
canonical URL of the payload. Dismissed and confirmed captures are candidates
too.

**Routing**, in this order:

1. A `Job` already exists for the posting (same key, or the canonical URL as
   `Job.canonical_url` or `Job.external_url`), or any candidate is confirmed:
   today's behaviour. A new capture row is inserted. A complete payload
   reuses the `Job` that matches by URL (`job_reused`). No existing row is
   touched.
2. A candidate is unconfirmed, not dismissed and has `capture_method`
   `ats_board_poll`, `operator_import` or `gmail_job_alert`: that row is
   filled in. If several qualify, the oldest by `created_at` is used, then
   the smallest `id`. The other rows are never merged, changed or deleted.
3. Otherwise a candidate with one of those methods is dismissed: nothing is
   written, nothing is un-dismissed, and the request returns `409` (see
   `docs/contracts/browser_extension_capture.md`, "Backend response").
4. Otherwise (no candidates, or only unconfirmed or dismissed hand
   captures): today's behaviour. A new row is inserted.

A live software-filed row therefore wins over a dismissed one. Hand captures
(`browser_extension_*`) are never filled in and never block a new capture.

**Fill-in.** The row keeps its `id`, `created_at` and `dismissed_at` (null),
so links to it from the Discover inbox stay valid. The other fields change as
follows:

| Field | Result |
| --- | --- |
| `company`, `title`, `location`, `description_text`, `application_method`, `raw_text`, `page_title`, `page_text`, `selected_text` | The incoming value when it is not null and not blank after trimming; otherwise the stored value. A blank incoming value never clears a stored one. |
| `external_url`, `canonical_url`, `source_url` | The incoming values. |
| `source_platform`, `external_job_id` | Kept when the stored `external_job_id` is not blank, because the pair is the discovery dedupe key. Otherwise the incoming pair. |
| `capture_method` | The incoming method, so a consumer sees a hand capture. |
| `captured_at` | The incoming `captured_at`, or now. |
| `diagnostics_json` | The incoming `diagnostics` object plus a `discovery` key. |

The `discovery` key is an object holding the row's previous diagnostics (for
example `discovery_run_id`, `gmail_message_id`, `source_label`,
`board_token`) plus `capture_method` and `captured_at`, the values the row
had before the fill-in (`captured_at` as an ISO 8601 UTC string). It is
always set by the server and replaces any incoming key of that name. Because
`capture_method` changes, a consumer that needs to know a capture was
discovered reads `diagnostics.discovery`. A filled-in row no longer has
`capture_method` `ats_board_poll`, so it leaves the Discover inbox and shows
in Captures.

Then the auto-confirm rule of `POST /captures` applies to the filled-in row:
when `title`, `company`, `external_url` and `description_text` are all
non-empty, a `Job` is created with `created_from_capture_id` set to this
row's id and the row is confirmed. Otherwise the row stays unconfirmed. The
response is `201` with the capture and `filled_in: true` (see
`docs/contracts/browser_extension_capture.md`).

**Confirm.** `POST /captures/{id}/confirm` first returns `409` for a
dismissed capture. For an unconfirmed capture it applies the confirm body's
edits, then looks for an existing `Job` by `(source_platform,
external_job_id)` when the id is not blank, and by canonical URL otherwise
or when the key finds nothing. When several match by key, the oldest by
`created_at` (then `id`) is used; by URL, the first match of the lookup that
`POST /captures` also uses, with no defined order among duplicates. If one exists, the capture is set to
`user_confirmed = true` and that `Job` is returned with `201`. The `Job` is
not modified and keeps its `created_from_capture_id`. This happens before the
required-field check, so a capture without a description can be linked. If
no `Job` exists, confirm validates the required fields and creates one as
before. Confirming an already confirmed capture returns its `Job`, found by
`created_from_capture_id`, then by URL, then by key. There is no column that
links a capture to a `Job` other than `Job.created_from_capture_id`, so
`GET /captures/{id}` shows `job_id` null for a capture linked to an existing
`Job`.

**Concurrency.** The lookup and the write run in one request and one
transaction. A discovery run loads its dedupe keys when it starts, so a
posting captured by hand during a run can still be filed by that run as a
second row. The result is two capture rows for the posting, as before the
fill-in rule. Confirming either row then links to the same `Job`, so it never
yields two `Job`s. A dismiss that races a fill-in can leave a row that is
both dismissed and confirmed. This is accepted: the app is a local,
single-operator one and SQLite serialises the writes.

### Run record for these paths

`DiscoveryRun.trigger` takes `import` or `alert_check` for these paths (see
Discovery run). The counts reuse the existing keys, with the same invariant:

| Key | Meaning here |
| --- | --- |
| `fetched` | Postings received (import) or parsed from the messages (alert check). |
| `filtered_out` | Failed the saved filters. |
| `duplicate` | Matched the dedupe key. |
| `created` | Captures filed. The UI may label it "new". |
| `over_limit` | Cut off by `max_new_per_run`. |

These runs have no watchlist source, so the run has one source-result entry
with the same keys as a board run's (an alert check's also has `skipped`).
`source_id` and `board_token` are null,
`provider` is the capture method, and `company_name` holds the label. For an
import that is `provider` `operator_import` and `company_name` the trimmed
`source_label`; for an alert check, `provider` `gmail_job_alert` and
`company_name` `LinkedIn job alerts`. `totals.sources` is `1` and `totals.errors` is `0`. A board
run's entries keep string `source_id` and `board_token`.

`run_discovery` accepts only the board triggers `manual` and `scheduled`.
Other triggers are recorded by the shared intake pipeline, which an import
and an alert check both call with their own capture method and trigger.

`max_new_per_run` applies, so an import of 200 new postings files at most
`max_new_per_run` of them. An alert check files at most that many too; the
messages it marks as processed when some postings were `over_limit` are in
the rules of the job-alert check above.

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

- Outbound traffic of a board run is the board requests above and nothing
  else: `GET`, no cookies, no authorization header,
  `User-Agent: jobapply-local/1`. A Comeet request carries the company's
  public token in its query string; the token is never logged, put in a run
  record or error text, or returned unmasked.
- Adding a Comeet source by URL makes one extra `GET` to the company's hosted
  page on `www.comeet.com`, at add time only. No other host is contacted.
- One request per board per run. No follow-up request per posting. The
  exceptions are the careers sites, Amazon and WP Job Manager boards, which
  page through their list one request a second under a fixed cap (see their
  sections).
- An alert check makes Gmail API calls under the existing `gmail.readonly`
  scope and nothing else. An import makes no outbound request.
- The backend sends no data about the user to a vendor. A board token is the
  only thing in a request that comes from the user's watchlist.
- The watchlist and the filters stay in the local database. They are not
  copied into docs, fixtures or tests; fixtures use invented companies and
  postings.
- Discovery does not read LinkedIn or Indeed, does not log in to a job
  site, does not crawl search results or follow links, and does not collect
  profile or contact data. The only authenticated source is the operator's
  own mailbox, read through the existing read-only Gmail connection.
  LinkedIn postings reach the app only through an alert email
  in the operator's own mailbox or through an import list.

## Out of scope

- Fit scoring of discovered postings (task 177).
- The Discover page and its client code (task 175).
- Form prefill or any submission assistance.
- Board polling for providers other than `greenhouse`, `lever`, `ashby`, `comeet` and `workday`.
- Indeed, and alert emails from senders other than LinkedIn.
- Scheduling of alert checks (task 189).
- Fetching a LinkedIn page to fill in a description. The extension capture
  does that.

## Workday and careers-site sources (added 2026-12-16)

- **Workday (`workday`)** is never read by the backend: Workday answers a
  program with a security check (HTTP 429). A backend scan records
  `error_kind = "needs_browser"` for such a source. The browser extension
  reads them instead: `GET /discovery/browser-scan/plan` gives it the enabled
  Workday sources, the filter and the posting ids already held;
  `POST /discovery/browser-scan/results` takes one source's postings
  (`{source_id, jobs, labels, stopped}`) and files them through the same
  filter, duplicate check and per-run limit as any scan. `stopped` is the HTTP
  status that turned the browser away, recorded as `rate_limited`.
- **Careers sites (`eightfold`)**: `board_token` is `<host>/<domain>`
  (`jobs.nvidia.com/nvidia.com`). The backend reads the site's search feed,
  one request a second, searching each filter keyword in the wanted place the
  site lists most jobs under; a place the site does not recognise is skipped.
  Descriptions are read only for postings that are filed. A posting whose id
  is already held from Workday is a duplicate. These sites also limit request
  volume: a second scan soon after the first is refused.
- **Microsoft** (`apply.careers.microsoft.com/microsoft.com`) refuses the
  backend outright, so the extension reads it with the Workday sources. Each
  source in the plan has a `kind`, `workday` or `eightfold`; `browser` on a
  source says whether it is read this way.

## Amazon (added 2026-12-20)

Amazon hires through its own careers site, amazon.jobs, not an applicant
tracking system the other providers cover. Like the Eightfold careers sites it
is the employer's own public site, read the way its search page reads it:

- `GET https://www.amazon.jobs/en/search.json?normalized_country_code[]=<ISO3>&result_limit=100&offset=<n>&sort=recent`,
  one country parameter per code in `board_token`. Amazon lists tens of
  thousands of jobs, so a board is the countries you want; the filter's places
  and keywords then narrow them as for any board.
- At most 10 requests of 100 postings a run, one second apart. A refusal after
  the first page keeps what was read.
- Each posting carries its description and its basic and preferred
  qualifications, so no request is made per posting. They are joined into
  `description_text` under the headings "Basic qualifications" and
  "Preferred qualifications". `external_job_id` is `id_icims`; the URL is
  `https://www.amazon.jobs` plus the posting's own `/en/jobs/<id>/...` path,
  and anything else is dropped. Amazon writes a place as "Haifa, Haifa, ISR";
  for common countries the name is added ("..., ISR (Israel)") so a filter
  place such as `israel` still matches.
- Adding by URL takes the country from the address's `country` or
  `normalized_country_code[]` parameter; an address with neither is refused.

## WP Job Manager boards (added 2026-12-21)

Some job boards are WordPress sites running the WP Job Manager plugin, which
publishes listings through the WordPress REST API. The first is Nefesh
B'Nefesh's board for immigrants to Israel (`www.nbn.org.il/jobboard`). Its
`robots.txt` does not disallow the board or the API.

- **Only listed sites.** A WordPress site can be any host, so the backend
  reads only sites on `job_boards.WPJM_SITES` (host, install path, and the
  country every job is in). Adding a board by URL or by hand refuses any
  other host. To read another WP Job Manager board, add it there.
- **Requests.** One `GET .../wp-json/wp/v2/job_listing_region?per_page=100`
  for the region names, then
  `GET .../wp-json/wp/v2/job-listings?per_page=100&page=<n>&_fields=id,date_gmt,link,title,content,meta,job_listing_region`
  one second apart, at most 10 pages. Paging stops at an empty page or the
  `400` WordPress returns past the last page. A failure after the first page
  keeps what was read; a failed region request leaves locations empty.
- **Mapping.** `external_job_id` is `<host>/<path>:<post id>`; `title` is the
  unescaped `title.rendered`; `company_name` is the listing's
  `_company_name`, since a board lists many employers (the watchlist name,
  "Nefesh B'Nefesh (job board)", is only the fallback); `location` is
  `_job_location`, else the listing's region names, places before the
  regions they sit in ("Tel Aviv, Central Region, Israel"), with the site's
  country added when the text does not name it, so a filter place such as
  `israel` matches "Jerusalem, Jerusalem Area, Israel"; `remote` is true when
  `_remote_position` is set; `description_text` is `content.rendered` as
  text; `posted_at` is `date_gmt`; the URL is `link`, and a listing whose
  link points at another host is dropped. A listing marked `_filled` is
  dropped.
- **Not kept.** `_application`, the apply contact, is often a person's own
  email address. It is never stored; the posting page shows how to apply.
- A WP Job Manager board is not a company, so it has no referral shortlist.

## Deloitte Israel's careers site (ADR-017, added 2026-12-21)

Deloitte Israel lists its jobs on its own WordPress site, whose plugin has no
job list as data. The backend reads the site's sitemap and then each English
job page. This is the one exception to "discovery does not follow links".

- **Only this site.** The provider is `deloitte`, and `board_token` must be
  `careers.deloitte.co.il`. Any address on that host adds it, named
  "Deloitte Israel".
- **Requests.** One `GET https://careers.deloitte.co.il/wp-sitemap-posts-deloitte_careers-1.xml`,
  then one `GET` per listed page matching
  `https://careers.deloitte.co.il/position/<id>-en/`, one second apart, at
  most 120. A page read in the last 24 hours is taken from the backend
  process's memory instead; a restart clears it. A `404` page is passed
  over. Another failure keeps the pages already read, or fails the source
  when none were.
- **Mapping.** `title` is the page's `<h1>`; `location` is the text after it
  that names Israel (else the first, with ", Israel" added); the
  description is the page text from the "Description" heading to "Share this
  job"; `external_job_id` is `<id>`; `company_name` is "Deloitte Israel";
  `posted_at` is empty, since the page shows no date. A page without these
  parts is skipped and logged; when no page parses, the source fails with
  "the page layout may have changed".
- Deloitte Israel is a company, so it has a referral shortlist.

## JSearch searches (ADR-016, added 2026-12-20)

A JSearch search is a `DiscoverySource` with `provider: "jsearch"`. It
reaches job sites the app must not read itself, LinkedIn among them, through
OpenWeb Ninja's JSearch API, which does the collecting.

- **Adding one:** `POST /discovery/sources` with `{"provider": "jsearch",
  "board_token": "<country>:<query>", "company_name"?}`. The country is two
  letters and is lower-cased; the query is 2 to 200 characters, with runs of
  spaces made single. `company_name` defaults to the query. `api_token` is
  refused. The Boards tab has an "Add a JSearch search" form for this.
- **The key:** the operator's own, from `PUT /settings/jsearch` (`{"api_key":
  "..."}`, 8 to 200 printable characters, never returned: `GET` answers
  `{configured, source: "settings" | "environment" | "none", key_last4}`;
  `DELETE` removes the saved key) or the `JSEARCH_API_KEY` environment
  variable. The saved key wins. With no key a run skips the search with
  `error_kind: "needs_key"` and sends nothing.
- **The request:** one `GET https://api.openwebninja.com/jsearch/search-v2`
  per search per run, with the key in `x-api-key` and `query`, `country`,
  `num_pages=1` and `date_posted`. `date_posted` covers the time since the
  search was last checked: `today` (up to a day), `3days`, `week`, else
  `month`, which is also used for a search never checked and for every company
  search. A 401 or 403 is `error_kind: "key_rejected"`; a 429
  is a rate limit.
- **Company searches:** a query that starts with `@`, such as `il:@Google`,
  asks for "jobs at Google" and keeps only postings whose employer name holds
  the company's. Adding a Google careers address makes this search: Google
  has no job feed.
- **Filing:** results go through the same filters, duplicate check and run
  cap as a board, and are filed as pending captures with `capture_method:
  "aggregator_search"` and `source_platform: "jsearch"`. A posting's link is
  its direct apply link when JSearch marks one, else its apply link, else
  its Google link. `external_job_id` is JSearch's `job_id`.

## Referral shortlist (added 2026-12-20)

A company scan lists every open role a watched company has in your places, so
you can pick one a colleague there can refer you to. It is separate from
discovery: a role is a `CompanyRole`, never a capture or a job, and nothing
enters To review or Jobs.

- **Grouping.** A company is the `company_name` of its enabled sources,
  compared in lower case with a bracketed note at the end dropped
  (`company_key`: "NVIDIA (careers site)" and "Nvidia" are one company). One role is one row per company and
  `external_job_id`, however many boards list it: NVIDIA's Workday site and
  `jobs.nvidia.com` give the same JR ids.
- **Which roles.** The filter's places apply; its keywords and excluded words
  do not. A title screen (`app.company_roles.TITLE_SCREEN`) sets aside roles
  that are plainly not software work (chip design, hardware, sales, people
  managers, ...) with a reason. The user can put any of them back
  (`included = true`); a later scan keeps that choice. Set-aside roles are
  not read in full and not scored.
- **Scan.** `POST /company-roles/scan {company}` reads the company's boards
  the backend may read (Greenhouse, Lever, Ashby, Comeet, careers sites,
  Amazon), stores each role, reads up to 80 missing descriptions, and marks a
  role `gone_at` when a complete list from the same board no longer has it
  (cleared if it comes back). It answers `{results, browser_source_ids}`; the
  page then asks the extension (`SCAN_COMPANY_ROLES`) to read those Workday
  boards with `GET /company-roles/browser-plan?company=` (no keywords, the
  title screen's words, `report_all: true`, up to 150 descriptions) and
  `POST /company-roles/browser-results` (`{source_id, jobs, listed, labels,
  stopped}`; `listed` is every role in your places, `jobs` the ones read in
  full).
- **Scoring.** `POST /company-roles/score {company}` queues the kept roles
  that have a description and no score, or a score older than the last change
  to the candidate files. They are scored one at a time by the batch scorer
  below, with the same prompt and model as `POST /jobs/{id}/score-fit`.
- **List.** `GET /company-roles?company=` returns each role with its fit, its
  screen reason, and `history`: the matching job you already have, found by
  `external_job_id` or a unique title, with its application status and date.
  `GET /company-roles/companies` lists the companies a scan can read.
  `PATCH /company-roles/{id} {included}` puts a role back or sets it aside.
- **Referral tracking.** `PATCH /company-roles/{id}` also takes
  `referral_stage` (`picked`, `asked`, `referred`, `dropped`, or `null` to
  unpick; a change stamps `referral_stage_at`) and `referral_note` (at most
  2000 characters; blank clears it). Send only the fields that change.
  `GET /company-roles/picks` lists every picked role across companies,
  newest change first, including roles no longer listed. A scan never
  changes a pick. The Referrals tab shows the picks above the company
  picker, and each scored role opens its full requirement list (met and
  gap, required and preferred) and reasons.
- **Preparing an application.** A referral still needs a tailored resume,
  so `POST /company-roles/{id}/job` makes the role one of your jobs and
  returns `{job_id, made}`: the job `history` already matches, else the job
  with the same address, else a new job with the role's description and
  its fit (copied, so it is not scored again). A role whose description was
  not read is refused with 409. The Referrals tab offers "Prepare
  application" on picked roles and opens the job; a role that is already
  one of your jobs shows "Open job".
- **Nothing is sent to anyone.** "Copy for referrer" copies the company, job
  id, title, place and link to the clipboard; the user sends it themselves.

## Batch fit scoring (added 2026-12-20)

`app.fit_batch` scores postings one after another on one background thread,
so many jobs can be scored with one press without running model calls side
by side.

- `GET /fit-batch`: `{running, current, queued, done, failed, total,
  started_at, finished_at, jobs: {unscored, stale, inputs_changed_at}}`.
  `jobs` counts open jobs (with a description, no application, not closed)
  that have no score, and those scored before `inputs_changed_at`: the newest
  change to the candidate profile, skills inventory, evidence bank, dealbreakers or master
  resume files, the files the fit prompt reads.
- `POST /fit-batch/jobs {scope: "unscored" | "stale"}` queues those jobs.
  A posting already queued or being scored is not queued twice.
- `DELETE /fit-batch` drops what is still queued; the posting being scored
  finishes.
- One failure is recorded in `failed` with a short message and the batch goes
  on. The queue lives in memory: restarting the backend drops it, and a
  posting's own `fit_scoring` flag clears as with a single score.


## Sorting and filtering the lists (added 2026-12-24)

- `GET /inbox-shortlist` also returns `scores` (`{posting id: {score,
  verdict}}`, dry runs left out), and `best` holds up to 100 rows. The page
  shows ten, after its filters.
- `pending` lists the ids still to score. `POST /inbox-shortlist/score` takes
  an optional `{only, everything}`: `only` keeps to those postings, and
  `everything` queues all that are left instead of the next 20.
- A scoring batch drops what is still queued after three failures in a row
  (`halted` in `GET /fit-batch`), as when a usage limit is reached.
- A run sets `gone_at` on a waiting posting when the Greenhouse, Lever, Ashby
  or Comeet board that filed it answers without it, and clears it when the
  posting is listed again. Such a row is not up for review or scored. A failed
  or empty answer changes nothing, and boards read by search are left alone.
- Jobs and To review keep `sort` (`fit`, `fit-asc`), `company` and `country`
  in the page's address. The country is read from the location text in the
  frontend (`lib/countries.ts`) and is not stored.

## Introductions (added 2026-12-24, ADR-019)

- `GET /contacts`: `{total, imported_at}`. `PUT /contacts {csv}` replaces the
  list with LinkedIn's `Connections.csv` (422 with a message when it is another
  file, and the old list stays). `DELETE /contacts` forgets it.
- `GET /jobs/{id}/introductions`: `{connections, contacts, introductions,
  introducers}`.
  `contacts` are your connections at the job's company, each with `field`
  (`technical`, `recruiting`, `other`, from the job title) and `match` (`yes`,
  or `maybe` when one company name only starts like the other).
- `GET /introducers`: `[{id, name, member_id}]`, the connections who offered to
  introduce you. `POST /introducers {name, link}` takes the address of a
  LinkedIn people search with "Connections of" set to that one person, keeps
  only LinkedIn's id for them, and answers with the whole list (422 with a
  message for another link; the same person again is renamed).
  `DELETE /introducers/{id}` removes one.
- `GET /introductions` lists every ask; `POST /introductions` records one from
  `job_id` or `company`, with `connector_name` and optionally `direct`,
  `employee_name` and `employee_position`. `PATCH /introductions/{id}` takes
  `status` (`to_ask`, `asked`, `introduced`, `no`; a change stamps
  `status_at`) and `note`. `DELETE` removes one.
- Nothing here is sent to LinkedIn, to a contact or to a model.
