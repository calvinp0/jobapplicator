"""Evidence curator: drafts the evidence bank from source material.

The curator stages the candidate's existing context files, extracted
resume DOCX text and optional extra ``.md``/``.txt`` files into a
run-style working directory, launches the isolated Claude Code worker on
the ``evidence_curation`` prompt, and copies the worker's three outputs
into ``candidate_context/_drafts/``.

The worker only ever writes inside its working directory. The backend
alone copies results out, through :func:`write_draft`, which accepts
nothing but the three draft filenames inside ``_drafts/``. Real
candidate-context files are never written, so promotion of a drafted
entry into ``evidence_bank.md`` or any other file is a manual step.

The launch reuses the worker's isolation, timeout and process-group
helpers from :mod:`app.claude_worker` and the argv builder from
:mod:`app.llm_providers`; this module only adds the DB-free
wait/terminate/kill sequence around them.
"""

from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence, Union

from . import claude_worker
from .evidence_source_discovery import (
    list_filesystem_evidence_sources,
    load_filesystem_evidence_text,
)
from .llm_providers import (
    CLAUDE_CODE_PROVIDER_ID,
    claude_isolation_from_env,
    get_provider,
    resolve_binary,
)
from .prompt_harness import (
    PROMPT_ID_EVIDENCE_CURATION,
    PromptHarnessError,
    get_prompt_definition,
    read_effective,
)
from .run_directory import CANDIDATE_CONTEXT_FILES

DRAFTS_DIRNAME = "_drafts"
EVIDENCE_DRAFT_FILENAME = "evidence_bank.draft.md"
PROFILE_DRAFT_FILENAME = "candidate_profile.draft.md"
OPEN_QUESTIONS_FILENAME = "open_questions.md"
DRAFT_FILENAMES: tuple[str, ...] = (
    EVIDENCE_DRAFT_FILENAME,
    PROFILE_DRAFT_FILENAME,
    OPEN_QUESTIONS_FILENAME,
)

INPUT_DIRNAME = "input"
OUTPUT_DIRNAME = "output"
SOURCES_DIRNAME = "sources"
SOURCES_INDEX_RELPATH = Path(INPUT_DIRNAME) / "sources_index.md"
PROMPT_RELPATH = Path(INPUT_DIRNAME) / "evidence_curation_prompt.md"
RUN_LOG_FILENAME = "run.log"
WORK_DIR_PREFIX = "evidence-curation-"

# Root-level candidate-context files staged as sources, in this order.
ROOT_SOURCE_FILES: tuple[str, ...] = (*CANDIDATE_CONTEXT_FILES, "evidence_bank.md")
EXTRA_SUFFIXES: tuple[str, ...] = (".md", ".txt")

_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_CITATION_RE = re.compile(r"\[source:\s*([^\]]*)\]", re.IGNORECASE)


class CuratorError(RuntimeError):
    """Raised for any condition that stops the curator without drafting."""


@dataclass(frozen=True)
class StagedSource:
    """One staged source: its work-dir-relative path and where it came from."""

    staged: str
    original: str


@dataclass
class CurationResult:
    """Outcome of one curation run. ``error`` is ``None`` on success."""

    work_dir: Optional[Path] = None
    draft_paths: list[Path] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


# ---- guarded writer ---------------------------------------------------


def write_draft(candidate_root: Union[str, Path], filename: str, text: str) -> Path:
    """Write ``text`` to ``<candidate_root>/_drafts/<filename>`` and return the path.

    This is the only place the curator writes under the candidate-context
    root. ``filename`` must be one of :data:`DRAFT_FILENAMES`; the
    ``_drafts`` directory must be a real directory directly under the
    resolved root and the target must not be a symlink.
    """
    if filename not in DRAFT_FILENAMES:
        raise CuratorError(f"refusing to write {filename!r}: not a draft filename")
    root = Path(candidate_root).resolve()
    drafts = root / DRAFTS_DIRNAME
    if drafts.is_symlink():
        raise CuratorError(f"refusing to write: {drafts} is a symlink")
    try:
        drafts.mkdir(exist_ok=True)
    except OSError as exc:
        raise CuratorError(f"cannot create {drafts}: {exc}") from exc
    if drafts.resolve() != drafts:
        raise CuratorError(f"refusing to write outside {drafts}")
    target = drafts / filename
    if target.is_symlink() or target.resolve().parent != drafts:
        raise CuratorError(f"refusing to write through a symlink: {target}")
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise CuratorError(f"cannot write {target}: {exc}") from exc
    return target


