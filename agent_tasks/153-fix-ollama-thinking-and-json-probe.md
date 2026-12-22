# Task 153: Fix Ollama thinking mode and add JSON API probe diagnostics

## Status

ready

## Goal

Make Ollama local LLM behavior predictable for structured JSON preflight tasks.

The app currently detects that the model is emitting thinking, but the user needs a clearer control and proof path:

- whether JobApplicator sent top-level `think: false`
- whether Ollama returned `message.content`
- whether Ollama returned `message.thinking`
- whether `message.content` parsed as valid JSON
- whether output failed because the model spent all `num_predict` budget on thinking
- whether the request completed at the transport level but failed the task schema

This task adds an explicit Ollama thinking-mode contract, a raw JSON API probe, and better output templates/diagnostic labels.

## Context

Manual testing against Ollama `/api/chat` showed the important behavior.

### Working request

Top-level `think: false` works:

```bash
curl http://100.104.129.123:11434/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3.5:9b",
    "messages": [
      {
        "role": "user",
        "content": "Return only this JSON: {\"ok\": true}"
      }
    ],
    "stream": false,
    "think": false,
    "options": {
      "num_ctx": 16000,
      "num_predict": 128,
      "temperature": 0
    }
  }'
```

Observed output:

```json
{
  "model": "qwen3.5:9b",
  "message": {
    "role": "assistant",
    "content": "{\"ok\": true}"
  },
  "done": true,
  "done_reason": "stop",
  "prompt_eval_count": 22,
  "eval_count": 6
}
```

This is fast and usable for structured JSON extraction.

### Broken request

Putting `think: false` inside `options` does not work:

```bash
curl http://100.104.129.123:11434/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3.5:9b",
    "messages": [
      {
        "role": "user",
        "content": "Return only this JSON: {\"ok\": true}"
      }
    ],
    "stream": false,
    "options": {
      "num_ctx": 16000,
      "num_predict": 128,
      "temperature": 0,
      "think": false
    }
  }'
```

Observed output:

```json
{
  "message": {
    "role": "assistant",
    "content": "",
    "thinking": "Thinking Process: ..."
  },
  "done": true,
  "done_reason": "length",
  "eval_count": 128
}
```

This means the model spent the full output budget on thinking and produced no usable content.

### Larger `num_predict` workaround

Increasing `num_predict` can eventually produce content:

```bash
curl http://100.104.129.123:11434/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3.5:9b",
    "messages": [
      {
        "role": "user",
        "content": "Return only this JSON: {\"ok\": true}"
      }
    ],
    "stream": false,
    "options": {
      "num_ctx": 16000,
      "num_predict": 1000,
      "temperature": 0
    }
  }'
```

Observed behavior:

```text
content returned eventually
thinking also emitted
much slower than top-level think:false
```

This should not be the default for preflight JSON tasks. It is slower and less predictable.

## Required behavior

### 1. Default structured JSON mode must disable thinking

For Ollama-native structured local LLM calls, send top-level:

```json
"think": false
```

This must be a sibling of `model`, `messages`, `stream`, and `options`.

Correct payload shape:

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
    "num_predict": 384,
    "temperature": 0
  }
}
```

Incorrect payload shape:

```json
{
  "options": {
    "think": false
  }
}
```

The incorrect shape must not be used.

### 2. Add reasoning mode setting

Add a local LLM setting:

```text
Reasoning mode
```

Allowed values:

```text
off
allowed
```

Default:

```text
off
```

Behavior:

```text
off:
  send top-level think:false for Ollama-native structured JSON tasks
  use bounded num_predict
  require message.content
  reject thinking-only output

allowed:
  do not send think:false, or send think:true only if explicitly supported
  increase num_predict and timeout per task
  still require final message.content
  reject thinking-only output
```

Do not call this setting `hide thinking`, because hiding and disabling are different.

Helper text:

```text
For Ollama-native requests, Reasoning off sends top-level `think: false`.
This is different from the Ollama CLI `--hidethinking` flag.
`--hidethinking` hides thinking in the CLI; it does not automatically apply to HTTP API calls.
```

### 3. Per-task generation defaults

Use these defaults for structured preflight when reasoning mode is off:

```text
job_summary:
  num_predict: 512
  temperature: 0

ats_keywords:
  num_predict: 384
  temperature: 0

role_requirements:
  num_predict: 768
  temperature: 0

