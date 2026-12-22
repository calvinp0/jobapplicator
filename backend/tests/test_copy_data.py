"""``scripts/copy_data.py``: the copy is complete, and the original untouched."""

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "copy_data.py"


@pytest.fixture()
def script():
    spec = importlib.util.spec_from_file_location("copy_data", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["copy_data"] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("copy_data", None)


@pytest.fixture()
def checkout(tmp_path):
    root = tmp_path / "checkout"
    (root / "runs" / "r1" / "output").mkdir(parents=True)
    (root / "runs" / "r1" / "output" / "resume.docx").write_bytes(b"docx")
    (root / "candidate_context" / "gmail").mkdir(parents=True)
    (root / "candidate_context" / "gmail" / "token.json").write_text("old")
    (root / "backend" / "candidate_context" / "gmail").mkdir(parents=True)
    (root / "backend" / "candidate_context" / "gmail" / "token.json").write_text("live")
    db = sqlite3.connect(root / "backend" / "jobapply.db")
    db.execute("create table claude_runs (id text, run_dir text, status text)")
    db.execute(
        "create table resume_versions (id text, docx_path text, pdf_path text, suggestion_review_state text)"
    )
    run = root / "runs" / "r1"
    db.execute("insert into claude_runs values ('r1', ?, 'imported')", (str(run),))
    state = json.dumps({"working_resume_docx_path": str(run / "output" / "resume.docx")})
    db.execute(
        "insert into resume_versions values ('v1', ?, null, ?)", (str(run / "output" / "resume.docx"), state)
    )
    db.commit()
    db.close()
    return root


def _value(database: Path, sql: str):
    db = sqlite3.connect(database)
    try:
        return db.execute(sql).fetchone()[0]
    finally:
        db.close()


def _set(root: Path, sql: str) -> None:
    db = sqlite3.connect(root / "backend" / "jobapply.db")
    db.execute(sql)
    db.commit()
    db.close()


def test_without_copy_nothing_is_written(script, checkout, tmp_path, capsys):
    target = tmp_path / "data"
    assert script.main([str(target), "--source", str(checkout)]) == 0
    assert not target.exists()
    assert "Nothing was written" in capsys.readouterr().out


def test_the_copy_has_the_files_the_live_token_and_the_new_paths(script, checkout, tmp_path):
    target = tmp_path / "data"
    before = script.digest(checkout / "backend" / "jobapply.db")
    assert script.main([str(target), "--source", str(checkout), "--copy"]) == 0
    assert (target / "runs/r1/output/resume.docx").read_bytes() == b"docx"
    assert (target / "candidate_context/gmail/token.json").read_text() == "live"
    database = target / "jobapply.db"
    assert _value(database, "select run_dir from claude_runs") == str(target / "runs" / "r1")
    state = json.loads(_value(database, "select suggestion_review_state from resume_versions"))
    assert state["working_resume_docx_path"] == str(target / "runs/r1/output/resume.docx")
    assert target.stat().st_mode & 0o077 == 0
    assert script.digest(checkout / "backend" / "jobapply.db") == before


def test_a_container_path_can_be_stored(script, checkout, tmp_path):
    target = tmp_path / "data"
    assert script.main([str(target), "--source", str(checkout), "--stored-as", "/data", "--copy"]) == 0
    assert _value(target / "jobapply.db", "select run_dir from claude_runs") == "/data/runs/r1"


def test_a_data_folder_can_be_copied_again(script, checkout, tmp_path):
    first, second = tmp_path / "data", tmp_path / "second"
    assert script.main([str(first), "--source", str(checkout), "--copy"]) == 0
    assert script.main([str(second), "--source", str(first), "--copy"]) == 0
    assert _value(second / "jobapply.db", "select run_dir from claude_runs") == str(second / "runs" / "r1")


@pytest.mark.parametrize(
    "change, message",
    [
        ("update claude_runs set status = 'running'", "in progress"),
        ("create table notes as select run_dir || '/x' as body from claude_runs", "notes.body"),
        ("insert into claude_runs select 'r2', run_dir || '/gone', 'failed' from claude_runs", None),
    ],
)
def test_it_stops_on_trouble_but_not_on_files_already_gone(script, checkout, tmp_path, capsys, change, message):
    _set(checkout, change)
    code = script.main([str(tmp_path / "data"), "--source", str(checkout), "--copy"])
    assert code == (1 if message else 0)
    if message:
        assert message in capsys.readouterr().err


def test_a_folder_with_something_in_it_is_refused(script, checkout, tmp_path):
    target = tmp_path / "data"
    target.mkdir()
    (target / "mine.txt").write_text("keep")
    assert script.main([str(target), "--source", str(checkout), "--copy"]) == 1
    assert [p.name for p in target.iterdir()] == ["mine.txt"]


def test_it_says_when_a_stored_path_is_somewhere_else(script, checkout, tmp_path, capsys):
    target = str(tmp_path / "data")
    assert script.main([target, "--source", str(checkout), "--copy"]) == 0
    assert "Warning" not in capsys.readouterr().out
    db = sqlite3.connect(checkout / "backend" / "jobapply.db")
    db.execute("insert into claude_runs values ('r2', '/old/place/runs/r2', 'imported')")
    db.commit()
    db.close()
    assert script.main([target + "2", "--source", str(checkout), "--copy"]) == 0
    assert "1 stored paths are outside" in capsys.readouterr().out