# ---- staging ----------------------------------------------------------


def validate_extra_paths(
    candidate_root: Union[str, Path], extra_paths: Sequence[Union[str, Path]]
) -> list[Path]:
    """Return the extra source files, or raise for anything not a local ``.md``/``.txt``."""
    drafts = Path(candidate_root).resolve() / DRAFTS_DIRNAME
    out: list[Path] = []
    for raw in extra_paths:
        text = str(raw)
        if "://" in text:
            raise CuratorError(f"extra source must be a local file, not a URL: {text}")
        path = Path(text).expanduser()
        if path.suffix.lower() not in EXTRA_SUFFIXES:
            raise CuratorError(
                f"extra source must be a .md or .txt file: {text}"
            )
        if not path.is_file():
            raise CuratorError(f"extra source not found: {text}")
        try:
            path.resolve().relative_to(drafts)
        except ValueError:
            pass
        else:
            raise CuratorError(f"extra source is inside {DRAFTS_DIRNAME}/: {text}")
        out.append(path)
    return out


def _slug(name: str) -> str:
    stem = Path(name).stem
    cleaned = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
    return cleaned or "source"


def stage_curation_inputs(
    candidate_root: Union[str, Path],
    extra_paths: Sequence[Union[str, Path]],
    work_dir: Union[str, Path],
) -> list[StagedSource]:
    """Copy every source into ``<work_dir>/input/sources/`` and write the index.

    Sources, in order: the root context files that exist, the filesystem
    evidence sources (DOCX files are extracted to text; one that cannot be
    read is noted in the index and skipped), then the extra files. Only
    local files are read; ``_drafts/`` is never scanned.
    """
    root = Path(candidate_root)
    work = Path(work_dir)
    extras = validate_extra_paths(root, extra_paths)
    sources_dir = work / INPUT_DIRNAME / SOURCES_DIRNAME
    sources_dir.mkdir(parents=True, exist_ok=True)

    staged: list[StagedSource] = []
    skipped: list[str] = []

    def add(original: str, filename: str, text: str) -> None:
        relpath = f"{INPUT_DIRNAME}/{SOURCES_DIRNAME}/{len(staged) + 1:03d}_{_slug(filename)}.md"
        (work / relpath).write_text(text, encoding="utf-8")
        staged.append(StagedSource(staged=relpath, original=original))

    for filename in ROOT_SOURCE_FILES:
        path = root / filename
        if not path.is_file():
            continue
        original = f"candidate_context/{filename}"
        try:
            add(original, filename, path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            skipped.append(f"{original}: {exc}")

    for record in list_filesystem_evidence_sources(root):
        original = f"candidate_context/{record.absolute_path.relative_to(root).as_posix()}"
        try:
            text = load_filesystem_evidence_text(record)
        except Exception as exc:  # DOCX libraries raise many exception types
            skipped.append(f"{original}: {type(exc).__name__}: {exc}")
            continue
        add(original, record.name, text)

    for path in extras:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            skipped.append(f"{path}: {exc}")
            continue
        add(str(path), path.name, text)

    lines = [
        "# Staged sources",
        "",
        "| Staged path | Original |",
        "| --- | --- |",
        *(f"| {s.staged} | {s.original} |" for s in staged),
        "",
    ]
    if skipped:
        lines += ["## Skipped sources", "", *(f"- {item}" for item in skipped), ""]
    (work / SOURCES_INDEX_RELPATH).write_text("\n".join(lines), encoding="utf-8")
    return staged


# ---- citation enforcement --------------------------------------------


def _entry_is_cited(entry: str, staged: set[str]) -> bool:
    paths: list[str] = []
    for match in _CITATION_RE.finditer(entry):
        paths += [p.strip().strip("`") for p in match.group(1).split(",") if p.strip()]
    return bool(paths) and all(p in staged for p in paths)


def enforce_citations(
    text: str, staged_paths: Sequence[str]
) -> tuple[str, list[str]]:
    """Split a draft into kept text and bullet entries lacking a valid source.

    An entry is a bullet line plus the indented continuation lines under
    it. It is kept only when it carries at least one ``[source: <path>]``
    citation and every cited path is in ``staged_paths``. Non-bullet lines
    (headings, prose) are always kept. Returns ``(kept_text, uncited)``
    where each ``uncited`` item is the entry's full text.
    """
    staged = set(staged_paths)
    lines = text.splitlines()
    kept: list[str] = []
    uncited: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not _BULLET_RE.match(line):
            kept.append(line)
            i += 1
            continue
        entry = [line]
        i += 1
        while (
            i < len(lines)
            and lines[i].strip()
            and lines[i][:1].isspace()
            and not _BULLET_RE.match(lines[i])
        ):
            entry.append(lines[i])
            i += 1
        block = "\n".join(entry)
        if _entry_is_cited(block, staged):
            kept.extend(entry)
        else:
            uncited.append(block)
    kept_text = "\n".join(kept)
    if text.endswith("\n"):
        kept_text += "\n"
    return kept_text, uncited


# ---- worker launch ----------------------------------------------------


def _create_work_dir(runs_root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    runs_root.mkdir(parents=True, exist_ok=True)
    for suffix in ("", *(f"-{n}" for n in range(2, 100))):
        work = runs_root / f"{WORK_DIR_PREFIX}{stamp}{suffix}"
        try:
            work.mkdir()
        except FileExistsError:
            continue
        return work
    raise CuratorError(f"cannot create a work directory under {runs_root}")


def _run_worker(argv: list[str], work_dir: Path, prompt_text: str) -> Optional[str]:
    """Run the worker to completion; return an error message or ``None``."""
    timeout = claude_worker._claude_timeout_seconds()
    grace = claude_worker.CLAUDE_TIMEOUT_KILL_GRACE_SECONDS
    try:
        with (work_dir / RUN_LOG_FILENAME).open("a", encoding="utf-8") as log:
            log.write(
                f"{claude_worker._claude_isolation_summary(claude_isolation_from_env())}\n"
                f"$ {' '.join(argv)}  (cwd={work_dir})\n"
            )
            log.flush()
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=str(work_dir),
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **claude_worker._popen_group_kwargs(),
                )
            except FileNotFoundError:
                return f"claude binary not found: {argv[0]}"
            except OSError as exc:
                return f"failed to launch {argv[0]}: {exc}"
            stdin_thread: Optional[threading.Thread] = None
            try:
                if process.stdin is not None:
                    stdin_thread = threading.Thread(
                        target=claude_worker._feed_stdin,
                        args=(process.stdin, prompt_text.encode("utf-8")),
                        daemon=True,
                    )
                    stdin_thread.start()
                try:
                    returncode = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    claude_worker._signal_process_group(process, "SIGTERM")
                    try:
                        process.wait(timeout=grace)
                        running = False
                    except subprocess.TimeoutExpired:
                        running = True
                    # Kill whatever the CLI left behind, then reap it if needed.
                    claude_worker._signal_process_group(process, "SIGKILL")
                    if running:
                        process.wait()
                    seconds = claude_worker._format_seconds(timeout or 0)
                    return f"claude timed out after {seconds}s"
            finally:
                if stdin_thread is not None:
                    stdin_thread.join(timeout=claude_worker.STDIN_WRITER_JOIN_SECONDS)
    except OSError as exc:
        return f"failed to write run log: {exc}"
    if returncode != 0:
        return f"claude exited with code {returncode}; see {work_dir / RUN_LOG_FILENAME}"
    return None


def _read_outputs(work_dir: Path) -> dict[str, str]:
    out_dir = work_dir / OUTPUT_DIRNAME
    texts: dict[str, str] = {}
    missing: list[str] = []
    for name in DRAFT_FILENAMES:
        path = out_dir / name
        if path.is_symlink() or not path.is_file():
            missing.append(name)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            missing.append(name)
            continue
        if not text.strip():
            missing.append(name)
            continue
        texts[name] = text
    if missing:
        raise CuratorError(
            f"worker did not produce output/{', output/'.join(missing)}"
        )
    return texts


def _placeholder_outputs() -> dict[str, str]:
    note = (
        "Dry run: no worker was launched and nothing was curated. "
        "Run the curator without --dry-run to draft this file.\n"
    )
    return {
        EVIDENCE_DRAFT_FILENAME: f"# Evidence bank draft\n\n{note}",
        PROFILE_DRAFT_FILENAME: f"# Candidate profile draft\n\n{note}",
        OPEN_QUESTIONS_FILENAME: f"# Open questions\n\n{note}",
    }


def _apply_citation_rules(
    texts: dict[str, str], staged_paths: Sequence[str]
) -> dict[str, str]:
    """Drop uncited entries from the evidence and profile drafts into open questions."""
    moved: list[str] = []
    out = dict(texts)
    for name in (EVIDENCE_DRAFT_FILENAME, PROFILE_DRAFT_FILENAME):
        kept, uncited = enforce_citations(texts[name], staged_paths)
        out[name] = kept
        moved += [f"{entry}\n  (from {name}: no valid source citation)" for entry in uncited]
    if moved:
        questions = out[OPEN_QUESTIONS_FILENAME].rstrip("\n")
        out[OPEN_QUESTIONS_FILENAME] = (
            f"{questions}\n\n## Entries without a valid source\n\n"
            + "\n".join(moved)
            + "\n"
        )
    return out


# ---- entry point ------------------------------------------------------


def curate(
    candidate_root: Union[str, Path],
    runs_root: Union[str, Path],
    extra_paths: Sequence[Union[str, Path]] = (),
    dry_run: bool = False,
) -> CurationResult:
    """Stage sources, run the worker and write the drafts under ``_drafts/``.

    ``dry_run`` (or ``JOBAPPLY_CLAUDE_DRY_RUN``) stages the inputs and
    writes placeholder drafts without launching anything. Failures are
    reported on the returned result and write no drafts.
    """
    root = Path(candidate_root)
    result = CurationResult()
    try:
        extras = validate_extra_paths(root, extra_paths)
        result.work_dir = work_dir = _create_work_dir(Path(runs_root))
        (work_dir / OUTPUT_DIRNAME).mkdir()
        staged = stage_curation_inputs(root, extras, work_dir)
        try:
            prompt_text, _source = read_effective(
                get_prompt_definition(PROMPT_ID_EVIDENCE_CURATION)
            )
        except PromptHarnessError as exc:
            raise CuratorError(str(exc)) from exc
        (work_dir / PROMPT_RELPATH).write_text(prompt_text, encoding="utf-8")

        if dry_run or claude_worker.is_dry_run():
            outputs = _placeholder_outputs()
        else:
            provider = get_provider(CLAUDE_CODE_PROVIDER_ID)
            if provider is None:
                raise CuratorError("claude_code provider is not registered")
            argv = provider.build_argv(
                resolve_binary(provider), claude_worker._permission_mode()
            ) + claude_worker._extra_args()
            error = _run_worker(argv, work_dir, prompt_text)
            if error:
                raise CuratorError(error)
            outputs = _apply_citation_rules(
                _read_outputs(work_dir), [s.staged for s in staged]
            )
        result.draft_paths = [
            write_draft(root, name, outputs[name]) for name in DRAFT_FILENAMES
        ]
    except CuratorError as exc:
        result.error = str(exc)
        result.draft_paths = []
    return result
