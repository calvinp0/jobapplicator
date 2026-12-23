# Contract: Browser Extension Current-Page Capture

This document is the contract for the browser extension capture provider
that lives under `extension/`. It is one of several capture providers
described in `docs/architecture.md` and ADR-007. It exists to give the user
a smoother intake of LinkedIn, Greenhouse, Lever, Ashby and schema.org
`JobPosting` pages than manual copy/paste while preserving the
human-in-the-loop posture required by ADR-005.

## Browser variants

The same source bundles to two variants:

- `extension/manifest.json` — Chrome / Chromium / Edge / Brave
  (Manifest V3). Background runs as a `service_worker`
  (`type: module`); the content script is injected with
  `scripting.executeScript`.
- `extension/manifest.firefox.json` — Firefox (Manifest V2). Background
  runs as a `background.scripts` array, host patterns are listed under
  `permissions`, the content script is injected with
  `tabs.executeScript`, and the manifest declares a
  `browser_specific_settings.gecko.id`. The build produces a loadable
  `dist/firefox/` folder; users load it as a *temporary add-on* via
  `about:debugging`.

Runtime code resolves WebExtension APIs through a small wrapper
(`extension/src/browser_api.js`) that uses
`globalThis.browser ?? globalThis.chrome` — no per-browser code paths
in the popup / content / background / options scripts.

## Permissions

Both manifests request the same minimum permissions. The Chrome
manifest lists the `scripting` permission; the Firefox MV2 manifest has
no such permission and injects through `tabs.executeScript` under
`activeTab`.

| Permission | Why it is needed |
| --- | --- |
| `activeTab` | Allows the extension to access the *currently focused tab only*, and only after the user explicitly clicks the action button. This is the only access the extension has to pages other than LinkedIn job pages. |
| `scripting` | (Chrome only) Allows the popup to inject the content script on demand after the user clicks Capture. |
| `storage` | Persists the user-configurable Backend API base URL via `storage.local`. No page content is ever stored here. |

Host permissions are scoped to:

- `https://www.linkedin.com/jobs/*` — the only site the extension can
  read without the `activeTab` grant from a click. Greenhouse, Lever,
  Ashby and company pages are read through `activeTab` alone.
- One `https://` address, only in a build with `extension/local.json`: the app
  itself, when it runs on another computer. See "An app at a public address" in
  `docs/browser_extension.md`.
- `http://127.0.0.1:8000/*` and `http://localhost:8000/*` — the local
  backend endpoint the popup posts to. Both forms are listed because
  some browsers normalize one form to the other when matching host
  permissions.

The extension does **not** request `<all_urls>`, `tabs`, `webNavigation`,
`history`, or `cookies`. The user can override the backend host via the
options page; the manifest's host permissions still constrain which
origins the popup is *allowed* to talk to.

## Allowed behaviors

- Extract structured fields from the *currently loaded* job page
  (LinkedIn, hosted Greenhouse, Lever or Ashby, or any `http(s)` page
  with a schema.org `JobPosting` JSON-LD block) after an explicit user
  click on the action button.
- Show the extracted preview in the popup so the user can review before
  sending.
- POST the normalized payload to `POST http://127.0.0.1:8000/captures`
  when the user clicks "Send to backend".
- Refuse pages with no recognizable job content: a non-`http(s)` URL,
  a board index page, or a page with neither a hosted-posting URL nor a
  `JobPosting` block. The popup shows "Capture failed: Not a job page"
  or "This page cannot be captured." and nothing is sent.

## Forbidden behaviors

In line with `docs/product_requirements.md`, `docs/architecture.md`, and
ADR-005:

- No autonomous browsing.
- No background crawling, polling, or scheduled scraping.
- No batch scraping of job search results.
- No profile or contact harvesting.
- No auto-clicking Easy Apply.
- No auto-attaching files, auto-filling forms, or auto-submitting
  applications.
- No recruiter messaging automation.
- No telemetry beyond the explicit POST to the local backend the user
  triggered.

