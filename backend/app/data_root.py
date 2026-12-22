"""Where the user's private data lives.

The code is public; the data is not. ``JOBAPPLY_DATA_ROOT`` names one folder
that holds all of it::

    <data root>/jobapply.db
    <data root>/candidate_context/
    <data root>/runs/
    <data root>/resume_versions/
    <data root>/exports/
    <data root>/application_files/
    <data root>/backups/

Each part still has its own variable (``JOBAPPLY_RUNS_ROOT`` and so on), which
wins over the shared folder. Without ``JOBAPPLY_DATA_ROOT`` everything stays
where a plain checkout keeps it: the project folder, and the database in
``backend/``.
"""

from __future__ import annotations

import os
from pathlib import Path

DATA_ROOT_ENV = "JOBAPPLY_DATA_ROOT"
DATABASE_FILENAME = "jobapply.db"


def project_root() -> Path:
    """The checkout: code, runtime prompts and docs."""
    # backend/app/data_root.py -> backend/app -> backend -> project root
    return Path(__file__).resolve().parents[2]


def configured_data_root() -> Path | None:
    value = os.environ.get(DATA_ROOT_ENV, "").strip()
    return Path(value).expanduser().resolve() if value else None


def data_root() -> Path:
    return configured_data_root() or project_root()


def data_path(env_name: str, *parts: str) -> Path:
    """``env_name``'s value when it is set, else ``parts`` under the data root."""
    explicit = os.environ.get(env_name, "").strip()
    return Path(explicit) if explicit else data_root().joinpath(*parts)


def default_database_path() -> Path:
    configured = configured_data_root()
    if configured is not None:
        return configured / DATABASE_FILENAME
    return project_root() / "backend" / DATABASE_FILENAME


def resolve_in_data_root(path: str | Path) -> Path:
    """A relative path is relative to the data root once one is configured.

    Without one it stays as given (relative to the server's working folder),
    which is where an existing install already keeps the file.
    """
    candidate = Path(path).expanduser()
    configured = configured_data_root()
    if candidate.is_absolute() or configured is None:
        return candidate
    return configured / candidate


def display_path(path: Path) -> str:
    """``path`` relative to the data or project folder when inside one."""
    resolved = Path(path).resolve()
    for root in (data_root(), project_root()):
        try:
            return str(resolved.relative_to(root.resolve()))
        except ValueError:
            continue
    return str(path)
