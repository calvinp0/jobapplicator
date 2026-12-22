"""The public repository holds an invented person, and private data stays out."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import application_form, master_resume_discovery, resume_facts, tailoring_defaults  # noqa: F401
from app.resume_export import discover_candidate_name

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples" / "candidate_context"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_the_example_person_is_complete():
    assert discover_candidate_name(EXAMPLES) == "Maya Lindqvist"
    profile = application_form.load_profile(EXAMPLES / "application_profile.json")
    assert profile["personal"]["email"].endswith("@example.com")
    resumes = master_resume_discovery.list_filesystem_master_resumes(EXAMPLES / "master_resumes")
    assert [r.name for r in resumes] == ["resume_content.md"]


def test_no_private_folder_is_tracked():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    check = _load("check_private")
    assert [f for f in tracked.splitlines() if check.PRIVATE_PATHS.search(f)] == []


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    check = _load("check_private")
    root = tmp_path / "repo"
    root.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *args],
            cwd=root, check=True, capture_output=True, env=env,
        )

    def commit(name, text, message="change"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        git("add", "-A")
        git("commit", "-m", message)

    git("init", "-b", "main")
    commit("a.txt", "start\n")
    git("tag", "base")
    monkeypatch.setattr(check, "ROOT", root)
    terms = tmp_path / "terms.txt"
    terms.write_text("# mine\nSecret Employer\n")

    def run(*extra):
        return check.main(["--range", "base..HEAD", "--terms", str(terms), *extra])

    return commit, git, run


def test_a_clean_range_passes(repo, capsys):
    commit, _, run = repo
    commit("b.txt", "nothing here\n")
    assert run() == 0
    assert "Nothing private found" in capsys.readouterr().out


@pytest.mark.parametrize(
    "name, text, message, expected",
    [
        ("b.txt", "worked at secret employer\n", "change", "private term 1: b.txt"),
        ("b.txt", "key = GOCSPX-" + "a" * 28 + "\n", "change", "Google client secret: b.txt"),
        ("candidate_context/me.md", "hello\n", "change", "private file: candidate_context/me.md"),
        ("b.txt", "fine\n", "Mention Secret Employer", "private term 1: (commit message)"),
    ],
)
def test_private_things_are_found_but_not_printed(repo, capsys, name, text, message, expected):
    commit, _, run = repo
    commit(name, text, message)
    assert run() == 1
    out = capsys.readouterr().out
    assert expected in out
    assert "Secret Employer" not in out and "GOCSPX" not in out


def test_something_added_then_removed_is_still_found(repo, capsys):
    commit, _, run = repo
    commit("b.txt", "Secret Employer\n")
    commit("b.txt", "clean\n")
    assert run() == 1
    assert run("--tree", "HEAD") == 0


def test_a_change_made_inside_a_merge_is_found(repo, capsys):
    commit, git, run = repo
    git("checkout", "-b", "side")
    commit("side.txt", "side\n")
    git("checkout", "main")
    commit("main.txt", "main\n")
    git("merge", "--no-commit", "--no-ff", "side")
    commit("side.txt", "Secret Employer\n", "merge")
    assert run() == 1


def test_the_demo_can_be_seeded(tmp_path):
    env = {**os.environ, "JOBAPPLY_DATA_ROOT": str(tmp_path / "data"), "JOBAPPLY_FRESH_DATA": "1"}
    env.pop("JOBAPPLY_DATABASE_URL", None)
    env.pop("JOBAPPLY_MASTER_RESUMES_ROOT", None)
    command = 'source scripts/data_root.sh && "$PY" scripts/seed_demo_data.py && "$PY" scripts/seed_demo_data.py'
    result = subprocess.run(
        ["bash", "-c", command], cwd=ROOT, env={**env, "PY": sys.executable}, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert "Demo data already exists." in result.stdout
    assert (tmp_path / "data" / "runs" / "demo-run-0001" / "output" / "tailored_resume.docx").is_file()
    assert (tmp_path / "data" / "candidate_context" / "candidate_profile.md").is_file()
