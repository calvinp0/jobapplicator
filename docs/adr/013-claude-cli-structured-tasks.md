# ADR-013: Claude Code CLI for Low-Risk Structured Tasks

## Status

Accepted

## Context

Besides the `auto` tailoring flow, the backend runs a second kind of model
call: low-risk structured tasks that return a small JSON object from a
bounded input. Today these are the preflight artifacts (job summary, ATS
keywords, role requirements, evidence gap plan). Email classification is a
rule classifier (`backend/app/gmail_application_classifier.py`) that calls
no model.

The experimental local LLM subsystem (`backend/app/local_llm.py`,
`docs/llm_providers.md`) is the only model path for those tasks today. It
marks the preflight tasks and `email_classification` as low risk in
`TASK_RISK`. `local_allowed_for_task` allows a task locally only when the
subsystem's master switch (off by default) and that task's own toggle are
both on, and `provider_for_task` falls back to `claude_code` otherwise.
`app.preflight.run_preflight` has a deterministic extractor for every
preflight artifact and uses it when the local provider is not allowed or
fails. The operator no longer has an OpenAI-compatible endpoint to point
the subsystem at, so in practice preflight always takes the deterministic
path.

Other constraints already in force:

- ADR-002 (Claude Code Worker Boundary) makes the backend the source of
  truth. A model process never mutates the database; the backend validates
  what it returns.
- ADR-009 (LLM Provider Selection) scopes the CLI registry to CLI workers
  and excludes calling a vendor's HTTP API directly from the backend.
- ADR-004 (Evidence-Constrained Resume Tailoring) keeps the claims in any
  generated resume tied to approved source material. Structured tasks do
  not write resume text.
- The tailoring worker already runs `claude --print` under the operator's
  Claude Code login, with the isolation flags in
  `backend/app/llm_providers.py` (`claude_isolation_args`): `--setting-sources
  ""`, `--strict-mcp-config`, and `--tools` limited to
  `Read,Write,Edit,Glob,Grep`. Setting `JOBAPPLY_CLAUDE_ISOLATED` to
  `0`, `false`, `no` or `off` turns isolation off.

This ADR decides how low-risk structured tasks reach a model now that the
local endpoint is gone. The implementation is split across tasks 169
(structured client), 170 (preflight), 177 (job fit scoring), 179
(settings and legacy UI) and 191 (email classification second pass). None
of that code exists when this ADR is accepted; the sections below describe
what those tasks must do.

## Decision

### Invocation

Structured tasks call the Claude Code CLI in print mode, with a JSON schema
for the expected result and with no tools. They reuse the isolation flags
above: `--setting-sources ""` and `--strict-mcp-config`. The `--tools` list
that the tailoring worker passes is replaced by an empty tool set, so the
model can read and write nothing. The process runs in an empty temporary
working directory and receives the prompt on stdin.

The backend validates the returned object against the same schema in Python
before using it. The CLI's own schema handling is not the only check, and a
result that fails validation is treated as a failed call. The structured
client is task 169; it confirms the exact flag spellings against
`claude --help` rather than this ADR fixing them.

### Authentication

Authentication is the operator's Claude Code login. The backend never reads,
copies or forwards the stored login token, and never calls the HTTP API
directly with it. Any model call goes through the CLI process, which manages
its own credentials.

`--bare` stays unused. It authenticates only with an API key or a key
helper and never reads the Claude Code login, which is the reason given in
`claude_isolation_args`. The isolation flags above give the same
separation from the operator's global settings without that restriction.

### Environment

`ANTHROPIC_API_KEY` is removed from the structured client's child process
environment, so a key left in the shell cannot silently move these calls
from the login to per-token API billing. An explicit opt-in setting keeps
it; task 169 names that setting `JOBAPPLY_CLAUDE_ALLOW_API_KEY`. At the
time of this ADR nothing in `backend/app` mentions `ANTHROPIC_API_KEY`, and
the tailoring worker passes the parent environment through unchanged. This
ADR does not change the tailoring worker.

### Fallbacks

Every structured task keeps a deterministic result where one exists, and
falls back to it when the Claude call fails:

- Preflight (task 170) falls back to the existing deterministic extractor
  for each artifact separately, so one invalid artifact does not discard
  the others.
- Email classification (task 191) keeps the rule classifier's result when
  the Claude pass fails or is off.
- Job fit scoring (task 177) has no deterministic equivalent. When the
  call fails, the endpoint returns an error and stores nothing; it does not
  store a partial or estimated score.

A fallback goes to the deterministic result, never to a different model
provider (ADR-009), and the stored record states which path produced it.

### Local LLM subsystem is frozen

The local LLM subsystem is not deleted. It is frozen as follows:

- It keeps working for anyone who has an endpoint.
- It gets no new features.
- It stays off by default; the master switch and per-task toggles keep
  their current semantics.
- It leaves primary navigation. The Local LLM monitor is in primary
  navigation today (`frontend/src/layout/Layout.tsx`, route
  `/admin/local-llm`); task 179 moves it to a legacy group and keeps the
  route.

