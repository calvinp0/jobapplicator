"""Tests for the evidence curator (``app.evidence_curator`` and
``scripts/curate_evidence.py``).

Every test works on an invented candidate-context tree under ``tmp_path``
with its own runs root, and launches only fake binaries (or the dry-run
path). Nothing here reads the repository's real ``candidate_context/``.
"""

from __future__ import annotations

import os
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app import evidence_curator as ec  # noqa: E402
import curate_evidence  # noqa: E402  (post-sys.path import)


DRAFTS = ("evidence_bank.draft.md", "candidate_profile.draft.md", "open_questions.md")


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path, monkeypatch):
    """Keep prompt overrides and worker env out of the tests' way."""
    monkeypatch.setenv("JOBAPPLY_PROMPT_OVERRIDES_ROOT", str(tmp_path / "no_overrides"))
    monkeypatch.setenv("JOBAPPLY_PROGRESS_HEARTBEAT_SECONDS", "0")
    for name in (
        "JOBAPPLY_CLAUDE_DRY_RUN",
        "JOBAPPLY_CLAUDE_BINARY",
        "JOBAPPLY_CLAUDE_TIMEOUT_SECONDS",
        "JOBAPPLY_CLAUDE_ISOLATED",
        "JOBAPPLY_CLAUDE_EXTRA_ARGS",
    ):
        monkeypatch.delenv(name, raising=False)


def _make_candidate_root(tmp_path: Path) -> Path:
    root = tmp_path / "candidate_context"
    (root / "project_notes").mkdir(parents=True)
    (root / "master_resumes").mkdir()
    (root / "evidence_bank.md").write_text(
        "# Evidence Bank\n\n- Invented fact kept by hand.\n", encoding="utf-8"
    )
    (root / "candidate_profile.md").write_text("# Profile\nTODO\n", encoding="utf-8")
    (root / "project_notes" / "pipeline.md").write_text(
        "# Pipeline\nBuilt the Acme demo pipeline and cut latency by 40%.\n",
        encoding="utf-8",
    )
    (root / "master_resumes" / "main.md").write_text(
        "# Resume\nLed nine engineers on the Acme demo.\n", encoding="utf-8"
    )
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _write_fake_binary(
    tmp_path: Path,
    *,
    exit_code: int = 0,
    sleep_seconds: float = 0.0,
    write_outputs: bool = True,
) -> Path:
    """An executable Python script imitating Claude Code for the curator.

    It records its argv, stdin and pid in the cwd, then writes the three
    outputs under ``output/``; the evidence draft holds one cited and one
    uncited entry.
    """
    binary = tmp_path / f"fake_claude_{exit_code}_{int(sleep_seconds)}_{int(write_outputs)}"
    body = textwrap.dedent(
        f"""\
        #!{sys.executable}
        import json, os, sys, time
        from pathlib import Path

        cwd = Path.cwd()
        (cwd / "argv.json").write_text(json.dumps(sys.argv), encoding="utf-8")
        (cwd / "pid.txt").write_text(str(os.getpid()), encoding="utf-8")
        (cwd / "stdin_received.txt").write_text(sys.stdin.read(), encoding="utf-8")
        if {sleep_seconds!r}:
            import subprocess
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(120)"]
            )
            (cwd / "child_pid.txt").write_text(str(child.pid), encoding="utf-8")
            time.sleep({sleep_seconds!r})
        if {write_outputs!r}:
            first = sorted(p.name for p in (cwd / "input" / "sources").iterdir())[0]
            out = cwd / "output"
            out.mkdir(parents=True, exist_ok=True)
            (out / "evidence_bank.draft.md").write_text(
                "# Evidence bank draft\\n\\n"
                "- Cut latency by 40% on the invented demo pipeline. "
                "[source: input/sources/" + first + "]\\n"
                "- Mentored a team of twelve invented interns.\\n",
                encoding="utf-8",
            )
            (out / "candidate_profile.draft.md").write_text(
                "# Profile draft\\n\\n"
                "- Worked on the invented Acme demo. [source: input/sources/" + first + "]\\n"
                "- Lives in an invented city.\\n",
                encoding="utf-8"
            )
            (out / "open_questions.md").write_text(
                "# Open questions\\n\\n- Which year was the demo shipped?\\n",
                encoding="utf-8",
            )
        sys.exit({exit_code})
        """
    )
    binary.write_text(body, encoding="utf-8")
    binary.chmod(0o755)
    return binary


