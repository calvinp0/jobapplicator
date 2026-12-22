"""Private data lives in one folder, outside the public checkout."""

from pathlib import Path

import pytest

from app import data_root as dr
from app import (
    evidence_source_discovery,
    gmail_client,
    local_reset,
    master_resume_discovery,
    prompt_harness,
    resume_export,
    run_directory,
)

SPECIFIC = (
    "JOBAPPLY_CANDIDATE_CONTEXT_ROOT",
    "JOBAPPLY_MASTER_RESUMES_ROOT",
    "JOBAPPLY_RUNS_ROOT",
    "JOBAPPLY_RESUME_VERSIONS_ROOT",
    "JOBAPPLY_EXPORTS_ROOT",
    "JOBAPPLY_BACKUPS_ROOT",
    "JOBAPPLY_PROMPT_OVERRIDES_ROOT",
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in SPECIFIC:
        monkeypatch.delenv(name, raising=False)


def _places() -> dict[str, Path]:
    return {
        "candidate_context": run_directory.default_candidate_context_root(),
        "candidate_context (evidence)": evidence_source_discovery.default_candidate_context_root(),
        "candidate_context/master_resumes": master_resume_discovery.default_master_resumes_root(),
        "candidate_context/exports": resume_export.default_exports_root(),
        "candidate_context/settings/prompt_overrides": prompt_harness.default_prompt_overrides_root(),
        "candidate_context/gmail/token.json": gmail_client._default_token_path(),
        "runs": run_directory.default_runs_root(),
        "resume_versions": run_directory.default_resume_versions_root(),
        "backups/database": local_reset._backups_dir(),
        "jobapply.db": dr.default_database_path(),
    }


def test_every_private_location_follows_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_DATA_ROOT", str(tmp_path))
    for name, path in _places().items():
        assert path == tmp_path / name.split(" ")[0], name


def test_a_plain_checkout_keeps_its_old_locations(monkeypatch):
    monkeypatch.delenv("JOBAPPLY_DATA_ROOT")
    root = Path(__file__).resolve().parents[2]
    assert run_directory.default_runs_root() == root / "runs"
    assert run_directory.default_candidate_context_root() == root / "candidate_context"
    assert dr.default_database_path() == root / "backend" / "jobapply.db"


def test_a_specific_variable_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("JOBAPPLY_RUNS_ROOT", str(tmp_path / "elsewhere"))
    assert run_directory.default_runs_root() == tmp_path / "elsewhere"


def test_runtime_prompts_are_code_and_stay_in_the_checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("JOBAPPLY_RUNTIME_PROMPTS_ROOT", raising=False)
    assert run_directory.default_runtime_prompts_root() == dr.project_root() / "runtime_prompts"


def test_a_relative_token_path_does_not_depend_on_the_working_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_DATA_ROOT", str(tmp_path))
    assert dr.resolve_in_data_root("candidate_context/gmail/token.json") == (
        tmp_path / "candidate_context" / "gmail" / "token.json"
    )
    assert dr.resolve_in_data_root("/abs/token.json") == Path("/abs/token.json")


def test_paths_are_shown_relative_to_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_DATA_ROOT", str(tmp_path))
    assert dr.display_path(tmp_path / "runs" / "a") == "runs/a"
    assert dr.display_path(Path("/nowhere/x")) == "/nowhere/x"
