# Browser Extension (Chrome and Firefox)

The current-page capture extension is built from a single codebase
under `extension/src/` and produces two loadable variants — one for
Chromium-based browsers and one for Firefox — under
`extension/dist/chrome/` and `extension/dist/firefox/`.

For the deeper behavioral contract (permissions, payload shape,
forbidden behaviors) see
[`docs/contracts/browser_extension_capture.md`](contracts/browser_extension_capture.md).

## Build

```bash
cd extension
npm install
npm run build
```

This produces:

```text
extension/dist/chrome/    Loadable in Chrome / Chromium / Edge / Brave.
extension/dist/firefox/   Loadable as a temporary add-on in Firefox.
```

Both variants share the same JavaScript source. Only the manifest
differs:

- `extension/manifest.json` — Chrome MV3 with a service worker.
- `extension/manifest.firefox.json` — Firefox MV2 with a
  `background.scripts` array, `browser_action` for the toolbar button,
  host patterns folded into `permissions`, and a
  `browser_specific_settings.gecko.id`. MV2 is the most reliable shape
  for Firefox temporary add-ons — Firefox's MV3 background story has
  historically rejected `service_worker` manifests, and the MV2 form
  loads cleanly across Firefox 109+.

The runtime code uses a small compatibility wrapper
(`extension/src/browser_api.js`) that resolves
`globalThis.browser ?? globalThis.chrome` and exposes
`injectContentScript(tabId, file)`, which feature-detects
`scripting.executeScript` (Chrome MV3) and falls back to
`tabs.executeScript` (Firefox MV2). The popup uses that single helper
so there are no per-browser code paths in the popup, content, or
options scripts.

## Chrome setup

1. Open `chrome://extensions`.
2. Toggle **Developer mode** on.
3. Click **Load unpacked** and choose `extension/dist/chrome/`.
4. Pin the extension's action button for convenience.

## Firefox setup (temporary add-on)

Firefox can load an unsigned extension as a *temporary add-on*. This
is the right path for local development; signing/distribution is not
needed.