# ---- dry run ---------------------------------------------------------


def test_dry_run_writes_only_three_drafts(tmp_path):
    root = _make_candidate_root(tmp_path)
    runs = tmp_path / "runs"
    before = _snapshot(root)

    result = ec.curate(root, runs, [], dry_run=True)

    assert result.error is None
    assert result.ok is True
    after = _snapshot(root)
    new = set(after) - set(before)
    assert new == {f"_drafts/{name}" for name in DRAFTS}
    for rel, data in before.items():
        assert after[rel] == data, f"{rel} changed"
    assert sorted(p.name for p in result.draft_paths) == sorted(DRAFTS)
    assert all(p.parent == (root / "_drafts").resolve() for p in result.draft_paths)
    assert result.work_dir.parent == runs
    assert (result.work_dir / "input" / "evidence_curation_prompt.md").is_file()


def test_dry_run_env_flag_launches_nothing(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    marker = tmp_path / "launched"
    binary = tmp_path / "must_not_run"
    binary.write_text(f"#!{sys.executable}\nopen({str(marker)!r}, 'w')\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")

    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)

    assert result.ok is True
    assert not marker.exists()


# ---- guarded writer --------------------------------------------------


@pytest.mark.parametrize(
    "filename",
    [
        "evidence_bank.md",
        "notes.md",
        "../evidence_bank.md",
        "_drafts/../evidence_bank.md",
        "sub/evidence_bank.draft.md",
    ],
)
def test_write_draft_refuses_names_outside_allowlist(tmp_path, filename):
    root = _make_candidate_root(tmp_path)
    before = _snapshot(root)
    with pytest.raises(ec.CuratorError):
        ec.write_draft(root, filename, "overwritten\n")
    assert _snapshot(root) == before


def test_write_draft_refuses_absolute_path(tmp_path):
    root = _make_candidate_root(tmp_path)
    real = root / "evidence_bank.md"
    before = real.read_bytes()
    with pytest.raises(ec.CuratorError):
        ec.write_draft(root, str(real), "overwritten\n")
    assert real.read_bytes() == before


def test_write_draft_refuses_drafts_symlink_escaping_directory(tmp_path):
    root = _make_candidate_root(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (root / "_drafts").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ec.CuratorError):
        ec.write_draft(root, "evidence_bank.draft.md", "x\n")
    assert list(outside.iterdir()) == []


def test_write_draft_refuses_drafts_symlink_to_candidate_root(tmp_path):
    root = _make_candidate_root(tmp_path)
    (root / "_drafts").symlink_to(root, target_is_directory=True)
    before = _snapshot(root)
    with pytest.raises(ec.CuratorError):
        ec.write_draft(root, "open_questions.md", "x\n")
    assert _snapshot(root) == before


def test_write_draft_refuses_draft_file_symlinked_to_real_file(tmp_path):
    root = _make_candidate_root(tmp_path)
    real = root / "evidence_bank.md"
    before = real.read_bytes()
    drafts = root / "_drafts"
    drafts.mkdir()
    (drafts / "evidence_bank.draft.md").symlink_to(real)
    with pytest.raises(ec.CuratorError):
        ec.write_draft(root, "evidence_bank.draft.md", "overwritten\n")
    assert real.read_bytes() == before


def test_write_draft_writes_inside_drafts(tmp_path):
    root = _make_candidate_root(tmp_path)
    path = ec.write_draft(root, "open_questions.md", "hello\n")
    assert path == (root / "_drafts" / "open_questions.md").resolve()
    assert path.read_text(encoding="utf-8") == "hello\n"


# ---- staging ---------------------------------------------------------


