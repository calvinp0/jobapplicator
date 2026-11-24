# 171 — Add ADR-012 and contract for assisted job discovery

## Goal

Record the decision to add assisted job discovery. The operator's bottleneck is finding jobs: the database holds 8 captured jobs in total, all captured by hand from LinkedIn. The product requirements currently list 'No autonomous job searching' and 'No scraping job sites at scale' as non-goals. This task narrows those non-goals so the app may poll public applicant-tracking job boards for a user-curated company watchlist, and defines the contract the implementation tasks follow.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/000-template.md` — ADR format.
- `docs/adr/003-human-in-the-loop-submission.md`, `docs/adr/005-browser-assisted-current-page-capture.md`, `docs/adr/007-capture-provider-architecture.md` — the decisions this ADR extends.
- `docs/contracts/browser_extension_capture.md` — the existing capture payload.
- `backend/app/models.py` (`JobCapture`, `Job`) and `backend/app/routers/captures.py` — the confirm flow discovery must reuse.

## Scope

- Add `docs/adr/012-assisted-job-discovery.md` (Status: Accepted). Decision, at minimum:
  - Discovery reads only public, unauthenticated job-board endpoints that applicant-tracking vendors publish for this purpose (Greenhouse, Lever, Ashby).
  - Sources are a user-curated watchlist of company boards. No crawling of search results, no LinkedIn scraping, no logged-in sessions, no profile or contact harvesting.
  - Discovered postings become unconfirmed `JobCapture` rows through a new capture provider (ADR-007). A human still confirms each one before a `Job` exists.
  - Polling is rate-limited (one request per board per run, a minimum interval between scheduled runs) and off by default.
  - Submission stays manual (ADR-003 unchanged).
- Amend `docs/product_requirements.md`: replace the blanket 'No autonomous job searching' non-goal with the narrowed rule above, and add a 'Job Discovery' section. Leave every other non-goal intact.
- Add `docs/contracts/job_discovery.md` defining: the source record (`provider`, `board_token`, `company_name`, `enabled`), the filter record (include keywords, exclude keywords, locations, remote flag), the normalized posting shape, the capture method id `ats_board_poll`, the dedupe key (canonical URL, then `provider` + external job id), and the discovery-run record.

## Allowed files

- `docs/adr/012-assisted-job-discovery.md`
- `docs/product_requirements.md`
- `docs/contracts/job_discovery.md`
- `agent_tasks/171-adr-assisted-job-discovery.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `scripts/**`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Any implementation (tasks 172, 173, 174, 175, 189).
- Form prefill or any submission assistance (task 194).
- LinkedIn, Indeed, or any source that needs a login or forbids automated access.

## Acceptance criteria

- The ADR exists, follows the template, and references ADR-003, ADR-005 and ADR-007.
- `docs/product_requirements.md` no longer forbids watchlist polling and still forbids auto-submission, auto-attach, Easy Apply clicking and recruiter messaging.
- `docs/contracts/job_discovery.md` defines every record listed in Scope.
- No product code is modified.

## Verification

```bash
test -f docs/adr/012-assisted-job-discovery.md
test -f docs/contracts/job_discovery.md
grep -q ADR-003 docs/adr/012-assisted-job-discovery.md
grep -q ADR-007 docs/adr/012-assisted-job-discovery.md
grep -q ats_board_poll docs/contracts/job_discovery.md
grep -qi 'auto-submitting applications' docs/product_requirements.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Add ADR-012 and contract for assisted job discovery (task 171)
```

Do not push.
