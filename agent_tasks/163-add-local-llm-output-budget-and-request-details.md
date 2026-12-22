# Task 163: Add local LLM output budget controls and request details

## Status

ready

## Goal

Make local LLM output failures understandable and controllable.

The app currently shows local LLM failures such as:

```text
schema validation failed after repair: invalid JSON: Unterminated string starting at line 1 column 4269
```

The Local LLM Monitor shows the real cause more clearly:

```text
Thinking control    top-level think:false sent
Transport status    completed
Output status       content_schema_invalid
Content chars       4282
Content tokens      1024
Thinking detected   no
Content detected    yes
```

This strongly suggests the model output hit an internal output cap and produced truncated JSON. However, the user currently has no visible `num_predict` / max output token setting in Local LLM Settings, and individual Local LLM Monitor request IDs are not inspectable.

This task adds output budget controls, request detail drilldown, and explicit truncation diagnostics.

## Context

Recent local LLM behavior:

```text
Job summary
Ollama / qwen3.5:9b complete 9.6s

ATS keywords
Deterministic backend fallback 40.3s
schema validation failed after repair: invalid JSON: Unterminated string starting at line 1 column 1489

Role requirements
Deterministic backend fallback 79.5s
schema validation failed after repair: invalid JSON: Unterminated string starting at line 1 column 3404

Evidence gap plan
Deterministic backend fallback 106.6s
schema validation failed after repair: invalid JSON: Unterminated string starting at line 1 column 4269
```

The monitor showed:

```text
Configured budget    16000 tokens
Estimated input      928 tokens
Requested num_ctx    16000
num_predict          1024
Temperature          0
Stream               yes
Thinking control     top-level think:false sent
Transport status     completed
Output status        content_schema_invalid
Content tokens       1024
Thinking tokens      0
```

Since content tokens reached `1024`, and the JSON error was `Unterminated string`, this should be treated as likely output truncation, not merely generic schema failure.

## Required behavior

### 1. Add visible output budget controls to Local LLM Settings

Add a Local LLM Settings section:

```text
Output budget
```

Fields:

```text
Default max output tokens
Job summary max output tokens
ATS keywords max output tokens
Role requirements max output tokens
Evidence gap plan max output tokens
Repair retry max output tokens
```

These map to Ollama `options.num_predict`.

Use labels that are clearer than only `num_predict`:

```text
Max output tokens (num_predict)
```

Helper text:

```text
This limits how many tokens the local model may generate. If it is too low, JSON may be cut off. If it is too high, slow or bad requests can run much longer.
```

Recommended defaults:

```text
default:             1024
job_summary:          768
ats_keywords:        1536
role_requirements:   2048
evidence_gap_plan:   3072
repair_retry:        same as original step, or +50% capped at 4096
```

Do not set unlimited output by default.

### 2. Keep reasoning mode separate from output budget

Reasoning mode remains separate:

```text
Reasoning mode: off
```

For Ollama-native structured JSON calls with reasoning mode off, send top-level:

```json
"think": false
```

Correct request shape:

```json
{
  "model": "qwen3.5:9b",
  "messages": [
    {
      "role": "user",
      "content": "..."
    }
  ],
  "stream": true,
  "think": false,
  "options": {
    "num_ctx": 16000,
    "num_predict": 1536,
    "temperature": 0
  }
}
```

Do not put `think:false` inside `options`.

### 3. Add request detail drilldown in Local LLM Monitor

In the Recent local LLM requests table, make request IDs clickable.

Clicking a request opens a detail drawer or page.

The request detail must show:

```text
Request ID
Run ID
Step
Provider
Model
Endpoint host/path
Started
Completed
Elapsed
Transport status
Output status
Task status
Fallback used
Fallback reason
```

Request options:

```text
top-level think sent
think value
stream
num_ctx
num_predict
temperature
timeout
estimated input tokens
usable input budget
configured context budget
```

Generation metrics:

```text
prompt_eval_count
prompt_eval_duration
eval_count
eval_duration
done_reason
content chars
content approx tokens
thinking chars
thinking approx tokens
tokens/sec
time to first chunk
time to first content
```

No raw prompt, raw resume text, raw job description, API keys, or authorization headers by default.

### 4. Add request detail API route

Add a backend endpoint for request lookup using the app’s existing API prefix/style.

Example:

```text
GET /api/local-llm/diagnostics/requests/{request_id}
```

The endpoint must return sanitized request detail only.

It must not expose:

```text
API keys
authorization headers
full raw prompts
raw thinking
raw generated content by default
```

### 5. Link run trace to request detail

In application run trace, replace plain text:

```text
Open Local LLM diagnostics request 6da60b3b
```

with an actual clickable link/button.

Clicking it should open Local LLM Monitor and select/open that request.

Example route shape:

```text
/local-llm-monitor?request=6da60b3b
```

Use the actual frontend route style in this repo.

### 6. Detect output truncation explicitly

If any of these are true:

```text
done_reason == "length"
eval_count >= num_predict
content approx tokens >= num_predict
invalid JSON error is "Unterminated string" and eval_count is near num_predict
```

classify output failure as:

```text
output_truncated
```

The run trace should say:

```text
Local LLM output was truncated at num_predict=1024 before valid JSON completed. Increase max output tokens or reduce the requested output size.
```

instead of only:

```text
schema validation failed after repair: invalid JSON: Unterminated string
```

### 7. Improve fallback reasons

Use specific fallback reasons:

```text
local output truncated at num_predict=1024; deterministic fallback used
```

```text
local output parsed as JSON but failed schema validation; deterministic fallback used
```

```text
local output was not valid JSON; deterministic fallback used
```

```text
local output contained only thinking and no content; deterministic fallback used
```

### 8. Rename misleading event labels

Do not show `succeeded` for a request that completed transport but failed task output/schema.

Use:

```text
transport completed
output valid
task succeeded
task fallback
```

A request can be:

```text
transport completed
output truncated
task fallback
```

This must not appear as simply:

```text
succeeded
```

### 9. Add compact generated-output preview behind disclosure

In request detail, add:

```text
Generated content preview
```

Collapsed by default.

When opened, show:

```text
first 500 chars
last 500 chars
```

This helps diagnose truncated JSON.

Do not show full prompt by default.

### 10. Update Local LLM Monitor table

Add compact columns:

```text
Done reason
Eval / limit
Output status
Task status
```

Example:

```text
Step               Task        Output              Eval/limit       Done
ATS keywords       fallback    truncated           1024/1024        length
Role requirements  fallback    truncated           2048/2048        length
Job summary        succeeded   content_valid        312/768         stop
```

## Backend requirements

- Add output budget settings to local LLM config.
- Map output budget settings to Ollama `options.num_predict`.
- Preserve current reasoning mode behavior.
- Keep top-level `think:false` for Ollama-native structured JSON calls when reasoning mode is off.
- Add request detail endpoint.
- Store sanitized request metadata sufficient for drilldown.
- Detect truncation using `done_reason`, `eval_count`, `num_predict`, and unterminated JSON errors.
- Use `output_truncated` status where appropriate.
- Improve fallback reasons.
- Rename misleading request events.
- Do not expose secrets.

## Frontend requirements

- Add output budget controls to Local LLM Settings.
- Show helper text explaining max output tokens / `num_predict`.
- Make Recent local LLM request IDs clickable.
- Add request detail drawer/page.
- Link application run trace diagnostics links to request details.
- Show done reason and eval/limit.
- Show truncation warning.
- Show generated content preview collapsed by default.
- Do not expose raw prompts or secrets.

## Tests

Add backend tests for:

- local LLM config supports default and per-step output budgets
- Ollama payload includes `options.num_predict` from settings
- top-level `think:false` is preserved when reasoning mode is off
- `think:false` is not placed under `options`
- request detail endpoint returns matching request by ID
- request detail endpoint does not expose API keys
- request detail endpoint does not expose raw prompt by default
- `done_reason=length` becomes `output_truncated`
- `eval_count >= num_predict` becomes `output_truncated`
- invalid JSON with unterminated string and eval limit reached becomes `output_truncated`
- transport completed plus output invalid plus fallback is not labeled task success
- fallback reason for truncation is clear
- generated preview is bounded

Add frontend tests for:

- output budget controls render in Settings
- output budget helper text renders
- recent request row opens request detail
- run trace diagnostics link opens matching request
- detail view shows request options and metrics
- detail view shows done reason and eval/limit
- truncation warning appears
- event timeline does not use misleading `succeeded` for fallback cases
- generated content preview is collapsed by default
- no raw prompt/API key is displayed

## Acceptance criteria

- User can configure max output tokens / `num_predict` from Local LLM Settings.
- Per-step output budgets are sent to Ollama.
- User can click a request ID from Local LLM Monitor.
- User can click diagnostics links from a run trace.
- User can see request options, statuses, metrics, and fallback reason.
- Truncated JSON is classified as truncation, not generic schema failure.
- UI clearly distinguishes transport completion from task success.
- Monitor shows `eval_count / num_predict` and `done_reason`.
- User can tell whether to increase output budget or reduce output size.
- Sensitive data is not exposed.

## Verification

Run:

```bash
cd /home/user/code/jobapply
python -m pytest backend/tests/test_local_llm.py
python -m pytest backend/tests
cd frontend
npm run build
npm test -- --run
```

## Manual verification

Configure:

```text
Provider: Ollama
Endpoint: http://100.104.129.123:11434
Model: qwen3.5:9b
Reasoning mode: off
JobApplicator context budget: 16000
Ollama num_ctx: 16000
ATS keywords max output tokens: 256
```

Run a local LLM preflight.

Expected:

```text
Output status: output_truncated
Eval / limit: 256 / 256
Done reason: length
Task status: fallback
Fallback reason: local output truncated at num_predict=256; deterministic fallback used
```

Click the request ID.

Expected:

- request detail opens
- details show request options
- details show eval/limit and done reason
- generated preview is collapsed by default
- no API key or raw prompt is visible

Then raise:

```text
ATS keywords max output tokens: 1536
```

Run again.

Expected:

- payload uses `options.num_predict=1536`
- fewer truncation failures

## Out of scope

- Do not package the app as a single local web app.
- Do not route full resume tailoring to local LLM by default.
- Do not expose raw prompts by default.
- Do not change Gmail.
- Do not change browser extension capture.
