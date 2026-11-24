"""Claude Code CLI client for schema-validated JSON tasks.

:func:`run_structured` asks the operator's Claude Code login for one JSON
object that matches a JSON Schema and returns a :class:`StructuredResult`.
The call is a single ``claude --print`` process with no tools, the isolation
flags from :mod:`app.llm_providers`, an empty temporary working directory and
the prompt on stdin. The returned object is validated against the schema in
Python as well, so the backend, not the CLI, decides what is accepted.

The function never raises: every failure comes back as ``ok=False`` with one
of the ``ERROR_*`` kinds.

The worker module is not imported here: it imports :mod:`app.preflight`, and
preflight is a caller of this module.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Optional

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, best_match

from .llm_providers import (
    CLAUDE_CODE_PROVIDER_ID,
    ClaudeIsolation,
    claude_isolation_args,
    get_provider,
    resolve_binary,
)

logger = logging.getLogger(__name__)

STRUCTURED_MODEL_ENV = "JOBAPPLY_CLAUDE_STRUCTURED_MODEL"
ALLOW_API_KEY_ENV = "JOBAPPLY_CLAUDE_ALLOW_API_KEY"
DRY_RUN_ENV = "JOBAPPLY_CLAUDE_DRY_RUN"

API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"

# A CLI model alias, resolved by the CLI itself; never a dated model id.
DEFAULT_STRUCTURED_MODEL = "haiku"

DEFAULT_TIMEOUT_SECONDS = 120

# Seconds between SIGTERM and SIGKILL when a call times out.
KILL_GRACE_SECONDS = 5.0

ERROR_BINARY_MISSING = "binary_missing"
ERROR_TIMEOUT = "timeout"
ERROR_NOT_LOGGED_IN = "not_logged_in"
ERROR_NONZERO_EXIT = "nonzero_exit"
ERROR_INVALID_JSON = "invalid_json"
ERROR_SCHEMA_INVALID = "schema_invalid"

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_STDERR_TAIL_CHARS = 500
_ERROR_DETAIL_CHARS = 300
_LOGIN_FAILURE_RE = re.compile(
    r"not logged in|please run /login|run /login|invalid api key",
    re.IGNORECASE,
)


@dataclass
class StructuredResult:
    """Outcome of one structured call.

    ``data`` is set only when ``ok`` is true. ``error_kind`` is one of the
    ``ERROR_*`` constants when ``ok`` is false and ``None`` otherwise.
    ``usage`` is the token usage the CLI reported, or ``None``.
    """

    ok: bool
    task: str
    data: Optional[dict] = None
    error: Optional[str] = None
    error_kind: Optional[str] = None
    duration_ms: int = 0
    model: Optional[str] = None
    usage: Optional[dict] = None
    cost_usd: Optional[float] = None


def _truthy_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUTHY


def is_dry_run() -> bool:
    """True when ``JOBAPPLY_CLAUDE_DRY_RUN`` is set to a truthy value."""
    return _truthy_env(DRY_RUN_ENV)


def _validation_error(schema: Any, data: Any) -> Optional[str]:
    """Return the first schema violation as text, or ``None`` when valid."""
    error = best_match(Draft202012Validator(schema).iter_errors(data))
    if error is None:
        return None
    where = "/".join(str(part) for part in error.absolute_path) or "<root>"
    return f"{where}: {error.message[:_ERROR_DETAIL_CHARS]}"


def _schema_problem(schema: Any) -> Optional[str]:
    """Return why ``schema`` is not a usable JSON Schema object, or ``None``."""
    if not isinstance(schema, dict):
        return "schema must be a JSON object"
    try:
        Draft202012Validator.check_schema(schema)
        json.dumps(schema)
    except SchemaError as exc:
        return f"invalid schema: {exc.message[:_ERROR_DETAIL_CHARS]}"
    except (TypeError, ValueError) as exc:
        return f"schema is not JSON serialisable: {exc}"
    return None


def _build_argv(binary: str, schema: dict, model: str) -> list[str]:
    isolation = ClaudeIsolation(enabled=True, model=None, mcp_config=None)
    isolation_args = claude_isolation_args(isolation)
    # ``claude_isolation_args`` grants the tailoring tool list; structured
    # calls get no tools at all.
    isolation_args[isolation_args.index("--tools") + 1] = ""
    return [
        binary,
        "--print",
        "--output-format",
        "json",
        "--no-session-persistence",
        *isolation_args,
        "--model",
        model,
        "--json-schema",
        json.dumps(schema),
    ]


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    if not _truthy_env(ALLOW_API_KEY_ENV):
        env.pop(API_KEY_ENV_VAR, None)
    return env


def _popen_group_kwargs() -> dict:
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}


def _signal_group(process: "subprocess.Popen", sig_name: str) -> None:
    if os.name == "posix":
        try:
            os.killpg(process.pid, getattr(signal, sig_name))
        except (ProcessLookupError, PermissionError):
            pass
        return
    try:
        if sig_name == "SIGTERM":
            process.terminate()
        else:
            process.kill()
    except OSError:
        pass


def _kill_and_reap(process: "subprocess.Popen") -> None:
    """Stop the child and everything it spawned, then reap it."""
    _signal_group(process, "SIGTERM")
    try:
        process.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    # Also covers grandchildren that outlived the CLI or ignored SIGTERM.
    _signal_group(process, "SIGKILL")
    try:
        process.communicate(timeout=KILL_GRACE_SECONDS)
    except Exception:  # noqa: BLE001 - best effort reap
        pass


def _decode(raw: Optional[bytes]) -> str:
    return (raw or b"").decode("utf-8", errors="replace")


def _first_model(envelope: dict, fallback: str) -> str:
    usage = envelope.get("modelUsage")
    if isinstance(usage, dict) and usage:
        return str(next(iter(usage)))
    return fallback


def _classify(
    task: str,
    model: str,
    returncode: int,
    stdout: str,
    stderr: str,
    schema: dict,
) -> StructuredResult:
    envelope: Optional[dict] = None
    try:
        parsed = json.loads(stdout) if stdout.strip() else None
        if isinstance(parsed, dict):
            envelope = parsed
    except ValueError:
        envelope = None

    result_text = ""
    if envelope is not None and isinstance(envelope.get("result"), str):
        result_text = envelope["result"]
    failed = returncode != 0 or (envelope is not None and bool(envelope.get("is_error")))

    if failed:
        haystack = "\n".join((stderr, result_text, "" if envelope else stdout))
        if _LOGIN_FAILURE_RE.search(haystack):
            return StructuredResult(
                ok=False,
                task=task,
                error="Claude Code is not logged in; run `claude` and sign in",
                error_kind=ERROR_NOT_LOGGED_IN,
                model=model,
            )
        detail = stderr.strip()[-_STDERR_TAIL_CHARS:] or result_text.strip()[
            -_STDERR_TAIL_CHARS:
        ]
        message = f"claude exited with exit {returncode}"
        if detail:
            message = f"{message}: {detail}"
        return StructuredResult(
            ok=False, task=task, error=message, error_kind=ERROR_NONZERO_EXIT, model=model
        )

    if envelope is None:
        return StructuredResult(
            ok=False,
            task=task,
            error="claude stdout was not a JSON object",
            error_kind=ERROR_INVALID_JSON,
            model=model,
        )

    reported_model = _first_model(envelope, model)
    usage = envelope.get("usage") if isinstance(envelope.get("usage"), dict) else None
    cost = envelope.get("total_cost_usd")
    cost_usd = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None

    data = envelope.get("structured_output")
    if not isinstance(data, dict):
        data = None
    if data is None:
        return StructuredResult(
            ok=False,
            task=task,
            error="claude returned no JSON object",
            error_kind=ERROR_INVALID_JSON,
            model=reported_model,
            usage=usage,
            cost_usd=cost_usd,
        )

    problem = _validation_error(schema, data)
    if problem is not None:
        return StructuredResult(
            ok=False,
            task=task,
            error=f"result does not match the schema: {problem}",
            error_kind=ERROR_SCHEMA_INVALID,
            model=reported_model,
            usage=usage,
            cost_usd=cost_usd,
        )
    return StructuredResult(
        ok=True,
        task=task,
        data=data,
        model=reported_model,
        usage=usage,
        cost_usd=cost_usd,
    )


def _run(
    task: str,
    prompt: str,
    schema: dict,
    model: str,
    timeout: float,
) -> StructuredResult:
    binary = resolve_binary(get_provider(CLAUDE_CODE_PROVIDER_ID))
    argv = _build_argv(binary, schema, model)
    with tempfile.TemporaryDirectory(prefix="jobapply-claude-structured-") as cwd:
        try:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=_child_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **_popen_group_kwargs(),
            )
        except (FileNotFoundError, PermissionError) as exc:
            return StructuredResult(
                ok=False,
                task=task,
                error=f"claude binary not found or not executable: {binary} ({exc})",
                error_kind=ERROR_BINARY_MISSING,
                model=model,
            )
        try:
            stdout, stderr = process.communicate(
                input=prompt.encode("utf-8"), timeout=timeout
            )
        except subprocess.TimeoutExpired:
            _kill_and_reap(process)
            return StructuredResult(
                ok=False,
                task=task,
                error=f"claude did not finish within {timeout:g}s",
                error_kind=ERROR_TIMEOUT,
                model=model,
            )
        except BaseException:
            _kill_and_reap(process)
            raise
    return _classify(
        task, model, process.returncode, _decode(stdout), _decode(stderr), schema
    )


def _log(result: StructuredResult) -> None:
    logger.info(
        "claude structured task=%s model=%s duration_ms=%d ok=%s error_kind=%s",
        result.task,
        result.model,
        result.duration_ms,
        result.ok,
        result.error_kind,
    )


def run_structured(
    task: str,
    prompt: str,
    schema: dict,
    *,
    model: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    dry_run_stub: Optional[dict] = None,
) -> StructuredResult:
    """Ask Claude Code for a JSON object matching ``schema``.

    ``task`` labels the call in logs and the result. ``prompt`` goes to the
    CLI on stdin only. ``model`` overrides ``JOBAPPLY_CLAUDE_STRUCTURED_MODEL``,
    which overrides :data:`DEFAULT_STRUCTURED_MODEL`.

    When ``JOBAPPLY_CLAUDE_DRY_RUN`` is truthy no process is started and
    ``dry_run_stub`` is returned after the same schema validation; with no
    stub the call fails. Never raises.
    """
    started = time.monotonic()
    chosen_model = DEFAULT_STRUCTURED_MODEL
    try:
        model_problem = None
        if model is None or isinstance(model, str):
            chosen_model = (
                (model or "").strip()
                or os.environ.get(STRUCTURED_MODEL_ENV, "").strip()
                or DEFAULT_STRUCTURED_MODEL
            )
        else:
            model_problem = "model must be a string"
        problem = _schema_problem(schema)
        if model_problem is not None:
            result = StructuredResult(
                ok=False,
                task=task,
                error=model_problem,
                error_kind=ERROR_NONZERO_EXIT,
                model=chosen_model,
            )
        elif problem is not None:
            result = StructuredResult(
                ok=False,
                task=task,
                error=problem,
                error_kind=ERROR_SCHEMA_INVALID,
                model=chosen_model,
            )
        elif is_dry_run():
            if dry_run_stub is None:
                result = StructuredResult(
                    ok=False,
                    task=task,
                    error=f"dry run is on ({DRY_RUN_ENV}) and no stub was supplied",
                    error_kind=ERROR_NONZERO_EXIT,
                    model=chosen_model,
                )
            else:
                stub_problem = (
                    _validation_error(schema, dry_run_stub)
                    if isinstance(dry_run_stub, dict)
                    else "stub must be a JSON object"
                )
                if stub_problem is None:
                    result = StructuredResult(
                        ok=True,
                        task=task,
                        data=copy.deepcopy(dry_run_stub),
                        model=chosen_model,
                    )
                else:
                    result = StructuredResult(
                        ok=False,
                        task=task,
                        error=f"dry run stub does not match the schema: {stub_problem}",
                        error_kind=ERROR_SCHEMA_INVALID,
                        model=chosen_model,
                    )
        else:
            result = _run(task, prompt, schema, chosen_model, timeout)
    except Exception as exc:  # noqa: BLE001 - this function never raises
        # The traceback names the code path; the prompt and data stay out.
        logger.exception("claude structured task=%s failed unexpectedly", task)
        result = StructuredResult(
            ok=False,
            task=task,
            error=f"internal error: {exc}",
            error_kind=ERROR_NONZERO_EXIT,
            model=chosen_model,
        )
    result.duration_ms = int((time.monotonic() - started) * 1000)
    _log(result)
    return result
