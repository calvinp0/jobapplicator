# 191 — Add opt-in Claude classification for ambiguous application emails

## Goal

Email classification is phrase matching. It handles template rejections and misses anything worded unusually. Add an opt-in second pass that asks Claude to classify only the emails the rules could not decide.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/013-claude-cli-structured-tasks.md` — email content leaves the machine only on opt-in.
- `backend/app/gmail_application_classifier.py` (`classify_candidate`, labels, evidence).
- `docs/contracts/gmail_integration.md`, `docs/contracts/application_status.md`.

Depends on: `169-backend-claude-structured-client`.

## Scope

- Add setting `gmail_claude_classification` (default false) with `GET/PUT` under `/gmail/`.
- When enabled and the rule classifier returns its unknown or low-confidence result, call the structured client with sender domain, subject and snippet only (no full body, no attachments).
- Schema: `label` (the existing label set), `confidence` (0-1), `reason` (one sentence), `quote` (a phrase from the input).
- Record `match_method = "claude"` and the reason in the evidence JSON. Below 0.7 confidence, keep the rule result.
- A Claude result never changes an application's status on its own if the existing flow requires operator confirmation.

## Allowed files

- `backend/app/gmail_application_classifier.py`
- `backend/app/gmail_claude_classifier.py`
- `backend/app/gmail_settings.py`
- `backend/app/routers/gmail.py`
- `backend/app/routers/applications.py`
- `backend/app/schemas.py`
- `backend/tests/test_gmail_claude_classifier.py`
- `backend/tests/test_gmail_application_classifier.py`
- `docs/contracts/gmail_integration.md`
- `agent_tasks/191-gmail-claude-classification-second-pass.md`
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

- Sending full email bodies.
- Drafting or sending replies.
- Frontend toggle (follow-up).

## Acceptance criteria

- With the setting off, no structured call is made (asserted in a test).
- A rule-decided email never triggers a call.
- A low-confidence response leaves the rule result in place.
- The call input contains subject, snippet and sender domain only.

## Verification

```bash
python -m pytest backend/tests/test_gmail_claude_classifier.py backend/tests/test_gmail_application_classifier.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add opt-in Claude classification for ambiguous emails (task 191)
```

Do not push.
