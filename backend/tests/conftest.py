from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

# Tests never render a DOCX with LibreOffice to count pages: it is slow and
# depends on what the machine has installed. Tests of the page counter set
# this themselves.
os.environ.setdefault("JOBAPPLY_MEASURE_PAGES", "off")

# Ensure the backend package is importable when pytest is run from any cwd.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# No test may read or write the operator's real data: the default data folder is
# an empty one. Tests that need files point the specific variable at their own.
os.environ["JOBAPPLY_DATA_ROOT"] = tempfile.mkdtemp(prefix="jobapply-test-data-")
# No test may read the operator's real application profile: the fixed resume
# facts (``app.resume_facts``) are off unless a test turns them on.
os.environ["JOBAPPLY_RESUME_FACTS"] = "off"
# Nor does a test start LibreOffice to make a PDF, unless it asks to.
os.environ["JOBAPPLY_RESUME_PDF"] = "off"


@pytest.fixture()
def client() -> Iterator:
    """Return a fresh TestClient backed by a temporary SQLite file.

    Each test gets a clean DB so tests do not leak state into each other.
    """
    from fastapi.testclient import TestClient

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["JOBAPPLY_DATABASE_URL"] = f"sqlite:///{tmp.name}"
    # Default the filesystem master-resume discovery root to a fresh empty
    # directory so tests don't pick up the repo's real
    # ``candidate_context/master_resumes/`` folder. Tests that exercise
    # discovery override this with their own root via monkeypatch.
    master_resumes_dir = tempfile.mkdtemp(prefix="jobapply-master-resumes-")
    os.environ["JOBAPPLY_MASTER_RESUMES_ROOT"] = master_resumes_dir

    # Reload modules so the engine picks up the new env var.
    for mod_name in [
        "app.main",
        "app.routers.admin_local_llm",
        "app.routers.activity",
        "app.routers.application_form",
        "app.routers.apply_kit",
        "app.apply_kit",
        "app.routers.applications",
        "app.routers.application_tracking",
        "app.cover_letter",
        "app.routers.captures",
        "app.routers.company_roles",
        "app.routers.fit_batch",
        "app.company_roles",
        "app.introductions",
        "app.board_finder",
        "app.routers.introductions",
        "app.inbox_shortlist",
        "app.routers.inbox_shortlist",
        "app.fit_batch",
        "app.routers.evidence_banks",
        "app.routers.evidence_sources",
        "app.routers.files",
        "app.routers.gmail",
        "app.routers.jobs",
        "app.routers.llm_providers",
        "app.routers.local_llm",
        "app.routers.master_resumes",
        "app.routers.prompts",
        "app.routers.resume_versions",
        "app.routers.runs",
        "app.routers.settings",
        "app.routers",
        "app.prompt_harness",
        "app.run_directory",
        "app.evidence_source_discovery",
        "app.master_resume_discovery",
        "app.file_import",
        "app.local_reset",
        "app.run_import",
        "app.claude_worker",
        "app.preflight",
        "app.llm_providers",
        "app.local_llm_diagnostics",
        "app.local_llm",
        "app.gmail_client",
        "app.settings",
        "app.schemas",
        "app.models",
        "app.db",
        "app",
    ]:
        sys.modules.pop(mod_name, None)

    from app.main import app  # noqa: E402  (deliberate post-env import)

    # Preflight defaults to the Claude CLI. No test may reach it by accident,
    # so every fresh DB starts on the deterministic provider; a test that
    # needs the default deletes this row or PUTs ``claude_code`` with a fake
    # binary installed.
    from app.settings import set_preflight_provider

    set_preflight_provider("deterministic")

    with TestClient(app) as c:
        yield c

    try:
        os.unlink(tmp.name)
    except FileNotFoundError:
        pass
    import shutil

    shutil.rmtree(master_resumes_dir, ignore_errors=True)


@pytest.fixture()
def git_ignores():
    """Ask git itself whether the repository's own rules ignore a path."""
    import subprocess

    repo = ROOT.parent
    if not (repo / ".git").exists():
        pytest.skip("not a git checkout")

    def ignored(path: str) -> bool:
        # Only the committed rules count, not one developer's own exclude file.
        found = subprocess.run(
            ["git", "check-ignore", "-v", "--no-index", path], cwd=repo, capture_output=True, text=True
        )
        return found.returncode == 0 and found.stdout.startswith(".gitignore:")

    return ignored
