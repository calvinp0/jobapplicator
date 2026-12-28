from __future__ import annotations

import io
import json
import math
import os
import re
import signal
import subprocess
import threading
import time
import zipfile
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from .docx_extract import (
    EXTRACTED_FILENAME as EXTRACTED_RESUME_FILENAME,
    EXTRACTION_ERROR_FILENAME as EXTRACTION_ERROR_RESUME_FILENAME,
    ExtractionResult,
    extract_master_resume_if_present,
)
from .llm_providers import (
    CLAUDE_CODE_PROVIDER_ID,
    CLAUDE_ISOLATED_TOOLS,
    DEFAULT_PROVIDER_ID,
    ClaudeIsolation,
    LLMProvider,
    claude_isolation_from_env,
    get_provider,
    resolve_binary,
)
from .models import ClaudeRun
from .preflight import (
    DETERMINISTIC_PROVIDER as PREFLIGHT_DETERMINISTIC_PROVIDER,
    PreflightError,
    PreflightResult,
    run_preflight,
)
from . import provider_trace
from . import run_directory
from .resume_facts import apply_resume_facts, load_resume_facts
from .resume_pdf import ensure_resume_pdf, pdf_enabled
from .resume_docx_renderer import (
    RendererError,
    TAILORED_RESUME_DOCX_FILENAME,
    TAILORED_RESUME_JSON_FILENAME,
    TEMPLATE_FIDELITY_AUDIT_FILENAME as RENDERER_TEMPLATE_FIDELITY_AUDIT_FILENAME,
    load_resume_json,
    render_resume_from_run,
    validate_resume_payload,
)
from .resume_suggestions import (
    RESUME_SUGGESTIONS_FILENAME,
    SuggestionError,
    load_suggestions_json,
    validate_section_references,
    validate_suggestions_payload,
)
from .run_directory import EXPECTED_OUTPUTS
from .settings import get_preflight_provider


CLAUDE_BINARY_ENV = "JOBAPPLY_CLAUDE_BINARY"
CLAUDE_DRY_RUN_ENV = "JOBAPPLY_CLAUDE_DRY_RUN"
CLAUDE_EXTRA_ARGS_ENV = "JOBAPPLY_CLAUDE_EXTRA_ARGS"
CLAUDE_PERMISSION_MODE_ENV = "JOBAPPLY_CLAUDE_PERMISSION_MODE"
PROGRESS_HEARTBEAT_ENV = "JOBAPPLY_PROGRESS_HEARTBEAT_SECONDS"
CLAUDE_TIMEOUT_ENV = "JOBAPPLY_CLAUDE_TIMEOUT_SECONDS"

# Default permission mode for the non-interactive backend run. ``acceptEdits``
# auto-approves file writes inside the subprocess cwd (the run directory) so
# Claude can produce ``output/`` without operator approval. The write scope is
# bounded by ``cwd=<run_dir>``; Claude Code does not write outside cwd unless
# given ``--add-dir``, which the worker does not pass.
DEFAULT_PERMISSION_MODE = "acceptEdits"

RUN_LOG_FILENAME = "run.log"
PROMPT_RELPATH = Path("input") / "tailoring_prompt.md"
INPUT_DIRNAME = "input"
OUTPUT_DIRNAME = "output"
# Output produced by the deterministic backend renderer (task 111). The
# worker calls ``render_resume_from_run`` after Claude finishes, which
# reads ``output/tailored_resume.json`` and produces both
# ``output/tailored_resume.docx`` and this audit file. The audit was
# previously requested from Claude (task 107) and lives at the same path
# so existing operator tooling continues to work.
TEMPLATE_FIDELITY_AUDIT_FILENAME = RENDERER_TEMPLATE_FIDELITY_AUDIT_FILENAME
# The runtime prompt asks Claude to produce a recruiter/hiring-manager
# review of the tailored resume (task 108). It is now a required output
# (part of EXPECTED_OUTPUTS), so a missing review fails the run via the
# standard ``_missing_outputs`` gate alongside the other outputs.
RECRUITER_REVIEW_FILENAME = "recruiter_review.md"
PROGRESS_DIRNAME = "progress"
PROGRESS_LOG_FILENAME = "progress.log"
PROGRESS_RELPATH = Path(PROGRESS_DIRNAME) / PROGRESS_LOG_FILENAME

# Default cap on lines returned by ``read_recent_log_lines`` and on bytes read
# from the log file. Keeps the response small for the polling UI and bounds
# memory use if a runaway Claude run produces a giant log.
DEFAULT_LOG_TAIL_LINES = 40
LOG_READ_MAX_BYTES = 256 * 1024

# Heartbeat tick interval for the worker's fallback progress writer (seconds).
# A value of 0 disables the heartbeat entirely (used by tests that don't want
# the extra thread).
DEFAULT_PROGRESS_HEARTBEAT_SECONDS = 15.0

# Hard limit on one Claude subprocess (seconds). A value of 0 disables it.
DEFAULT_CLAUDE_TIMEOUT_SECONDS = 1800.0

# After the timeout fires the process group is terminated; if the process is
# still alive after this many seconds the group is killed.
CLAUDE_TIMEOUT_KILL_GRACE_SECONDS = 10.0

# Upper bound on how long to wait for the prompt writer thread once the child
# has exited. The thread only lingers if something else holds the pipe open.
STDIN_WRITER_JOIN_SECONDS = 2.0

# Cap user-facing progress lines so a runaway Claude write doesn't bloat the
# poll response. The runtime prompt asks for <=120 chars per line; this is a
# defensive hard cap on top of that.
PROGRESS_LINE_MAX_CHARS = 200