The background service worker does not run on a timer and does not inject
content scripts into job sites on page load. The capture script is injected
on demand by the popup *after* the user clicks Capture. One script loads on
page load, and only on local addresses (`http://localhost/*`,
`http://127.0.0.1/*`) and the app's public address when the build has one: the
app bridge (`app_bridge.js`). The manifest cannot
name the app's port, because Firefox never matches an address pattern that
has one, so the bridge answers only a page on port 5173 and ignores every
other local page. In a build for a public address it answers only there. It passes three
requests from the app's page to the background: `PING`;
`SCAN_WORKDAY_SOURCES`, sent when the user presses "Find new jobs" on the
Discover page; `CHECK_WORKDAY_POSTINGS`, sent when the user presses
"Check which postings are still open" on the jobs list; and
`SCAN_COMPANY_ROLES` with a `company` name (at most 200 characters), sent
when the user presses "Scan" on the Discover page's Referrals tab. It ignores
any other message, and messages from any other window or address.

## Payload shape

The payload posted to the backend mirrors `JobCaptureCreate` in
`backend/app/schemas.py`:

```json
{
  "source_platform": "linkedin",
  "capture_method": "browser_extension_current_page",
  "external_url": "https://www.linkedin.com/jobs/view/4012345678/",
  "external_job_id": "4012345678",
  "company": "Example Corp",
  "title": "Senior Machine Learning Engineer",
  "location": "Berlin, Germany",
  "description_text": "About the role: ...",
  "application_method": "easy_apply",
  "raw_text": "...visible text of the job container...",
  "page_title": "Senior Machine Learning Engineer at Example Corp | LinkedIn",
  "page_text": "...bounded body-text excerpt, up to 20000 chars...",
  "selected_text": null,
  "diagnostics": {
    "extractor": "linkedin",
    "selectors_matched": {
      "title": true,
      "company": true,
      "location": true,
      "description": true
    },
    "fallbacks_used": {
      "og_title": false,
      "document_title": false,
      "meta_description": false
    },
    "document_title": "Senior Machine Learning Engineer at Example Corp | LinkedIn",
    "body_text_length": 12345,
    "url_has_current_job_id": false,
    "has_selected_text": false
  },
  "captured_at": "2026-05-22T12:00:00.000Z"
}
```

Field rules:

- `source_platform` is one of `"linkedin"`, `"greenhouse"`, `"lever"`,
  `"ashby"` or `"company_site"`. It comes from the page host:
  `boards.greenhouse.io` and `job-boards.greenhouse.io` give
  `greenhouse`, `jobs.lever.co` gives `lever`, `jobs.ashbyhq.com` gives
  `ashby`, and any other `http(s)` page with a `JobPosting` block gives
  `company_site`.
- `capture_method` is always `"browser_extension_current_page"`.
- `external_url` is the page URL at capture time.
- `external_job_id` for LinkedIn is parsed from `/jobs/view/<id>` or the
  `currentJobId` query parameter; `null` if neither is present. For
  hosted boards it is `<board_token>:<posting id>`, derived from the
  page URL and identical to the form `backend/app/job_boards.py` files
  for discovered postings:

  | Platform | Page URL | `external_job_id` |
  | --- | --- | --- |
  | `greenhouse` | `boards.greenhouse.io/<token>/jobs/<id>` (also `job-boards.greenhouse.io`, and `/embed/job_app?for=<token>&token=<id>`) | `<token>:<id>` |
  | `lever` | `jobs.lever.co/<token>/<uuid>` (optional `/apply`) | `<token>:<uuid>` |
  | `ashby` | `jobs.ashbyhq.com/<token>/<uuid>` (optional `/application`) | `<token>:<token>/<uuid>` |

  The Ashby form repeats the token because the backend uses the whole
  path of the posting URL as the posting id. The board token keeps the
  case used in the URL. Board index pages yield no id. A JSON-LD
  `identifier` never replaces the URL-derived id; it is kept only in
  `diagnostics.jsonld.identifier`. For `company_site`, `external_job_id`
  is `null`.