def test_stage_inputs_manifest_and_rejects_urls_and_missing_extras(tmp_path):
    root = _make_candidate_root(tmp_path)
    (root / "_drafts").mkdir()
    (root / "_drafts" / "evidence_bank.draft.md").write_text("old draft\n", encoding="utf-8")
    extra = tmp_path / "README.md"
    extra.write_text("# Invented project\nShips widgets.\n", encoding="utf-8")
    work = tmp_path / "work"
    (work / "input").mkdir(parents=True)

    staged = ec.stage_curation_inputs(root, [extra], work)

    index = (work / "input" / "sources_index.md").read_text(encoding="utf-8")
    originals = {s.original for s in staged}
    assert "candidate_context/candidate_profile.md" in originals
    assert "candidate_context/evidence_bank.md" in originals
    assert "candidate_context/project_notes/pipeline.md" in originals
    assert "candidate_context/master_resumes/main.md" in originals
    assert str(extra) in originals
    assert not any("_drafts" in o for o in originals)
    for s in staged:
        assert s.staged.startswith("input/sources/")
        assert (work / s.staged).is_file()
        assert s.staged in index
    names = [s.staged for s in staged]
    assert names == sorted(names)

    for bad in ("https://example.com/readme.md", str(tmp_path / "missing.md")):
        with pytest.raises(ec.CuratorError):
            ec.stage_curation_inputs(root, [bad], tmp_path / "work2")
    wrong_suffix = tmp_path / "paper.pdf"
    wrong_suffix.write_bytes(b"%PDF")
    with pytest.raises(ec.CuratorError):
        ec.stage_curation_inputs(root, [wrong_suffix], tmp_path / "work3")


def test_stage_inputs_extracts_docx_and_notes_broken_docx(tmp_path):
    from docx import Document

    root = _make_candidate_root(tmp_path)
    doc = Document()
    doc.add_paragraph("Invented Person resume: shipped the Acme demo.")
    doc.save(str(root / "master_resumes" / "good.docx"))
    (root / "master_resumes" / "broken.docx").write_bytes(b"not a zip")
    work = tmp_path / "work"
    (work / "input").mkdir(parents=True)

    staged = ec.stage_curation_inputs(root, [], work)

    good = [s for s in staged if s.original.endswith("good.docx")]
    assert len(good) == 1
    assert "shipped the Acme demo" in (work / good[0].staged).read_text(encoding="utf-8")
    assert not any(s.original.endswith("broken.docx") for s in staged)
    index = (work / "input" / "sources_index.md").read_text(encoding="utf-8")
    assert "broken.docx" in index and "skipped" in index.lower()


def test_stage_inputs_without_docx_needs_no_docx_reader(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    work = tmp_path / "work"
    (work / "input").mkdir(parents=True)

    def boom(*_a, **_k):
        raise AssertionError("docx reader called without a docx source")

    monkeypatch.setattr(
        "app.evidence_source_discovery._extract_docx_body_markdown", boom
    )
    ec.stage_curation_inputs(root, [], work)


# ---- citation enforcement -------------------------------------------


def test_enforce_citations_moves_uncited_and_unknown_citations():
    staged = ["input/sources/001_a.md", "input/sources/002_b.md"]
    text = (
        "# Evidence\n\n"
        "## Impact\n"
        "- Cited fact. [source: input/sources/001_a.md]\n"
        "- Two sources. [source: input/sources/001_a.md, input/sources/002_b.md]\n"
        "- No citation at all.\n"
        "- Cites a file that was never staged. [source: input/sources/999_x.md]\n"
        "- Wrapped entry first line\n"
        "  continues here [source: input/sources/002_b.md]\n"
        "- Wrapped uncited\n"
        "  continues without source\n"
    )
    kept, uncited = ec.enforce_citations(text, staged)

    assert "Cited fact." in kept and "Two sources." in kept
    assert "Wrapped entry first line" in kept
    assert "No citation at all." not in kept
    assert "999_x" not in kept
    assert "Wrapped uncited" not in kept
    assert "# Evidence" in kept and "## Impact" in kept
    joined = "\n".join(uncited)
    assert "No citation at all." in joined
    assert "999_x" in joined
    assert "Wrapped uncited" in joined and "continues without source" in joined
    assert len(uncited) == 3


# ---- worker path -----------------------------------------------------


def test_fake_worker_outputs_copied_and_uncited_fact_moved_to_open_questions(
    tmp_path, monkeypatch
):
    root = _make_candidate_root(tmp_path)
    binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))
    before = _snapshot(root)

    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)

    assert result.error is None, result.error
    assert result.ok is True
    after = _snapshot(root)
    assert set(after) - set(before) == {f"_drafts/{name}" for name in DRAFTS}
    for rel, data in before.items():
        assert after[rel] == data
    evidence = (root / "_drafts" / "evidence_bank.draft.md").read_text(encoding="utf-8")
    assert "Cut latency by 40%" in evidence
    assert "twelve invented interns" not in evidence
    questions = (root / "_drafts" / "open_questions.md").read_text(encoding="utf-8")
    assert "Which year was the demo shipped?" in questions
    assert "twelve invented interns" in questions
    profile = (root / "_drafts" / "candidate_profile.draft.md").read_text(encoding="utf-8")
    assert "Worked on the invented Acme demo." in profile
    assert "invented city" not in profile
    assert "Lives in an invented city." in questions

    import json

    argv = json.loads((result.work_dir / "argv.json").read_text(encoding="utf-8"))
    assert "--print" in argv
    assert "--setting-sources" in argv
    assert "--strict-mcp-config" in argv
    assert "--tools" in argv
    stdin_text = (result.work_dir / "stdin_received.txt").read_text(encoding="utf-8")
    assert stdin_text == (
        result.work_dir / "input" / "evidence_curation_prompt.md"
    ).read_text(encoding="utf-8")
    assert "isolation=on" in (result.work_dir / "run.log").read_text(encoding="utf-8")