# Strip the common subset of ANSI escape codes (CSI/SGR) that Claude's stdout
# may carry. We intentionally do not parse OSC sequences — the simple regex
# below is enough to keep recent-activity lines readable in the UI.
_ANSI_ESCAPE_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")


def read_recent_log_lines(
    log_path: Path,
    *,
    max_lines: int = DEFAULT_LOG_TAIL_LINES,
    max_bytes: int = LOG_READ_MAX_BYTES,
) -> tuple[list[str], bool]:
    """Return the last ``max_lines`` non-empty lines from ``log_path``.

    Returns ``([], False)`` when the file does not exist. ``truncated`` is
    ``True`` when the file is larger than ``max_bytes`` (we only read the
    tail) or when more than ``max_lines`` non-empty lines exist.
    """
    if not log_path.is_file():
        return [], False
    size = log_path.stat().st_size
    truncated = size > max_bytes
    with log_path.open("rb") as f:
        if truncated:
            f.seek(size - max_bytes)
            # Drop a likely-partial first line after seeking mid-file.
            f.readline()
        raw = f.read()
    text = raw.decode("utf-8", errors="replace")
    tail: deque[str] = deque(maxlen=max_lines)
    total_nonempty = 0
    for line in text.splitlines():
        cleaned = _ANSI_ESCAPE_RE.sub("", line).rstrip()
        if not cleaned:
            continue
        total_nonempty += 1
        tail.append(cleaned)
    if total_nonempty > max_lines:
        truncated = True
    return list(tail), truncated


def read_progress_lines(
    progress_path: Path,
    *,
    max_lines: int = DEFAULT_LOG_TAIL_LINES,
    max_bytes: int = LOG_READ_MAX_BYTES,
) -> tuple[list[str], bool]:
    """Return the last ``max_lines`` user-facing progress lines.

    Mirrors ``read_recent_log_lines`` but targets ``progress/progress.log``,
    which contains plain user-facing one-liners (no ``jobapply:`` prefix and
    no ANSI). Returns ``([], False)`` when the file does not yet exist so the
    polling UI can stay quiet before the first event.
    """
    if not progress_path.is_file():
        return [], False
    size = progress_path.stat().st_size
    truncated = size > max_bytes
    with progress_path.open("rb") as f:
        if truncated:
            f.seek(size - max_bytes)
            f.readline()
        raw = f.read()
    text = raw.decode("utf-8", errors="replace")
    lines: list[str] = []
    for line in text.splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        lines.append(cleaned)
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
        truncated = True
    return lines, truncated


def _heartbeat_interval_seconds() -> float:
    """Return the heartbeat tick interval, or 0 to disable.

    ``0`` disables the heartbeat thread entirely (used by tests where the
    fake binary completes faster than any reasonable tick anyway).
    """
    raw = os.environ.get(PROGRESS_HEARTBEAT_ENV, "").strip()
    if not raw:
        return DEFAULT_PROGRESS_HEARTBEAT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PROGRESS_HEARTBEAT_SECONDS
    return max(0.0, value)