- `company`, `title`, `location` may be `null` if the page does not expose
  them. The backend's `POST /captures/{id}/confirm` step is what enforces
  required-field validation.
- `description_text` is the visible text of the job description container;
  may be the empty string if not found.
- `application_method` is, for LinkedIn, `"easy_apply"` if a visible Easy
  Apply button is detected, `"external"` if a visible "Apply" /
  "Apply on company site" button is detected, otherwise `null`. For all
  other platforms it is `"external"`.
- `raw_text` is, for LinkedIn, the visible text of the job container
  (top card + description), scoped to avoid LinkedIn-wide navigation
  chrome. It is `null` for other platforms.
- `page_title` is the raw `document.title`. Always sent so the Review
  Capture page can prefill the title when the structured selectors miss
  and the OG fallback is also absent.
- `page_text` is a bounded (≤ 20000 chars) visible-text excerpt of the
  whole `<body>`. Used as a description fallback when no description
  container resolves.
- `selected_text` is whatever the user had selected on the page at
  capture time, or `null`. The Review Capture page prefers this over
  `page_text` when both are present because it represents an explicit
  user intent about which text matters.
- `diagnostics` is a free-form object the extension fills with which
  selectors matched and which fallbacks fired. It must not contain
  cookies, tokens, or any other sensitive page state. `extractor` is
  `"linkedin"`, `"greenhouse"`, `"lever"`, `"ashby"` or `"jsonld"`
  (company pages). Non-LinkedIn captures also carry `platform` and a
  `jsonld` object with `blocks_found`, `blocks_malformed`,
  `job_postings_found` and `identifier`.
- For non-LinkedIn pages, field values come from the JSON-LD
  `JobPosting` first, then from the site's DOM selectors (Greenhouse,
  Lever, Ashby), then from `og:title` / `<title>` and the meta
  description. `title`, `company` and `location` are capped at 512
  characters and `description_text` at 20000.
- JSON-LD is untrusted page content. Blocks are parsed defensively
  (malformed JSON is skipped, arrays, `@graph` and multiple blocks are
  walked within fixed limits, non-string values are ignored), and HTML
  in a description is converted to plain text in an inert document. It is
  never inserted into a live page or the popup as HTML.
- `captured_at` is set by the popup (the sender), not by the parser.

The backend treats this payload as untrusted input (ADR-005). A complete
capture (title, company, URL and description all non-empty) is confirmed into
a `Job` by `POST /captures` itself. An incomplete one stays pending until the
user confirms it via `POST /captures/{id}/confirm`.

## Backend response

`POST /captures` returns `201` with the capture as `GET /captures/{id}` shows
it plus four fields the popup reads:

| Field | Meaning |
| --- | --- |
| `auto_confirmed` | The capture was complete and is now confirmed. |
| `job_id` | The `Job` created, or the existing one that was reused. |
| `job_reused` | `job_id` is an existing `Job` found by canonical URL. |
| `filled_in` | An existing capture was updated instead of a new one being added. Defaults to `false`. |

### A posting that discovery already filed

When the posting exists as an unconfirmed, not dismissed capture filed by
software (`capture_method` `ats_board_poll`, `operator_import` or
`gmail_job_alert`), the backend updates that row and returns it with `201`,
`filled_in: true` and the same `id`. The matching, the merge of fields, the
`diagnostics.discovery` provenance key and the auto-confirm step are in
`docs/contracts/job_discovery.md`, "Fill-in rule". The payload shape does not
change. The popup shows its usual 2xx messages for this response.

### A posting the user dismissed

When no live software-filed capture matches and a dismissed one does
(unconfirmed hand captures of the posting do not change this), nothing is
written and the dismissal is not undone. The response is `409`:

```json
{
  "detail": "You dismissed this posting in JobApplicator. Nothing was captured.",
  "reason": "capture_dismissed",
  "capture": { "id": "...", "dismissed_at": "...", "...": "..." }
}
```