1. Open Firefox.
2. Go to `about:debugging`.
3. Click **This Firefox**.
4. Click **Load Temporary Add-on**.
5. Select `extension/dist/firefox/manifest.json`.
6. Open a job posting page (LinkedIn, or one of the pages listed in
   [Capturing a non-LinkedIn page](#capturing-a-non-linkedin-page)).
7. Click the extension's action button.
8. Click **Capture this job page**.

Firefox removes temporary add-ons every time the browser restarts.
After a restart, repeat steps 2–5.

If you want a persistent install for personal use, you can package the
extension and sign it via Mozilla's
[Add-on Developer Hub](https://addons.mozilla.org/) or use the unbranded
`web-ext` tooling locally:

```bash
cd extension
npm run lint:firefox       # runs web-ext lint via npx --yes
```

## Backend URL configuration

The extension talks to the local backend at `http://localhost:8000` by
default. To override, open the extension's **Options** page
(`Capture this job page` popup → **Configure** link, or
`about:addons` → **Extension options** in Firefox / `chrome://extensions`
→ **Details** → **Extension options** in Chrome) and set:

```text
Backend API base URL: http://localhost:8000
```

The page exposes:

- **Save** — persists the value via the extension's
  `storage.local` API.
- **Reset to default** — restores `http://localhost:8000`.
- **Test connection** — probes `GET <base>/health` to confirm the
  backend is reachable.

The capture popup itself shows the configured backend URL and a
"Connected to backend" / "Could not reach backend at \<url\>" status
on open, so most users never need to touch the options page.

## An app at a public address

When the app runs on another computer behind Cloudflare Access
([ADR-018](adr/018-one-address-behind-cloudflare-access.md)), build the
extension for that address:

1. In Cloudflare Zero Trust, create a **service token**. It shows the secret once.
2. Give the app's Access application a second policy: action **Service Auth**,
   include **Service Token**, that token.
3. Add its client ID to `JOBAPPLY_ACCESS_SERVICE_TOKENS` where the app runs.
4. Run `make extension-connect` and enter the address, client ID and secret.
   They are kept in `extension/local.json`, which git ignores.
5. Load the extension again from `extension/dist/`.

It then has permission for that one address and sends everything there, whatever
the Options page said before. The key goes with requests to that address only.
It is in `extension/dist/`, so do not share that folder. The scripts that run
inside web pages never contain it; the build fails if they would. Delete
`local.json` and build again to go back to the app on this computer.

## Capture workflow

1. Start the backend (`uvicorn app.main:app --reload`).
2. Open the JobApplicator frontend at `http://localhost:5173`.
3. Open a job posting in the browser (LinkedIn, or a page described in
   [Capturing a non-LinkedIn page](#capturing-a-non-linkedin-page)).
4. Click the extension's action button.
5. The popup shows the configured backend URL and whether it is
   reachable.
6. Click **Capture this job page**. The popup parses the page in place
   and surfaces the extracted fields.
7. Review the preview.
8. Click **Send to backend**, which appears once the page is captured.
9. On success, the popup shows "Captured. Open in JobApplicator." and
   offers a link to the job's workspace.
10. On failure, the popup shows "Capture failed: \<safe error\>".

## Capturing a non-LinkedIn page

Besides LinkedIn, the extension captures:

- Greenhouse hosted postings: `boards.greenhouse.io/<token>/jobs/<id>`
  and `job-boards.greenhouse.io/<token>/jobs/<id>`.
- Lever hosted postings: `jobs.lever.co/<token>/<id>`.
- Ashby hosted postings: `jobs.ashbyhq.com/<token>/<id>`.
- Any other `http(s)` page that carries a schema.org `JobPosting`
  JSON-LD block, such as a company careers page.

To capture one:

1. Open the posting on its own page in the browser.
2. Click the extension's toolbar button.
3. Click **Capture this job page** and review the preview (title,
   company, location, description).
4. Click **Send to backend**.

The extension reaches these pages only through the `activeTab` grant
the browser gives when you click the toolbar button, together with
on-demand script injection. The manifests list no host access beyond
LinkedIn job pages and the local backend, so the extension cannot read
any other site until you click.

Captures from Greenhouse, Lever and Ashby carry the same
`external_job_id` form the discovery run files
(`<board_token>:<posting id>`, see
[`docs/contracts/browser_extension_capture.md`](contracts/browser_extension_capture.md)),
so a posting captured by hand and the same posting found by discovery
share one `(source_platform, external_job_id)` pair.

Limits:

- A Greenhouse board embedded in an iframe on a company domain is not
  read, because the extension only reads the top page. Open the hosted
  `boards.greenhouse.io` page of the posting instead.
- Board index pages (a company's full list of openings) are refused.
  Open a single posting.
- A page with no recognizable job content shows
  "Capture failed: Not a job page".
- Browser-internal pages (`chrome://`, `about:`, `file:`) show
  "This page cannot be captured."
- Descriptions are converted to plain text. Markup inside the page's
  JSON-LD is never inserted into a page or the popup as HTML.

## Getting jobs from a WhatsApp group

Open the group in WhatsApp Web, open the popup and press **Get jobs from this
chat**. New jobs go to the app's Discover page for review, past your filters.

- Only messages loaded on the page are read. Scroll up first for older ones.
- WhatsApp cuts long messages short. The popup says so: click "Read more" on
  them and press the button again.
- Links read before are skipped, so pressing it often costs nothing.
- LinkedIn posts (`lnkd.in`) are listed in the popup for you to open.

The button works only in the tab you press it in, and sends a title, link and
company per job. Senders, numbers and other text stay on the page. See ADR-020.

## Getting jobs from Jobify

Open a list of jobs, or one job, on jobify360.co.il and press **Get jobs from
this page**. It reads the jobs shown there (ten on a list), opens each new one
for its description, and stops. For more, go to the next page and press again.

- Jobs you already have are skipped, by address or by company and title.
- Jobify's estimated salary and other added text are left out.
- Jobs Jobify took from LinkedIn are kept under their LinkedIn address.

See ADR-022.

## Version

The popup shows the installed version, and the Discover page shows it beside
the one the app was built with. The number lives in
`frontend/src/lib/extensionVersion.json`. After changing the extension run
`npm run bump` in `extension/`; a test fails until you do. To update Firefox,
run `scripts/install_firefox_extension.sh` and restart it.

## Privacy and safety

- The extension captures **only when the user clicks Capture this job
  page**. It is a no-op until then — no background polling, no page
  scraping on navigation, no autostart on Firefox / Chrome launch.
- On the app's own page (`localhost:5173`) a small bridge script lets the
  jobs list's "Check which postings are still open" ask the extension to
  check Workday postings too. It answers no other request. After updating
  the extension, reload it (Chrome: Extensions → reload; Firefox: reload the
  temporary add-on) and then reload the app page.
- The extension sends captured page data **only** to the configured
  local JobApplicator backend. It does not contact any third-party
  service.
- The extension does **not** submit job applications.
- The extension does **not** click apply buttons.
- The extension does **not** read Gmail.
- Captured page text is held in popup memory only until the user
  clicks Send to backend, and is discarded when the popup closes.

## Troubleshooting

### "Could not reach backend at http://localhost:8000"

The popup's health check failed. Common causes:

- The backend is not running. Start it with
  `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`.
- The backend is running on a different port. Open the extension's
  **Options** page and update the Backend API base URL.
- A firewall blocks loopback connections.

### Capture failed: CORS / extension origin issue

Firefox extension origins look like `moz-extension://<uuid>` and
Chrome extension origins like `chrome-extension://<id>`. The backend
allows both via a narrow CORS regex
(`^(moz|chrome)-extension://...$` — see `backend/app/main.py`). If
you have customized CORS locally, make sure that regex still matches
your browser's origin.

### Firefox temporary add-on disappeared after restart

This is expected. Temporary add-ons are removed every time Firefox
restarts. Reload from `about:debugging → This Firefox → Load
Temporary Add-on`.

### Firefox says "background.service_worker is currently disabled. Add background.scripts."

The Firefox manifest is being read as MV3 service-worker syntax,
which Firefox's temporary add-on loader rejects. Make sure you are
loading the *built* Firefox variant, not the Chrome manifest at the
source root:

```text
extension/dist/firefox/manifest.json    ✅ Firefox MV2 with background.scripts
extension/manifest.json                  ❌ Chrome MV3, has background.service_worker
```

Rebuild if needed (`cd extension && npm run build`) and re-select
`extension/dist/firefox/manifest.json` from
`about:debugging → This Firefox → Load Temporary Add-on`. The Firefox
manifest uses `background.scripts`; if you ever see this error from a
Firefox-targeted manifest, it has reverted to MV3 service-worker
syntax and needs to go back to the MV2 form documented above.

### Page blocks content-script access

A small number of job pages render behind layouts that prevent
the parser from finding the description container. The popup will say
"Description missing". The page may need to be scrolled or "Show more"
expanded so LinkedIn fully hydrates the description; click Capture
again.

### Firefox capture only fills the URL

The popup shows the URL but title / company / description are blank,
and the Review Capture page in the cockpit looks empty:

1. Reload the LinkedIn job page so the right pane has time to hydrate.
2. Wait for the job details (title, company, description) to render.
3. Click the extension button and **Capture this job page** again. The
   content script retries the parse with a small backoff, so giving the
   page a moment before clicking gives it a better chance.
4. If a field is still missing, the extension now ships a bounded page
   text fallback alongside the URL. Open Captures in JobApplicator —
   the Review Capture page prefills the description from that fallback
   and shows a "Structured LinkedIn fields were not detected" warning,
   with a **Raw captured text preview** section you can copy from.
5. You can also select the relevant text on the LinkedIn page before
   clicking Capture; the selection is sent as `selected_text` and is
   used as the description if no structured description was found.
6. If you regularly see empty captures on a layout that other pages
   parse fine, LinkedIn likely changed the DOM. The selector lists in
   `extension/src/parser.js` (`TITLE_SELECTORS`, `COMPANY_SELECTORS`,
   `LOCATION_SELECTORS`, `DESCRIPTION_SELECTORS`) are the right place
   to add a new variant. For Greenhouse, Lever and Ashby pages, the
   fallback selectors are in `extension/src/site_parsers.js`; the
   JSON-LD reader is `extension/src/jsonld.js`.

The capture payload includes a `diagnostics` object that records which
selectors matched and which fallbacks fired. The Capture detail row in
the cockpit surfaces that information so you can tell at a glance
whether the parser failed or the page genuinely had no description.

### Wrong backend URL stored

Open the extension's **Options** page and click **Reset to default**.
This restores `http://localhost:8000`.

## Chrome vs Firefox notes

| Concern | Chrome | Firefox |
| --- | --- | --- |
| Manifest version | MV3 | MV2 |
| Background form | `service_worker` (`type: module`) | `background.scripts` (`persistent: true`, so there is nothing to wake) |
| Action key | `action` | `browser_action` |
| Host patterns | `host_permissions` | merged into `permissions` |
| Script injection | `chrome.scripting.executeScript` | `browser.tabs.executeScript` |
| Add-on ID | implicit | `browser_specific_settings.gecko.id` required |
| Install | `chrome://extensions` → Load unpacked | `about:debugging` → Load Temporary Add-on |
| Survives restart | Yes | No (temporary add-on) |
| Storage API | `chrome.storage.local` | `browser.storage.local` |

The shared source uses the `browser_api.js` wrapper —
`browserApi` resolves to whichever global the host browser exposes,
and `injectContentScript()` smooths over the MV3/MV2 script-injection
difference — so neither popup, content, options, nor background code
branches on the host browser.

## Captured URL vs canonical URL

LinkedIn renders the same posting at several URL shapes. A capture from the
collections shell looks like:

```text
https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4415730750&origin=…
```

The backend canonicalizes this deterministically (no LLM, no network call)
into:

```text
https://www.linkedin.com/jobs/view/4415730750
```

Both URLs are persisted on the `JobCapture` and on the promoted `Job`:

- `source_url` — the raw URL the extension shipped, preserved verbatim so
  the original capture is recoverable for debugging.
- `canonical_url` — the cleaned form used for display, copy-link, and
  dedup.
- `external_url` — equal to `canonical_url` going forward. The column
  predates this split and is kept for backwards compatibility with code
  that already reads it.
- `external_job_id` — extracted from `/jobs/view/<id>` or the
  `currentJobId` query parameter when the URL is a LinkedIn job page.

The canonicalizer also strips common tracking parameters (`utm_*`,
`fbclid`, `gclid`, `mc_cid`, `mc_eid`) from non-LinkedIn URLs while
preserving platform-specific job-identifying query strings. Implementation
is in `backend/app/url_canonicalizer.py`; see
`docs/contracts/browser_extension_capture.md` for the contract.

This is **not** a link shortener. The canonicalizer does not call any
external service, does not shorten or hash URLs, and does not change the
identity of the linked job — it only removes routing/tracking noise from
URLs that already point at the same resource.

The Review Capture page in the cockpit shows the canonical URL in the
URL field and exposes the original captured URL behind a small
**Original captured URL** disclosure when the two differ.

## Out of scope

- Submitting job applications.
- Auto-clicking Easy Apply or external Apply buttons.
- Background polling or batch scraping of search results.
- Profile / contact harvesting.
- Capture providers other than the current-page parsers for LinkedIn,
  Greenhouse, Lever, Ashby and schema.org `JobPosting` pages.
- Reading any page without a click on the toolbar button, and form filling.
- URL shortening or any form of link rewriting that changes the identity
  of the linked job.