def _claude_timeout_seconds() -> Optional[float]:
    """Return the Claude subprocess timeout in seconds, or ``None`` if disabled.

    Unset, blank, non-numeric and non-finite values fall back to the default.
    A value of ``0`` (or less) disables the timeout.
    """
    raw = os.environ.get(CLAUDE_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_CLAUDE_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_CLAUDE_TIMEOUT_SECONDS
    if not math.isfinite(value):
        return DEFAULT_CLAUDE_TIMEOUT_SECONDS
    if value <= 0:
        return None
    return value


def _format_seconds(value: float) -> str:
    """Render a timeout without a trailing ``.0`` (``1800``, ``2.5``)."""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _feed_stdin(stream, data: bytes) -> None:
    """Write ``data`` to a child's stdin, then close it.

    Runs on its own thread so a child that never reads cannot block the caller
    past the timeout. A broken pipe means the child exited first; the caller
    records the exit code, so it is not an error here.
    """
    try:
        stream.write(data)
    except (BrokenPipeError, OSError, ValueError):
        pass
    try:
        stream.close()
    except (BrokenPipeError, OSError, ValueError):
        pass


def _append_progress_line(progress_path: Path, message: str) -> None:
    """Append one user-facing progress line. Best-effort: errors swallowed.

    The progress file is shared between the worker (heartbeats, dry-run) and
    Claude Code (phase events). Each writer opens-append-closes so a partial
    write never blocks the other writer for long.
    """
    text = message.replace("\n", " ").replace("\r", " ").strip()
    if not text:
        return
    if len(text) > PROGRESS_LINE_MAX_CHARS:
        text = text[:PROGRESS_LINE_MAX_CHARS]
    try:
        with progress_path.open("a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass


class ClaudeWorkerError(RuntimeError):
    """Raised when the worker cannot even attempt to invoke Claude Code.

    Process-level failures (non-zero exit, missing binary) are recorded on
    the ``ClaudeRun`` row instead of raising.
    """


def _resolve_run_provider(run: ClaudeRun) -> LLMProvider:
    """Look up the run's persisted provider, falling back to the default.

    A run can carry an unknown id only if the row was written by a build
    that knew about more providers than this one (rolling-rollback safety).
    In that case we surface the unknown id by raising — the worker treats
    it like a configuration error rather than silently substituting the
    default, which would hide drift between code and data.
    """
    provider_id = (run.llm_provider or DEFAULT_PROVIDER_ID).strip() or DEFAULT_PROVIDER_ID
    provider = get_provider(provider_id)
    if provider is None:
        raise ClaudeWorkerError(
            f"unknown llm_provider on run {run.id}: {provider_id!r}"
        )
    return provider


def is_dry_run() -> bool:
    return os.environ.get(CLAUDE_DRY_RUN_ENV, "").lower() in {"1", "true", "yes", "on"}


def _extra_args() -> list[str]:
    raw = os.environ.get(CLAUDE_EXTRA_ARGS_ENV, "").strip()
    return raw.split() if raw else []


def _claude_isolation_summary(isolation: ClaudeIsolation) -> str:
    """Effective isolation settings as log text (names and values, no secrets)."""
    if not isolation.enabled:
        return "claude isolation=off"
    return (
        "claude isolation=on; setting sources=none; strict MCP config=on; "
        f"MCP config={isolation.mcp_config or 'none'}; "
        f"tools={','.join(CLAUDE_ISOLATED_TOOLS)}; "
        f"model={isolation.model or 'CLI default'}"
    )


def _popen_group_kwargs() -> dict:
    """Popen kwargs that put the worker in its own session / process group.

    A group of its own lets a timeout signal every process the CLI spawned
    (MCP servers, shells), not just the CLI itself.
    """
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}


def _signal_process_group(process: "subprocess.Popen", sig_name: str) -> None:
    """Send ``SIGTERM`` or ``SIGKILL`` to the worker's whole process group.

    POSIX only. Elsewhere only the direct child is signalled, because a
    Windows process group cannot be terminated as a unit from here.
    """
    if os.name == "posix":
        try:
            os.killpg(process.pid, getattr(signal, sig_name))
        except (ProcessLookupError, PermissionError):
            pass
        return
    if sig_name == "SIGTERM":
        process.terminate()
    else:
        process.kill()


def _permission_mode() -> str:
    raw = os.environ.get(CLAUDE_PERMISSION_MODE_ENV, "").strip()
    return raw or DEFAULT_PERMISSION_MODE


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _record_failure(db: Session, run: ClaudeRun, message: str) -> ClaudeRun:
    run.status = "failed"
    run.error_message = message
    run.completed_at = _now()
    db.commit()
    db.refresh(run)
    return run


def _extract_master_resume_docx(
    run_dir: Path, log_path: Path
) -> ExtractionResult:
    """Run pre-tailoring DOCX extraction and emit ``jobapply:`` log lines.

    The worker logs whether a DOCX was found, the relative path it
    extracted from, and the destination markdown path — or a clear
    failure line when ``python-docx`` rejects the file. The caller
    decides whether the run can continue (see ``invoke_claude_run``).
    """
    input_dir = run_dir / INPUT_DIRNAME
    _append_progress(log_path, "checking for master resume DOCX")
    result = extract_master_resume_if_present(input_dir)
    if not result.docx_found:
        return result

    relpath = f"{INPUT_DIRNAME}/{result.docx_path.name}"
    _append_progress(log_path, f"found source resume DOCX={relpath}")
    # When a master DOCX is present, the tailoring contract treats it as
    # both the evidence source (via the extracted markdown projection) and
    # the formatting/style template for output/tailored_resume.docx. Log
    # the style-preservation contract so the operator can see in the run
    # log that Claude was asked to keep the master's visual styling
    # (colored headings, fonts, spacing, bullet indentation, etc.).
    _append_progress(
        log_path, "source DOCX style preservation requested"
    )
    _append_progress(
        log_path, "master resume DOCX staged as formatting source"
    )
    _append_progress(
        log_path,
        "template fidelity audit expected at output/template_fidelity_audit.md",
    )
    if result.extracted:
        _append_progress(
            log_path,
            "extracted source resume DOCX to "
            f"{INPUT_DIRNAME}/{EXTRACTED_RESUME_FILENAME}",
        )
    else:
        _append_progress(log_path, "failed to extract source resume DOCX")
        _append_progress(
            log_path,
            "wrote extraction error to "
            f"{INPUT_DIRNAME}/{EXTRACTION_ERROR_RESUME_FILENAME}",
        )
    return result


def _run_preflight_analysis(
    run_dir: Path, log_path: Path, progress_path: Path
) -> Optional[PreflightResult]:
    """Run the provider-routed preflight pipeline before launching Claude.

    Writes the structured analysis artifacts under ``input/preflight/`` and
    emits ``jobapply:`` log lines plus user-facing progress events. Preflight
    is advisory: it must not fail the tailoring run. Any error is logged and
    the run proceeds — the manifest (when written) records degradation, and
    the deterministic fallback is the floor for normal operation.

    Returns the :class:`PreflightResult` so the caller can fold the
    per-task provider/model/timing into the run's provider trace (task
    129); returns ``None`` when preflight degraded before producing one.
    """

    def on_log(msg: str) -> None:
        _append_progress(log_path, msg)

    def on_progress(msg: str) -> None:
        _append_progress_line(progress_path, msg)

    # The persisted setting picks the preflight provider. An unreadable
    # setting never sends data off the machine: it degrades to deterministic.
    try:
        provider = get_preflight_provider()
    except Exception:  # noqa: BLE001 - preflight is best-effort
        on_log("preflight provider setting unreadable; using deterministic")
        provider = PREFLIGHT_DETERMINISTIC_PROVIDER

    try:
        result = run_preflight(
            run_dir, provider=provider, on_log=on_log, on_progress=on_progress
        )
    except (PreflightError, OSError) as exc:
        # Best-effort: a preflight failure never blocks tailoring. The main
        # prompt treats preflight artifacts as optional advisory inputs.
        _append_progress(log_path, f"preflight analysis degraded: {exc}")
        return None
    suffix = " (fallback used)" if result.fallback_used else ""
    _append_progress(
        log_path,
        f"preflight analysis complete: provider {result.provider}{suffix}",
    )
    return result


def _record_provider_trace(
    run_dir: Path,
    log_path: Path,
    *,
    preflight_result: Optional[PreflightResult],
    tailoring_provider_id: Optional[str],
    tailoring_failed: bool,
    tailoring_duration_ms: Optional[int],
    docx_duration_ms: Optional[int],
) -> None:
    """Assemble and persist the run's provider trace (task 129).

    Folds the preflight per-task events together with the Claude tailoring
    band (resume generation, claim audit, optional suggestions) and the
    deterministic backend band (DOCX render, template fidelity audit), then
    writes ``provider_trace.json`` and mirrors a compact summary into
    ``metadata.json``. Best-effort: a trace error is logged and swallowed so
    it can never fail or alter the tailoring run itself.
    """
    try:
        events = (
            provider_trace.events_from_preflight(preflight_result)
            if preflight_result is not None
            else []
        )

        output_dir = run_dir / OUTPUT_DIRNAME
        json_exists = (output_dir / TAILORED_RESUME_JSON_FILENAME).is_file()
        docx_exists = (output_dir / TAILORED_RESUME_DOCX_FILENAME).is_file()
        claim_exists = (output_dir / "claim_audit.md").is_file()
        suggestions_exists = (output_dir / RESUME_SUGGESTIONS_FILENAME).is_file()
        fidelity_exists = (output_dir / TEMPLATE_FIDELITY_AUDIT_FILENAME).is_file()

        def _band_status(produced: bool) -> str:
            if produced:
                return provider_trace.STATUS_COMPLETE
            return (
                provider_trace.STATUS_SKIPPED
                if tailoring_failed
                else provider_trace.STATUS_FAILED
            )

        gen_status = (
            provider_trace.STATUS_FAILED
            if tailoring_failed
            else _band_status(json_exists)
        )
        events.append(
            provider_trace.claude_event(
                provider_trace.STEP_RESUME_GENERATION,
                provider_id=tailoring_provider_id,
                status=gen_status,
                duration_ms=tailoring_duration_ms,
            )
        )
        events.append(
            provider_trace.claude_event(
                provider_trace.STEP_CLAIM_AUDIT,
                provider_id=tailoring_provider_id,
                status=_band_status(claim_exists),
            )
        )
        # Suggestions are optional today; only surface a row when produced so
        # a disabled/absent step doesn't clutter the trace.
        if suggestions_exists:
            events.append(
                provider_trace.claude_event(
                    provider_trace.STEP_RESUME_SUGGESTIONS,
                    provider_id=tailoring_provider_id,
                    status=provider_trace.STATUS_COMPLETE,
                )
            )
        events.append(
            provider_trace.backend_event(
                provider_trace.STEP_DOCX_RENDER,
                status=_band_status(docx_exists),
                duration_ms=docx_duration_ms,
            )
        )
        events.append(
            provider_trace.backend_event(
                provider_trace.STEP_TEMPLATE_FIDELITY_AUDIT,
                status=_band_status(fidelity_exists),
            )
        )

        provider_trace.write_provider_trace(run_dir, events)
        run_directory.set_provider_summary(
            run_dir, provider_trace.build_summary(events)
        )
    except Exception as exc:  # noqa: BLE001 - trace must never fail the run
        _append_progress(log_path, f"provider trace not recorded: {exc}")


def _missing_outputs(run_dir: Path) -> list[str]:
    """Return relative paths of required output files that are absent."""
    output_dir = run_dir / OUTPUT_DIRNAME
    missing: list[str] = []
    for filename in EXPECTED_OUTPUTS:
        if not (output_dir / filename).is_file():
            missing.append(f"{OUTPUT_DIRNAME}/{filename}")
    return missing


def _apply_fixed_facts(json_path: Path, log_path: Path) -> None:
    """Write the profile's header and education over the model's.

    They are the same on every resume (``app.resume_facts``). A JSON file
    that cannot be read is left for the renderer to reject.
    """
    facts = load_resume_facts()
    if not facts:
        return
    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    fixed, changes = apply_resume_facts(payload, facts)
    if not changes:
        return
    json_path.write_text(json.dumps(fixed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _append_progress(log_path, "fixed facts written from the profile: " + ", ".join(changes))


def _render_docx_from_structured_json(
    run_dir: Path,
    log_path: Path,
    *,
    extraction_docx_relpath: Optional[str],
) -> None:
    """Validate the structured resume JSON and render the deterministic DOCX.

    Raises :class:`RendererError` when the JSON file is missing or
    invalid so the caller can mark the run failed with a clear error
    message. On success, ``output/tailored_resume.docx`` and
    ``output/template_fidelity_audit.md`` exist regardless of whether
    Claude produced them, and the worker has logged the rendering
    pipeline transitions.
    """
    output_dir = run_dir / OUTPUT_DIRNAME
    json_path = output_dir / TAILORED_RESUME_JSON_FILENAME

    _append_progress(
        log_path,
        "structured resume JSON expected at "
        f"{OUTPUT_DIRNAME}/{TAILORED_RESUME_JSON_FILENAME}",
    )
    if not json_path.is_file():
        message = (
            "expected output file missing: "
            f"{OUTPUT_DIRNAME}/{TAILORED_RESUME_JSON_FILENAME}"
        )
        _append_progress(log_path, message)
        raise RendererError(message)

    _apply_fixed_facts(json_path, log_path)
    _append_progress(log_path, "validating structured resume JSON")
    _append_progress(
        log_path,
        "rendering DOCX deterministically from structured resume JSON",
    )
    try:
        result = render_resume_from_run(
            run_dir,
            source_docx_relpath=extraction_docx_relpath,
        )
    except RendererError as exc:
        message = f"invalid tailored resume JSON: {exc}"
        _append_progress(log_path, message)
        raise RendererError(message) from exc

    _append_progress(
        log_path,
        f"rendered {OUTPUT_DIRNAME}/{TAILORED_RESUME_DOCX_FILENAME}",
    )
    _append_progress(
        log_path,
        "wrote deterministic template fidelity audit at "
        f"{OUTPUT_DIRNAME}/{TEMPLATE_FIDELITY_AUDIT_FILENAME}",
    )
    # Result is recorded for the operator in run.log; the renderer itself
    # writes the structured audit file so we just confirm the section /
    # bullet counts here.
    _append_progress(
        log_path,
        f"deterministic render produced {result.section_count} sections, "
        f"{result.bullet_count} bullets",
    )
    # The PDF is what gets sent. Best effort: a run does not fail for it.
    if pdf_enabled():
        pdf = ensure_resume_pdf(output_dir, refresh=True)
        _append_progress(
            log_path,
            f"rendered {OUTPUT_DIRNAME}/{pdf.name}"
            if pdf is not None
            else "no PDF was made (LibreOffice missing or the conversion failed)",
        )


def _validate_resume_suggestions(run_dir: Path, log_path: Path) -> None:
    """Validate ``output/resume_suggestions.json`` against the schema (task 113).

    Presence is enforced separately by :func:`_missing_outputs`; this step
    guards the *shape* so a malformed suggestions file fails the run with a
    clear message instead of silently importing junk. Mirrors how the
    deterministic renderer validates ``tailored_resume.json``.
    """
    suggestions_path = run_dir / OUTPUT_DIRNAME / RESUME_SUGGESTIONS_FILENAME
    if not suggestions_path.is_file():
        # Missing-file reporting is owned by ``_missing_outputs``; nothing to
        # validate here.
        return
    _append_progress(log_path, "validating resume suggestions JSON")
    try:
        payload = validate_suggestions_payload(load_suggestions_json(suggestions_path))
    except SuggestionError as exc:
        message = f"invalid resume suggestions JSON: {exc}"
        _append_progress(log_path, message)
        raise RendererError(message) from exc
    _append_progress(
        log_path,
        f"resume suggestions valid: {len(payload['suggestions'])} suggestion(s)",
    )

    # Cross-validate that every suggestion's section_id (and entry_id) points
    # at a real id in the tailored resume JSON. Only enforced when the resume
    # declares ids (v2 contract); legacy id-less JSON skips the strict check.
    resume_path = run_dir / OUTPUT_DIRNAME / TAILORED_RESUME_JSON_FILENAME
    try:
        resume_payload = validate_resume_payload(load_resume_json(resume_path))
    except RendererError as exc:
        message = f"invalid tailored resume JSON: {exc}"
        _append_progress(log_path, message)
        raise RendererError(message) from exc
    try:
        validate_section_references(payload, resume_payload)
    except SuggestionError as exc:
        message = f"invalid resume suggestions JSON: {exc}"
        _append_progress(log_path, message)
        raise RendererError(message) from exc
    _append_progress(log_path, "resume suggestion section references valid")


def _write_dry_run_outputs(run_dir: Path) -> None:
    """Populate ``output/`` with placeholder files so a dry-run is importable.

    Markdown placeholders are plain text; the DOCX is a minimal valid Word
    package so the open-file flow can hand it to the host application without
    a corrupt-file error.
    """
    output_dir = run_dir / OUTPUT_DIRNAME
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "tailored_resume.md").write_text(
        "# Dry-run tailored resume\n\n(placeholder generated by dry-run worker)\n",
        encoding="utf-8",
    )
    (output_dir / "change_log.md").write_text(
        "# Change log\n\n(placeholder generated by dry-run worker)\n",
        encoding="utf-8",
    )
    (output_dir / "claim_audit.md").write_text(
        "# Claim audit\n\n(placeholder generated by dry-run worker)\n",
        encoding="utf-8",
    )
    (output_dir / "ats_audit.md").write_text(
        "# ATS Audit\n\n(placeholder generated by dry-run worker)\n",
        encoding="utf-8",
    )
    (output_dir / RECRUITER_REVIEW_FILENAME).write_text(
        "# Recruiter Review\n\n(placeholder generated by dry-run worker)\n",
        encoding="utf-8",
    )
    # Minimal structured JSON so the dry-run satisfies the post-Claude
    # contract that the deterministic renderer reads. Kept tiny so the
    # placeholder DOCX render is fast and obviously a smoke-test artifact.
    (output_dir / TAILORED_RESUME_JSON_FILENAME).write_text(
        '{\n'
        '  "header": {"name": "Dry-run Candidate", "contact_items": []},\n'
        '  "sections": [\n'
        '    {"type": "summary", "heading": "SUMMARY",\n'
        '     "paragraphs": ["Placeholder summary generated by the dry-run worker."]}\n'
        '  ],\n'
        '  "metadata": {"target_company": "(dry-run)", "target_job_title": "(dry-run)"}\n'
        '}\n',
        encoding="utf-8",
    )
    # Task 113: a valid (empty-list) suggestions document so the dry-run
    # satisfies the required-output contract and the review surface loads.
    (output_dir / RESUME_SUGGESTIONS_FILENAME).write_text(
        '{\n'
        '  "target_company": "(dry-run)",\n'
        '  "target_job_title": "(dry-run)",\n'
        '  "suggestions": []\n'
        '}\n',
        encoding="utf-8",
    )
    # The deterministic renderer will overwrite this minimal DOCX with a
    # real python-docx render once the worker calls it. We still write a
    # minimal valid Word package here so any code path that opens the
    # file before the renderer runs (e.g. legacy tests) gets a parseable
    # zip instead of an empty file.
    _write_minimal_docx(output_dir / "tailored_resume.docx")


def _write_minimal_docx(path: Path) -> None:
    """Write a minimal Word-openable .docx (a zip with the three required parts)."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml"'
        ' ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1"'
        ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
        ' Target="word/document.xml"/>'
        '</Relationships>'
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body><w:p><w:r><w:t>Dry-run placeholder tailored resume.</w:t></w:r></w:p></w:body>'
        '</w:document>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document)
    path.write_bytes(buf.getvalue())


def _run_heartbeat(
    progress_path: Path,
    stop_event: threading.Event,
    interval_seconds: float,
) -> None:
    """Write periodic 'still running' lines to ``progress/progress.log``.

    Runs on a background thread alongside the Claude subprocess. Stops as
    soon as the parent sets ``stop_event`` (which it does when the process
    exits). The first tick fires after ``interval_seconds`` so a fast run
    that completes inside the first interval gets no heartbeat lines at all.
    """
    start = time.monotonic()
    while not stop_event.wait(interval_seconds):
        elapsed = int(time.monotonic() - start)
        _append_progress_line(
            progress_path,
            f"Claude Code is running — {elapsed} seconds elapsed",
        )


def _append_progress(log_path: Path, message: str) -> None:
    """Append a worker-owned progress line to ``run.log``.

    These ``jobapply:`` lines interleave with the raw Claude subprocess output
    so the frontend can show meaningful progress even when Claude is silent.
    Failures to write are swallowed — progress logging must not affect run
    lifecycle.
    """
    try:
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"jobapply: {message}\n")
    except OSError:
        pass


def invoke_claude_run(
    run_id: str,
    db: Session,
    *,
    claude_binary: Optional[str] = None,
) -> ClaudeRun:
    """Invoke Claude Code synchronously for a previously created run.

    The backend records lifecycle (status, started_at, completed_at,
    error_message) on the ``ClaudeRun`` row. The subprocess only sees the
    run directory as its working directory and must not touch the DB.
    """
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise ClaudeWorkerError(f"claude run not found: {run_id}")

    run_dir = Path(run.run_dir)
    if not run_dir.is_dir():
        return _record_failure(
            db,
            run,
            f"run directory does not exist: {run_dir}",
        )

    prompt_file = run_dir / PROMPT_RELPATH
    if not prompt_file.is_file():
        return _record_failure(
            db,
            run,
            f"tailoring prompt not found: {prompt_file}",
        )

    output_dir = run_dir / OUTPUT_DIRNAME
    # Defensive: create_run_directory already mkdir's this, but ensure it
    # exists at launch time so Claude can write outputs even if the directory
    # was removed between create and invoke. The cwd=run_dir + acceptEdits
    # combination only auto-approves writes; it does not create directories.
    output_dir.mkdir(parents=True, exist_ok=True)

    log_path = run_dir / RUN_LOG_FILENAME
    # Truncate any prior log so progress lines start fresh per invocation.
    log_path.write_text("", encoding="utf-8")
    _append_progress(log_path, "preparing tailoring inputs")

    # Per docs/contracts/claude_run_directory.md the user-facing progress feed
    # lives at ``progress/progress.log``. The directory is (re-)created and the
    # file truncated on every invocation so the UI starts from a clean slate.
    progress_dir = run_dir / PROGRESS_DIRNAME
    progress_dir.mkdir(parents=True, exist_ok=True)
    progress_path = progress_dir / PROGRESS_LOG_FILENAME
    progress_path.write_text("", encoding="utf-8")

    run.status = "running"
    run.started_at = _now()
    run.completed_at = None
    run.error_message = None
    db.commit()

    extraction = _extract_master_resume_docx(run_dir, log_path)
    if extraction.failed and not extraction.has_other_resume_source:
        # The DOCX could not be projected to markdown and no fallback
        # markdown resume is on disk — there is no usable evidence source
        # for tailoring, so the run is failed loudly rather than letting
        # Claude run blind. The extraction error file (written by the
        # extractor) preserves the diagnostic for the operator.
        return _record_failure(
            db,
            run,
            "failed to extract source resume DOCX and no markdown resume present: "
            f"{extraction.error_message}",
        )

    # Provider-routed preflight analysis (task 124). Runs before the main
    # tailoring prompt so its structured artifacts (job summary, ATS
    # keywords, role requirements, evidence gap plan) are available under
    # input/preflight/ as advisory inputs. Best-effort: never fails the run.
    preflight_result = _run_preflight_analysis(run_dir, log_path, progress_path)

    if is_dry_run():
        _append_progress(log_path, "dry-run mode: skipping Claude subprocess")
        # Mirror the user-facing phases so the UI's progress panel still has
        # something meaningful to show during a dry-run smoke test.
        for line in (
            "Preparing tailoring inputs",
            "Writing placeholder tailored resume",
            "Validating required outputs",
        ):
            _append_progress_line(progress_path, line)
        _write_dry_run_outputs(run_dir)
        # Dry-run still exercises the deterministic renderer so the
        # placeholder JSON → DOCX pipeline is smoke-tested end-to-end.
        docx_start = time.monotonic()
        try:
            _render_docx_from_structured_json(
                run_dir, log_path, extraction_docx_relpath=None
            )
            _validate_resume_suggestions(run_dir, log_path)
        except RendererError as exc:
            _record_provider_trace(
                run_dir,
                log_path,
                preflight_result=preflight_result,
                tailoring_provider_id=run.llm_provider,
                tailoring_failed=True,
                tailoring_duration_ms=None,
                docx_duration_ms=int((time.monotonic() - docx_start) * 1000),
            )
            return _record_failure(db, run, str(exc))
        docx_duration_ms = int((time.monotonic() - docx_start) * 1000)
        with log_path.open("a", encoding="utf-8") as log:
            log.write(
                f"[dry-run] skipped Claude subprocess at {_now().isoformat()}\n"
                "[dry-run] wrote placeholder output files\n"
            )
        _append_progress(log_path, "validating output files")
        _append_progress(log_path, "output contract satisfied")
        _record_provider_trace(
            run_dir,
            log_path,
            preflight_result=preflight_result,
            tailoring_provider_id=run.llm_provider,
            tailoring_failed=False,
            tailoring_duration_ms=None,
            docx_duration_ms=docx_duration_ms,
        )
        run.status = "completed"
        run.completed_at = _now()
        db.commit()
        db.refresh(run)
        return run

    try:
        provider = _resolve_run_provider(run)
    except ClaudeWorkerError as exc:
        _append_progress(log_path, str(exc))
        _append_progress(log_path, "marking run failed")
        return _record_failure(db, run, str(exc))

    # Override priority: explicit kwarg > provider env var > provider default.
    # The kwarg path stays for callers that want to inject a binary without
    # touching the environment (tests historically used the env var).
    binary = claude_binary or resolve_binary(provider)
    permission_mode = _permission_mode()
    # The argv is built by the provider's registry entry. The prompt body
    # itself is delivered over stdin (see PROMPT_DELIVERY_STDIN in
    # llm_providers.py); passing the prompt file path as a positional
    # argument made Claude Code treat it as a conversational starter, and
    # large prompts can exceed ARG_MAX, so the body never enters argv.
    argv = [*provider.build_argv(binary, permission_mode), *_extra_args()]

    try:
        prompt_text = prompt_file.read_text(encoding="utf-8")
    except OSError as exc:
        _append_progress(log_path, f"failed to read prompt file: {exc}")
        _append_progress(log_path, "marking run failed")
        return _record_failure(
            db,
            run,
            f"failed to read prompt file {prompt_file}: {exc}",
        )

    _append_progress(log_path, "launching Claude Code in non-interactive mode")
    _append_progress(log_path, f"prompt file={PROMPT_RELPATH}")
    _append_progress(log_path, f"launching Claude Code with cwd={run_dir}")
    # The isolation settings share the permission-mode line: the run-log tail
    # (DEFAULT_LOG_TAIL_LINES) has no room for another milestone line.
    permission_line = f"permission mode={permission_mode}"
    if provider.id == CLAUDE_CODE_PROVIDER_ID:
        permission_line += (
            f"; {_claude_isolation_summary(claude_isolation_from_env())}"
        )
    _append_progress(log_path, permission_line)
    _append_progress(log_path, f"output directory={output_dir}")
    # The runtime prompt asks Claude to use the Office Word MCP server
    # (word-document-server) and/or the DOCX / Word document skill when
    # generating output/tailored_resume.docx. The worker has no stable
    # cross-version way to verify either capability is actually installed,
    # so it records that usage was requested and leaves availability as
    # ``unknown``. Output validation (post-invocation) is what ultimately
    # decides whether the run produced a valid DOCX.
    _append_progress(log_path, "Word/DOCX tooling requested for DOCX generation")
    _append_progress(log_path, "Office Word MCP server requested if available")
    _append_progress(log_path, "DOCX skill requested if available")
    _append_progress(log_path, "Office Word MCP availability unknown")
    _append_progress(log_path, "DOCX skill availability unknown")
    # ATS optimization is part of the tailoring contract: the prompt asks
    # Claude to extract ATS keywords from the job description and emit a
    # structured audit at output/ats_audit.md. Record the request here so
    # the UI/log makes the contract visible even though detection of
    # whether Claude actually performed the work happens at output
    # validation time.
    _append_progress(log_path, "ATS optimization requested")
    _append_progress(log_path, "ATS audit expected at output/ats_audit.md")
    # Recruiter review (task 108): the runtime prompt asks Claude to
    # also produce a simulated recruiter/hiring-manager review of the
    # tailored resume. Surfacing the request in the run log makes the
    # contract visible even though detection of whether Claude wrote
    # the file happens at output validation time below.
    _append_progress(log_path, "recruiter review requested")
    _append_progress(
        log_path,
        "recruiter review expected at output/recruiter_review.md",
    )
    heartbeat_interval = _heartbeat_interval_seconds()
    timeout_seconds = _claude_timeout_seconds()
    timeout_label = (
        _format_seconds(timeout_seconds) if timeout_seconds is not None else ""
    )
    timed_out = False
    heartbeat_stop = threading.Event()
    heartbeat_thread: Optional[threading.Thread] = None
    claude_started = time.monotonic()
    try:
        with log_path.open("a", encoding="utf-8") as log:
            log.write(
                f"$ {' '.join(argv)}  (cwd={run_dir})\n"
            )
            log.flush()
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=str(run_dir),
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **_popen_group_kwargs(),
                )
            except FileNotFoundError as exc:
                _append_progress(
                    log_path,
                    f"provider {provider.id!r} binary not found: {binary}",
                )
                _append_progress(log_path, "marking run failed")
                return _record_failure(
                    db,
                    run,
                    f"provider {provider.id!r} binary not found: {binary} ({exc})",
                )
            except OSError as exc:
                _append_progress(
                    log_path,
                    f"failed to launch provider {provider.id!r} binary {binary}",
                )
                _append_progress(log_path, "marking run failed")
                return _record_failure(
                    db,
                    run,
                    f"failed to launch provider {provider.id!r} binary {binary}: {exc}",
                )
            _append_progress(log_path, "Claude Code process started")
            if heartbeat_interval > 0:
                heartbeat_thread = threading.Thread(
                    target=_run_heartbeat,
                    args=(progress_path, heartbeat_stop, heartbeat_interval),
                    daemon=True,
                )
                heartbeat_thread.start()
            stdin_thread: Optional[threading.Thread] = None
            try:
                # Feed the prompt to Claude via stdin and close it so Claude
                # knows there's no more input coming. Large prompts can exceed
                # ARG_MAX if passed as argv, and stdin keeps the prompt out of
                # the process listing. The write happens on its own thread: it
                # blocks while Claude is not reading, and the timeout below
                # must still apply. A BrokenPipe means Claude exited before
                # reading the full prompt — recoverable, the wait() below
                # records the exit code.
                if process.stdin is not None:
                    stdin_thread = threading.Thread(
                        target=_feed_stdin,
                        args=(process.stdin, prompt_text.encode("utf-8")),
                        daemon=True,
                    )
                    stdin_thread.start()
                try:
                    returncode = process.wait(timeout=timeout_seconds)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    _append_progress(
                        log_path,
                        f"claude timed out after {timeout_label}s; "
                        "terminating process",
                    )
                    _signal_process_group(process, "SIGTERM")
                    try:
                        returncode = process.wait(
                            timeout=CLAUDE_TIMEOUT_KILL_GRACE_SECONDS
                        )
                    except subprocess.TimeoutExpired:
                        _append_progress(
                            log_path,
                            "process still running after "
                            f"{_format_seconds(CLAUDE_TIMEOUT_KILL_GRACE_SECONDS)}s; "
                            "killing process",
                        )
                        returncode = None
                    # Kill whatever the CLI left behind (for example children
                    # that ignored SIGTERM after it exited) so nothing outlives
                    # the run, then reap the CLI if it was still running.
                    _signal_process_group(process, "SIGKILL")
                    if returncode is None:
                        returncode = process.wait()
            finally:
                heartbeat_stop.set()
                if heartbeat_thread is not None:
                    heartbeat_thread.join(timeout=2.0)
                if stdin_thread is not None:
                    stdin_thread.join(timeout=STDIN_WRITER_JOIN_SECONDS)
    except OSError as exc:
        _append_progress(log_path, f"failed to write run log: {exc}")
        _append_progress(log_path, "marking run failed")
        return _record_failure(
            db,
            run,
            f"failed to write run log: {exc}",
        )

    claude_duration_ms = int((time.monotonic() - claude_started) * 1000)
    _append_progress(
        log_path, f"Claude Code process exited with code {returncode}"
    )

    docx_duration_ms: Optional[int] = None
    if timed_out:
        _append_progress(log_path, f"claude timed out after {timeout_label}s")
        _append_progress(log_path, "marking run failed")
        _append_progress_line(
            progress_path,
            f"Claude Code timed out after {timeout_label} seconds and was stopped",
        )
        run.status = "failed"
        run.error_message = f"{provider.display_name} timed out after {timeout_label}s"
    elif returncode != 0:
        _append_progress(log_path, "marking run failed")
        run.status = "failed"
        run.error_message = (
            f"{provider.display_name} exited with code {returncode}; see {log_path}"
        )
    else:
        extraction_docx_relpath: Optional[str] = (
            f"{INPUT_DIRNAME}/{extraction.docx_path.name}"
            if extraction.docx_found
            else None
        )
        docx_start = time.monotonic()
        try:
            _render_docx_from_structured_json(
                run_dir, log_path, extraction_docx_relpath=extraction_docx_relpath
            )
            _validate_resume_suggestions(run_dir, log_path)
        except RendererError as exc:
            _append_progress(log_path, "marking run failed")
            run.status = "failed"
            run.error_message = str(exc)
            run.completed_at = _now()
            _record_provider_trace(
                run_dir,
                log_path,
                preflight_result=preflight_result,
                tailoring_provider_id=run.llm_provider,
                tailoring_failed=False,
                tailoring_duration_ms=claude_duration_ms,
                docx_duration_ms=int((time.monotonic() - docx_start) * 1000),
            )
            db.commit()
            db.refresh(run)
            return run
        docx_duration_ms = int((time.monotonic() - docx_start) * 1000)

        _append_progress(log_path, "validating output files")
        missing = _missing_outputs(run_dir)
        if missing:
            for path in missing:
                _append_progress(log_path, f"missing expected output file: {path}")
            _append_progress(log_path, "marking run failed")
            run.status = "failed"
            run.error_message = "expected output file missing: " + ", ".join(missing)
        else:
            _append_progress(log_path, "output contract satisfied")
            run.status = "completed"
            run.error_message = None
    run.completed_at = _now()
    _record_provider_trace(
        run_dir,
        log_path,
        preflight_result=preflight_result,
        tailoring_provider_id=run.llm_provider,
        tailoring_failed=timed_out or returncode != 0,
        tailoring_duration_ms=claude_duration_ms,
        docx_duration_ms=docx_duration_ms,
    )
    db.commit()
    db.refresh(run)
    return run