`detail` is a plain string, unlike the other `409` responses of the captures
endpoints, whose `detail` is an object. The popup shows a string `detail` as
"Capture failed: <detail>", so the user sees that the posting was dismissed
and is not told that anything was captured. `capture` is the dismissed
capture, in the shape of `GET /captures/{id}`.

### A posting that already has a `Job` or a confirmed capture

Unchanged: a new capture row is added, and a complete payload reuses the
existing `Job` when it matches by canonical URL (`job_reused: true`).

## URL canonicalization

The backend canonicalizes the `external_url` value deterministically on
ingest. This is plain string surgery — no LLM, no network round-trip, no
shortening service. The implementation lives in
`backend/app/url_canonicalizer.py`.

LinkedIn rules:

| Input | Output |
| --- | --- |
| `https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4415730750&origin=...` | `https://www.linkedin.com/jobs/view/4415730750` |
| `https://www.linkedin.com/jobs/view/4415730750/?trackingId=abc` | `https://www.linkedin.com/jobs/view/4415730750` |
| `https://www.linkedin.com/jobs/search/?currentJobId=4415730750&keywords=...` | `https://www.linkedin.com/jobs/view/4415730750` |

For non-LinkedIn URLs the canonicalizer only strips widely-recognized
tracking parameters (`utm_source`, `utm_medium`, `utm_campaign`,
`utm_term`, `utm_content`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`) and
preserves the rest of the URL unchanged so platform-specific job
identifiers carried as query strings are not accidentally dropped.

`POST /captures` persists three URL-related fields on the `JobCapture` (and
mirrors them onto the `Job` when the capture is confirmed):

- `source_url` — raw URL exactly as the extension shipped it.
- `canonical_url` — output of the canonicalizer.
- `external_url` — equal to `canonical_url` going forward; kept on the
  table for backwards compatibility with code that already reads it.

`external_job_id` is sourced from the extension first (it already
extracts it for LinkedIn) and falls back to the canonicalizer's
derivation when the extension does not supply one. Dedup of captures
onto an existing `Job` runs against `canonical_url` first, then falls
back to `external_url` so historical rows that pre-date this split
still dedup.

The canonicalizer is intentionally **not** a link shortener:

- It does not call any external service.
- It does not produce a hash, slug, or shortened URL.
- It does not rewrite a URL into a different resource — only removes
  routing/tracking noise from URLs that already point at the same job.

## Loading the extension locally

```bash
cd extension
npm install
npm run build
```

This writes two loadable variants:

- `extension/dist/chrome/` — for Chrome / Chromium / Edge / Brave.
- `extension/dist/firefox/` — for Firefox (temporary add-on).

In Chrome / Chromium / Edge:

1. Open `chrome://extensions`.
2. Toggle **Developer mode** on.
3. Click **Load unpacked** and choose `extension/dist/chrome/`.
4. Pin the extension's action button for convenience.

In Firefox:

1. Open `about:debugging`.
2. Click **This Firefox**.
3. Click **Load Temporary Add-on**.
4. Select `extension/dist/firefox/manifest.json`.

Temporary add-ons are removed when Firefox restarts; reload from
`about:debugging` after each restart.

To use, in either browser:

1. Open a job posting: a LinkedIn page
   (`https://www.linkedin.com/jobs/view/...`), a hosted Greenhouse,
   Lever or Ashby posting, or a page with a `JobPosting` block.
2. Click the action button.
3. The popup shows the configured backend URL and whether the backend
   is reachable. Click **Configure** to change the backend URL.
4. Click **Capture this job page** in the popup and review the preview.
5. Make sure the local backend is running (`uvicorn` at
   `http://127.0.0.1:8000`), then click **Send to backend**.

## Out of scope

- Confirming captures into Jobs (that happens server-side via
  `POST /captures/{id}/confirm`).
- Reviewing captures in a UI (that is the frontend's job — task 010).
- Capture providers other than the current-page parsers (manual paste,
  clipboard, selected-text).
- Greenhouse boards embedded in an iframe on a company domain, and
  board index or search-result pages.