### Data that leaves the machine

Structured tasks send data to Anthropic through the CLI. Per task:

- Preflight (task 170): the job description and the names of the staged
  evidence files.
- Job fit scoring (tasks 177, 203): the job description, the candidate
  profile, the skills inventory, the optional
  `candidate_context/dealbreakers.md`, and the text of one master resume.
  The resume text is sent as it is, including the name, email address,
  phone number and links in its header, as resume tailoring already does;
  nothing is stripped. Files that are empty or only a heading and `TODO`
  lines are not sent.
- Email classification (task 191): the sender domain, subject and snippet.
  Never the message body or attachments.

Email classification by Claude is opt-in, through a setting that defaults
to off (task 191 names it `gmail_claude_classification`). With it off, email
content is only processed by the in-process rule classifier. Even when it is on,
Claude sees only emails the rule classifier could not decide.

The tailoring worker's inputs are unchanged and are governed by ADR-002 and
ADR-009.

## Rationale

The CLI is already the sanctioned model boundary. ADR-009 accepts CLI
workers and rejects direct HTTP calls; using the same CLI for structured
tasks adds no new credential, network client or billing path to the
backend. Authenticating through the operator's login keeps the stored token
inside the CLI, so a bug or log line in the backend cannot leak it.

Print mode with a JSON schema and no tools fits the task shape: one input,
one bounded object out, nothing to read or write. Removing the tools
shrinks the worker boundary from ADR-002 to its minimum, and an empty
working directory means a prompt-injected job description or email has
nothing to read and nowhere to write. Python-side validation keeps the
backend, not the model, as the authority on what is accepted.

Dropping `ANTHROPIC_API_KEY` by default addresses a failure that is easy to
miss: with a key in the environment the CLI can bill the API instead of
the login with no visible change. An opt-in keeps that possible for
someone who wants it, but not by accident.

Preflight and email classification already have a deterministic result,
so a failed model call costs quality, not availability. Fit scoring has
none, and an invented fallback score would look authoritative while being
arbitrary, so failing visibly is safer than approximating.

Freezing instead of deleting avoids churn in tested code and still
serves anyone with a local endpoint, while removing a feature the primary
operator cannot use from the main navigation.

Listing the data per task makes the privacy cost of each feature explicit,
and the email opt-in keeps message content off the machine unless the
operator chooses it.

## Consequences

- Task 169 adds the structured client, including the child-environment
  rule and the Python-side schema validation.
- Task 170 adds a preflight provider setting (`claude_code`, `local` or
  `deterministic`) and keeps the per-artifact fallback.
- Task 177 adds job fit scoring that fails visibly with no stored result.
- Task 203 adds the master resume as a fit scoring input, so resume text,
  including contact details, now leaves the machine for fit scoring. It also
  stops placeholder candidate files from being scored against.
- Task 179 adds the preflight provider setting to the Settings page and
  moves the Local LLM monitor and settings to a legacy group.
- Task 191 adds the opt-in Claude second pass for emails.
- Structured calls run under the operator's Claude Code subscription limits
  and may fail when the CLI is missing, logged out, rate limited or slow.
  Each failure kind needs a distinct error so the UI can say which.
- Job descriptions, the candidate profile and (when opted in) email
  snippets are visible to Anthropic. Operators who do not accept that keep
  the deterministic path.
- The local LLM code and tests remain and still need maintenance, but no
  new work targets them.
- The tailoring worker is unchanged. In particular `ANTHROPIC_API_KEY` is
  not yet removed from its environment.

## Alternatives Considered

- **Call the Anthropic HTTP API directly.** Rejected. ADR-009 excludes
  direct API calls from the backend, and it would mean the backend holds
  credentials and handles billing and retries itself.
- **Read the Claude Code login token and use it against the API.**
  Rejected. It copies a credential the CLI is meant to keep, and it is the
  behaviour the authentication rule forbids.
- **Use `--bare`.** Rejected. It does not read the Claude Code login, so
  it would force an API key.
- **Pass the environment through unchanged.** Rejected. A stray
  `ANTHROPIC_API_KEY` would silently change how these calls are billed.
- **Keep the local LLM as the primary path for these tasks.** Rejected.
  The operator has no endpoint, so the path would always fall back.
- **Delete the local LLM subsystem.** Rejected for now. It works for
  anyone with an endpoint; removal can be decided separately.
- **Add a rough deterministic score for fit scoring.** Rejected. An
  arbitrary fallback score would be indistinguishable from a real one.
- **Run Claude email classification by default.** Rejected. It sends
  message content off the machine, so it requires an explicit opt-in.

## Notes

- Bounded by ADR-002 (Claude Code Worker Boundary) and ADR-009 (LLM
  Provider Selection). ADR-004 (Evidence-Constrained Resume Tailoring)
  continues to govern tailoring output; structured tasks do not produce
  resume text.
- `docs/llm_providers.md` describes the two surfaces as they stand today.
  It is updated by the tasks that implement this ADR, not by this one.
- The per-task data lists above are the intended full set. A task that
  sends additional input needs this ADR amended.