evidence_gap_plan:
  num_predict: 1024
  temperature: 0
```

When reasoning mode is allowed, use larger but capped budgets:

```text
job_summary:
  num_predict: 1536

ats_keywords:
  num_predict: 1536

role_requirements:
  num_predict: 2048

evidence_gap_plan:
  num_predict: 3072
```

Do not set `num_predict` to an unlimited or maximum server value automatically.

### 4. Add raw JSON API probe

Add a diagnostics action in Local LLM settings or Local LLM Monitor:

```text
Run JSON API probe
```

The probe should use the currently configured provider, endpoint, model, context, reasoning mode, and generation options.

Default probe request for Ollama-native reasoning off:

```bash
curl http://100.104.129.123:11434/api/chat \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen3.5:9b",
    "messages": [
      {
        "role": "user",
        "content": "Return only this JSON: {\"ok\": true}"
      }
    ],
    "stream": false,
    "think": false,
    "options": {
      "num_ctx": 16000,
      "num_predict": 128,
      "temperature": 0
    }
  }'
```

The diagnostics UI should show a safe sanitized version of the request.

### 5. JSON probe output template

The UI should display the probe result in this format:

```text
JSON API probe

Request
Provider              Ollama
Endpoint              100.104.129.123:11434 /api/chat
Model                 qwen3.5:9b
Stream                false
Top-level think       false
num_ctx               16000
num_predict           128
temperature           0

HTTP
Status                200 OK
Reached server        yes
Completed             yes
Done reason           stop
Total duration        0.48s

Response fields
message.thinking      absent
message.content       present
content length        12 chars
content JSON valid    yes

Parsed content
{
  "ok": true
}

Metrics
prompt_eval_count     22
eval_count            6
prompt_eval_duration  0.10s
eval_duration         0.26s

Conclusion
This model can return valid JSON over the Ollama HTTP API with top-level think:false.
```

For thinking-only failure:

```text
JSON API probe

Request
Provider              Ollama
Endpoint              100.104.129.123:11434 /api/chat
Model                 qwen3.5:9b
Stream                false
Top-level think       not sent
num_ctx               16000
num_predict           128
temperature           0

HTTP
Status                200 OK
Reached server        yes
Completed             yes
Done reason           length
Total duration        6.43s

Response fields
message.thinking      present
message.content       empty
content length        0 chars
content JSON valid    no

Metrics
prompt_eval_count     20
eval_count            128

Conclusion
The model spent the full output budget on thinking and produced no content.
Use Reasoning mode: off, which sends top-level think:false, or increase num_predict for reasoning mode.
```

For schema failure:

```text
JSON API probe

Response fields
message.thinking      absent
message.content       present
content JSON valid    yes
schema valid          no

Schema error
missing required field: source

Conclusion
The model returned parseable JSON, but it did not match the task schema.
```

### 6. Add copyable curl command

The probe UI should include:

```text
Copy curl command
```

The copied command must be sanitized:

- no API keys
- no authorization headers
- no resume/job content
- safe tiny JSON probe only

### 7. Improve diagnostic statuses

Do not label a local LLM task as `succeeded` just because the HTTP request completed.

Separate transport status from task status.

Use fields like:

```json
{
  "transport_status": "completed",
  "output_status": "invalid",
  "task_status": "fallback"
}
```

Allowed transport statuses:

```text
not_started
connected
streaming
completed
timeout
failed
```

Allowed output statuses:

```text
not_started
thinking_only
content_empty
content_invalid_json
content_schema_invalid
content_valid
```

Allowed task statuses:

```text
running
succeeded
fallback
failed
skipped
aborted
```

A request can be:

```text
transport_status: completed
output_status: thinking_only
task_status: fallback
```

This must not be shown as simply `succeeded`.

### 8. Reject thinking-only output

For structured JSON tasks:

- parse only `message.content`
- ignore `message.thinking`
- do not treat thinking as usable output
- reject empty content
- reject invalid JSON
- reject JSON that fails the task schema
- fallback if allowed

If reasoning mode is allowed and thinking is emitted, the task can still succeed only if final `message.content` is valid.

### 9. Add retry on schema failure

For local LLM outputs where `message.content` is present but schema validation fails, add one optional repair retry.

The retry prompt should include:

```text
Your previous response was invalid for this schema.

Validation error:
<short validation error>