def test_fake_worker_nonzero_exit_writes_no_drafts(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(_write_fake_binary(tmp_path, exit_code=3)))
    before = _snapshot(root)

    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)

    assert result.ok is False
    assert "3" in result.error
    assert result.draft_paths == []
    assert _snapshot(root) == before
    assert not (root / "_drafts").exists()


def test_fake_worker_missing_outputs_writes_no_drafts(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    monkeypatch.setenv(
        "JOBAPPLY_CLAUDE_BINARY", str(_write_fake_binary(tmp_path, write_outputs=False))
    )
    before = _snapshot(root)

    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)

    assert result.ok is False
    assert "evidence_bank.draft.md" in result.error
    assert _snapshot(root) == before


def test_missing_binary_reports_error(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(tmp_path / "does_not_exist"))
    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)
    assert result.ok is False
    assert "not found" in result.error
    assert not (root / "_drafts").exists()


def test_fake_worker_timeout_kills_process_and_writes_no_drafts(tmp_path, monkeypatch):
    root = _make_candidate_root(tmp_path)
    binary = _write_fake_binary(tmp_path, sleep_seconds=60)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))
    monkeypatch.setenv("JOBAPPLY_CLAUDE_TIMEOUT_SECONDS", "1")
    before = _snapshot(root)

    started = time.monotonic()
    result = ec.curate(root, tmp_path / "runs", [], dry_run=False)
    elapsed = time.monotonic() - started

    assert result.ok is False
    assert "timed out" in result.error
    assert elapsed < 30, "worker was not terminated promptly"
    assert _snapshot(root) == before
    pid = int((result.work_dir / "pid.txt").read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    # The whole process group is signalled, so children go too.
    child = int((result.work_dir / "child_pid.txt").read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


def test_curate_rejects_bad_extra_before_creating_work_dir(tmp_path):
    root = _make_candidate_root(tmp_path)
    runs = tmp_path / "runs"
    result = ec.curate(root, runs, ["https://example.com/x.md"], dry_run=True)
    assert result.ok is False
    assert "URL" in result.error or "url" in result.error.lower()
    assert not runs.exists() or list(runs.iterdir()) == []


# ---- script ----------------------------------------------------------


def test_script_dry_run_prints_draft_paths_and_manual_promotion_reminder(
    tmp_path, capsys
):
    root = _make_candidate_root(tmp_path)
    runs = tmp_path / "runs"
    before = _snapshot(root)

    rc = curate_evidence.main(
        [
            "--dry-run",
            "--candidate-context-root",
            str(root),
            "--runs-root",
            str(runs),
        ]
    )

    out = capsys.readouterr().out
    assert rc == 0
    for name in DRAFTS:
        assert str(root / "_drafts" / name) in out
    assert "Promotion is manual" in out
    assert set(_snapshot(root)) - set(before) == {f"_drafts/{n}" for n in DRAFTS}


def test_script_reports_failure_with_nonzero_exit(tmp_path, capsys):
    root = _make_candidate_root(tmp_path)
    rc = curate_evidence.main(
        [
            "--dry-run",
            "--candidate-context-root",
            str(root),
            "--runs-root",
            str(tmp_path / "runs"),
            "--extra",
            str(tmp_path / "missing.md"),
        ]
    )
    captured = capsys.readouterr()
    assert rc != 0
    assert "missing.md" in captured.err
    assert not (root / "_drafts").exists()
