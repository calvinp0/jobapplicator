"""Tests for the schema-validated Claude CLI client.

Every test runs against a fake binary and synthetic data. An autouse fixture
points the binary override at a path that does not exist so a test that
forgets to install a fake can never reach the real CLI.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Optional

import pytest

from app import claude_structured
from app.claude_structured import (
    DEFAULT_STRUCTURED_MODEL,
    ERROR_BINARY_MISSING,
    ERROR_INVALID_JSON,
    ERROR_NONZERO_EXIT,
    ERROR_NOT_LOGGED_IN,
    ERROR_SCHEMA_INVALID,
    ERROR_TIMEOUT,
    StructuredResult,
    run_structured,
)

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "integer"}},
    "required": ["answer"],
    "additionalProperties": False,
}

SENTINEL_PROMPT = "SENTINEL-PROMPT-7f3a Reply with an object.\nSecond line éè."

_ENV_TO_CLEAR = (
    "JOBAPPLY_CLAUDE_DRY_RUN",
    "JOBAPPLY_CLAUDE_STRUCTURED_MODEL",
    "JOBAPPLY_CLAUDE_ALLOW_API_KEY",
    "JOBAPPLY_CLAUDE_MODEL",
    "JOBAPPLY_CLAUDE_MCP_CONFIG",
    "JOBAPPLY_CLAUDE_ISOLATED",
    "ANTHROPIC_API_KEY",
)


@pytest.fixture(autouse=True)
def _no_real_cli(tmp_path, monkeypatch):
    for name in _ENV_TO_CLEAR:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(tmp_path / "no-such-claude"))


def _envelope(structured: object = None, **overrides) -> dict:
    env = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "duration_ms": 1234,
        "num_turns": 2,
        "result": json.dumps(structured) if structured is not None else "",
        "structured_output": structured,
        "session_id": "synthetic-session",
        "total_cost_usd": 0.0001,
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "modelUsage": {"claude-synthetic-1": {"inputTokens": 10, "outputTokens": 5}},
    }
    env.update(overrides)
    if structured is None:
        env.pop("structured_output")
    return env


def _write_fake_binary(
    tmp_path: Path,
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int = 0,
    sleep_with_grandchild: bool = False,
    crash: bool = False,
) -> tuple[Path, Path]:
    """Write a script that imitates ``claude`` and records how it was run.

    Returns ``(binary, record_path)``. The record is a JSON object with the
    argv, cwd, cwd listing, stdin, process group id and environment.
    """
    binary = tmp_path / "fake_claude"
    record = tmp_path / "record.json"
    grandchild_pid = tmp_path / "grandchild.pid"
    body = textwrap.dedent(
        f"""\
        #!{sys.executable}
        import json, os, subprocess, sys, time
        from pathlib import Path

        stdin_text = sys.stdin.buffer.read().decode("utf-8")
        Path({str(record)!r}).write_text(json.dumps({{
            "argv": sys.argv[1:],
            "cwd": os.getcwd(),
            "listing": sorted(os.listdir(os.getcwd())),
            "stdin": stdin_text,
            "pgid": os.getpgid(0),
            "env": dict(os.environ),
        }}))
        if {crash!r}:
            raise RuntimeError("synthetic crash")
        if {sleep_with_grandchild!r}:
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            Path({str(grandchild_pid)!r}).write_text(str(child.pid))
            time.sleep(60)
        sys.stdout.write({stdout!r})
        sys.stderr.write({stderr!r})
        sys.exit({exit_code!r})
        """
    )
    binary.write_text(body)
    binary.chmod(0o755)
    return binary, record


def _install(tmp_path, monkeypatch, **kwargs) -> Path:
    binary, record = _write_fake_binary(tmp_path, **kwargs)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))
    return record


def _read(record: Path) -> dict:
    return json.loads(record.read_text())


def _arg_after(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1]


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_dead(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def test_success_returns_validated_data(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4})))

    result = run_structured("unit", SENTINEL_PROMPT, SCHEMA)

    assert isinstance(result, StructuredResult)
    assert result.ok is True
    assert result.task == "unit"
    assert result.data == {"answer": 4}
    assert result.error is None
    assert result.error_kind is None
    assert result.duration_ms >= 0
    assert result.usage == {"input_tokens": 10, "output_tokens": 5}
    assert result.model == "claude-synthetic-1"


def test_prompt_sent_on_stdin_not_argv(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    run_structured("unit", SENTINEL_PROMPT, SCHEMA)

    rec = _read(record)
    assert rec["stdin"] == SENTINEL_PROMPT
    assert not any("SENTINEL-PROMPT" in token for token in rec["argv"])
    assert not any("Second line" in token for token in rec["argv"])


def test_argv_has_no_tools_and_isolation_flags(tmp_path, monkeypatch):
    # The tailoring settings must not leak into structured calls.
    monkeypatch.setenv("JOBAPPLY_CLAUDE_MCP_CONFIG", "/tmp/should-not-appear.json")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_MODEL", "tailoring-model")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_ISOLATED", "0")
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    run_structured("unit", "p", SCHEMA)

    argv = _read(record)["argv"]
    assert "--print" in argv or "-p" in argv
    assert _arg_after(argv, "--output-format") == "json"
    assert _arg_after(argv, "--tools") == ""
    assert _arg_after(argv, "--setting-sources") == ""
    assert "--strict-mcp-config" in argv
    assert "--no-session-persistence" in argv
    assert _arg_after(argv, "--json-schema") == json.dumps(SCHEMA)
    for forbidden in (
        "Read",
        "Write",
        "Edit",
        "Glob",
        "Grep",
        "--mcp-config",
        "--permission-mode",
        "--bare",
    ):
        assert not any(forbidden in token for token in argv), forbidden
    assert "tailoring-model" not in argv


def test_runs_in_empty_temp_cwd(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )
    monkeypatch.chdir(tmp_path)

    run_structured("unit", "p", SCHEMA)

    rec = _read(record)
    cwd = Path(rec["cwd"]).resolve()
    assert rec["listing"] == []
    assert cwd != tmp_path.resolve()
    assert cwd != Path(__file__).resolve().parents[2]
    assert not cwd.exists()


def test_api_key_dropped_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-fake")
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    assert run_structured("unit", "p", SCHEMA).ok is True

    env = _read(record)["env"]
    assert "ANTHROPIC_API_KEY" not in env
    # Everything else is passed through.
    assert "PATH" in env
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-test-fake"


def test_api_key_kept_when_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-fake")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_ALLOW_API_KEY", "1")
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    assert run_structured("unit", "p", SCHEMA).ok is True

    assert _read(record)["env"]["ANTHROPIC_API_KEY"] == "sk-test-fake"


def test_api_key_stays_dropped_for_other_allow_values(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-fake")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_ALLOW_API_KEY", "0")
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    run_structured("unit", "p", SCHEMA)

    assert "ANTHROPIC_API_KEY" not in _read(record)["env"]


def test_timeout_kills_process_group(tmp_path, monkeypatch):
    record = _install(tmp_path, monkeypatch, sleep_with_grandchild=True)
    grandchild_file = tmp_path / "grandchild.pid"

    started = time.monotonic()
    result = run_structured("unit", "p", SCHEMA, timeout=1.5)
    elapsed = time.monotonic() - started

    assert result.ok is False
    assert result.error_kind == ERROR_TIMEOUT
    assert result.data is None
    assert elapsed < 1.5 + claude_structured.KILL_GRACE_SECONDS + 5
    child_pgid = _read(record)["pgid"]
    assert child_pgid != os.getpgid(0)
    grandchild = int(grandchild_file.read_text())
    try:
        assert _wait_dead(grandchild)
    finally:
        if _pid_alive(grandchild):
            os.kill(grandchild, signal.SIGKILL)


def test_nonzero_exit(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stderr="synthetic boom: disk on fire", exit_code=2)

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT
    assert "exit 2" in result.error
    assert "synthetic boom: disk on fire" in result.error


def test_nonzero_exit_caps_stderr_tail(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stderr="x" * 5000 + "END-MARK", exit_code=1)

    result = run_structured("unit", "p", SCHEMA)

    assert result.error_kind == ERROR_NONZERO_EXIT
    assert result.error.endswith("END-MARK")
    assert len(result.error) < 1000


def test_error_envelope_is_nonzero_exit(tmp_path, monkeypatch):
    env = _envelope(
        None, is_error=True, subtype="error_during_execution", result="rate limited"
    )
    _install(tmp_path, monkeypatch, stdout=json.dumps(env), exit_code=1)

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT
    assert "rate limited" in result.error


@pytest.mark.parametrize("exit_code", [0, 1])
def test_not_logged_in_envelope(tmp_path, monkeypatch, exit_code):
    env = _envelope(
        None, is_error=True, result="Not logged in · Please run /login"
    )
    _install(tmp_path, monkeypatch, stdout=json.dumps(env), exit_code=exit_code)

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NOT_LOGGED_IN


def test_not_logged_in_stderr(tmp_path, monkeypatch):
    _install(
        tmp_path, monkeypatch, stderr="Error: Not logged in. Run /login.", exit_code=1
    )

    result = run_structured("unit", "p", SCHEMA)

    assert result.error_kind == ERROR_NOT_LOGGED_IN


def test_invalid_json_stdout(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout="this is not json at all")

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_INVALID_JSON


def test_empty_stdout_is_invalid_json(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout="")

    assert run_structured("unit", "p", SCHEMA).error_kind == ERROR_INVALID_JSON


def test_stdout_json_but_not_an_object(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout="[1, 2, 3]")

    assert run_structured("unit", "p", SCHEMA).error_kind == ERROR_INVALID_JSON


def test_missing_structured_output_and_prose_result(tmp_path, monkeypatch):
    env = _envelope(None, result="The answer is four.")
    _install(tmp_path, monkeypatch, stdout=json.dumps(env))

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_INVALID_JSON


def test_structured_output_not_an_object(tmp_path, monkeypatch):
    env = _envelope(None)
    env["structured_output"] = [4]
    _install(tmp_path, monkeypatch, stdout=json.dumps(env))

    assert run_structured("unit", "p", SCHEMA).error_kind == ERROR_INVALID_JSON


@pytest.mark.parametrize(
    "payload",
    [{"answer": "four"}, {}, {"answer": 4, "extra": True}],
    ids=["wrong-type", "missing-required", "additional-property"],
)
def test_schema_mismatch(tmp_path, monkeypatch, payload):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope(payload)))

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_SCHEMA_INVALID
    assert result.data is None
    assert result.error


def test_invalid_schema_argument_does_not_launch(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    result = run_structured("unit", "p", {"type": "not-a-type"})

    assert result.ok is False
    assert result.error_kind == ERROR_SCHEMA_INVALID
    assert not record.exists()


def test_non_dict_schema_does_not_launch_or_raise(tmp_path, monkeypatch):
    record = _install(tmp_path, monkeypatch, stdout="{}")

    result = run_structured("unit", "p", ["not", "a", "schema"])  # type: ignore[arg-type]

    assert result.ok is False
    assert result.error_kind == ERROR_SCHEMA_INVALID
    assert not record.exists()


def test_binary_missing():
    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_BINARY_MISSING


def test_binary_not_executable(tmp_path, monkeypatch):
    binary = tmp_path / "not_executable"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o644)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_BINARY_MISSING


def test_crashing_binary_does_not_raise(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, crash=True)

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_dry_run_returns_stub_without_spawning(tmp_path, monkeypatch, value):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", value)

    result = run_structured("unit", "p", SCHEMA, dry_run_stub={"answer": 7})

    assert result.ok is True
    assert result.data == {"answer": 7}
    assert result.error_kind is None
    assert not record.exists()


def test_dry_run_without_stub_fails_without_spawning(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT
    assert "dry run" in result.error
    assert not record.exists()


def test_dry_run_invalid_stub_is_schema_invalid(tmp_path, monkeypatch):
    record = _install(tmp_path, monkeypatch, stdout="{}")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")

    result = run_structured("unit", "p", SCHEMA, dry_run_stub={"answer": "no"})

    assert result.ok is False
    assert result.error_kind == ERROR_SCHEMA_INVALID
    assert not record.exists()


@pytest.mark.parametrize("stub", [[1], "text", 5])
def test_dry_run_non_dict_stub_is_schema_invalid(tmp_path, monkeypatch, stub):
    record = _install(tmp_path, monkeypatch, stdout="{}")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")

    result = run_structured("unit", "p", {}, dry_run_stub=stub)  # type: ignore[arg-type]

    assert result.ok is False
    assert result.error_kind == ERROR_SCHEMA_INVALID
    assert result.data is None
    assert not record.exists()


def test_dry_run_returns_a_copy_of_the_stub(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout="{}")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")
    stub = {"answer": 7, "nested": {"k": [1]}}

    result = run_structured("unit", "p", {}, dry_run_stub=stub)

    assert result.data == stub
    assert result.data is not stub
    assert result.data["nested"] is not stub["nested"]


@pytest.mark.parametrize("bad_model", [5, object(), ["haiku"]])
def test_non_string_model_does_not_launch_or_raise(tmp_path, monkeypatch, bad_model):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )

    result = run_structured("unit", "p", SCHEMA, model=bad_model)  # type: ignore[arg-type]

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT
    assert not record.exists()


def test_dry_run_off_ignores_stub(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4})))
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "0")

    result = run_structured("unit", "p", SCHEMA, dry_run_stub={"answer": 7})

    assert result.data == {"answer": 4}


def test_default_model_alias_and_overrides(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )
    monkeypatch.setenv("JOBAPPLY_CLAUDE_MODEL", "tailoring-model")

    run_structured("unit", "p", SCHEMA)
    assert _arg_after(_read(record)["argv"], "--model") == DEFAULT_STRUCTURED_MODEL
    # A CLI alias, not a dated model id.
    assert not any(ch.isdigit() for ch in DEFAULT_STRUCTURED_MODEL)

    monkeypatch.setenv("JOBAPPLY_CLAUDE_STRUCTURED_MODEL", "sonnet")
    run_structured("unit", "p", SCHEMA)
    assert _arg_after(_read(record)["argv"], "--model") == "sonnet"

    run_structured("unit", "p", SCHEMA, model="opus")
    assert _arg_after(_read(record)["argv"], "--model") == "opus"
    assert _read(record)["argv"].count("--model") == 1


def test_blank_model_env_uses_default(tmp_path, monkeypatch):
    record = _install(
        tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4}))
    )
    monkeypatch.setenv("JOBAPPLY_CLAUDE_STRUCTURED_MODEL", "  ")

    run_structured("unit", "p", SCHEMA)

    assert _arg_after(_read(record)["argv"], "--model") == DEFAULT_STRUCTURED_MODEL


def test_model_falls_back_to_requested_alias_when_not_reported(tmp_path, monkeypatch):
    env = _envelope({"answer": 4})
    env.pop("modelUsage")
    env.pop("usage")
    _install(tmp_path, monkeypatch, stdout=json.dumps(env))

    result = run_structured("unit", "p", SCHEMA, model="opus")

    assert result.ok is True
    assert result.model == "opus"
    assert result.usage is None


def test_never_raises_on_unexpected_error(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4})))

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic popen failure")

    monkeypatch.setattr(subprocess, "Popen", boom)

    result = run_structured("unit", "p", SCHEMA)

    assert result.ok is False
    assert result.error_kind == ERROR_NONZERO_EXIT
    assert "synthetic popen failure" in result.error


def test_unexpected_error_logs_traceback_without_prompt(tmp_path, monkeypatch, caplog):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4})))

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic popen failure")

    monkeypatch.setattr(subprocess, "Popen", boom)

    with caplog.at_level("DEBUG"):
        result = run_structured("unit", SENTINEL_PROMPT, SCHEMA)

    assert result.ok is False
    assert "internal error" in result.error
    records = [r for r in caplog.records if r.exc_info]
    assert records and records[0].levelname == "ERROR"
    assert "unit" in records[0].getMessage()
    assert "SENTINEL-PROMPT" not in caplog.text


def test_prompt_and_data_are_not_logged(tmp_path, monkeypatch, caplog):
    _install(tmp_path, monkeypatch, stdout=json.dumps(_envelope({"answer": 4})))

    with caplog.at_level("DEBUG"):
        run_structured("unit", SENTINEL_PROMPT, SCHEMA)

    assert "SENTINEL-PROMPT" not in caplog.text
    assert any("unit" in r.getMessage() for r in caplog.records)


def test_module_does_not_import_claude_worker():
    code = (
        "import sys; import app.claude_structured; "
        "sys.exit(1 if 'app.claude_worker' in sys.modules else 0)"
    )
    backend = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=backend,
        env={**os.environ, "PYTHONPATH": str(backend)},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