Return corrected JSON only.
Do not include markdown.
Do not include prose.
```

For Ollama-native reasoning-off mode, the retry must also send top-level:

```json
"think": false
```

Do not retry thinking-only output more than once. Use fallback after one failed repair.

### 10. Update Local LLM Monitor

The monitor should show:

```text
Thinking control
  top-level think:false sent

Thinking detected
  no

Content detected
  yes

Transport status
  completed

Output status
  content_valid

Task status
  succeeded
```

For failure:

```text
Thinking control
  not sent

Thinking detected
  yes

Content detected
  no

Transport status
  completed

Output status
  thinking_only

Task status
  fallback
```

The event timeline should not repeat `thinking stream started` for every chunk. Emit that event only once per request.

## Backend requirements

- Add local LLM reasoning mode setting.
- Default reasoning mode to `off` for structured JSON preflight.
- For Ollama-native provider, send top-level `think:false` when reasoning mode is off.
- Never put `think:false` under `options`.
- Keep `num_ctx`, `num_predict`, and `temperature` under `options`.
- Add JSON API probe endpoint.
- Return sanitized probe request and summarized probe response.
- Add copyable sanitized curl command in the probe response.
- Separate transport status, output status, and task status in diagnostics.
- Reject thinking-only output for structured JSON tasks.
- Add one schema-repair retry for content that is JSON but schema-invalid.
- Do not store raw thinking by default.
- Do not expose API keys or authorization headers.

## Frontend requirements

- Add `Reasoning mode` control to Local LLM settings.
- Add helper text explaining top-level `think:false` vs CLI `--hidethinking`.
- Add `Run JSON API probe` button.
- Show the probe output using the template above.
- Add copyable sanitized curl command.
- Update Local LLM Monitor labels:
  - Transport status
  - Output status
  - Task status
  - Thinking control
- Stop showing repeated `thinking stream started` events.
- Make thinking-only failures clear but not huge.
- Keep application run page compact.

## Tests

Add backend tests for:

- Ollama structured request includes top-level `think:false` when reasoning mode is off.
- Ollama structured request does not include `options.think`.
- Reasoning mode allowed does not send top-level `think:false`.
- Per-task `num_predict` defaults are applied.
- JSON API probe returns sanitized request metadata.
- JSON API probe detects `message.thinking`.
- JSON API probe detects empty `message.content`.
- JSON API probe validates JSON content.
- Thinking-only output becomes `output_status=thinking_only` and `task_status=fallback`.
- HTTP completion with invalid output is not labeled task success.
- Schema-invalid JSON triggers one repair retry.
- Repair retry also sends top-level `think:false`.
- API keys are not exposed.

Add frontend tests for:

- Reasoning mode control renders.
- Helper text explains `think:false` and `--hidethinking`.
- JSON API probe result renders request, response fields, metrics, and conclusion.
- Copy curl command is available.
- Monitor displays transport/output/task statuses separately.
- Repeated thinking-start events are not rendered as duplicates.
- Thinking-only output shows fallback clearly.

## Acceptance criteria

- Ollama-native structured JSON calls send top-level `think:false` by default.
- `think:false` is not sent under `options`.
- User can run a safe JSON API probe from the UI.
- Probe output shows whether thinking/content were present.
- Probe output shows whether content is valid JSON.
- Probe output includes a copyable sanitized curl command.
- Thinking-only output is never treated as successful structured output.
- Diagnostic statuses distinguish HTTP completion from task success.
- Local LLM monitor no longer repeats `thinking stream started` per chunk.
- Reasoning mode can be allowed explicitly, with larger capped `num_predict`.
- Existing deterministic fallback behavior continues to work.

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
JobApplicator context budget: 16000
Ollama num_ctx: 16000
Reasoning mode: off
```

Run JSON API probe.

Expected request includes:

```json
"think": false
```

Expected request does not include:

```json
"options": {
  "think": false
}
```

Expected output:

```text
message.thinking      absent
message.content       present
content JSON valid    yes
```

Then set:

```text
Reasoning mode: allowed
num_predict: 128
```

Run probe again.

Expected output may show:

```text
message.thinking      present
message.content       empty
done_reason           length
output_status         thinking_only
task_status           fallback
```

This must be explained clearly.

## Out of scope

- Do not package the app as a single local web app.
- Do not add public internet deployment.
- Do not route full resume tailoring to local LLM by default.
- Do not expose raw prompts, API keys, or raw thinking by default.
- Do not change Gmail.
- Do not change browser extension capture.
