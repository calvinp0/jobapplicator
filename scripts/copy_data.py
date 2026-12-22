"""Copy JobApply's private data to another folder and check the copy.

    python scripts/copy_data.py ~/jobapply-data            # says what it would do
    python scripts/copy_data.py ~/jobapply-data --copy

The source is only read. The database is copied with SQLite's own backup, so
it is consistent, and the full paths stored in it are changed to the new
folder. ``--stored-as /data`` stores another prefix, for a copy that will be
mounted somewhere else (a container). Every copied file is compared by
checksum, and every stored path must exist in the copy.

Stop the app first, or anything it writes during the copy may be missed.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("candidate_context", "runs", "resume_versions", "exports", "application_files", "backups")
DATABASE = "jobapply.db"
# Every column that stores full paths. ``leftovers`` finds any this misses.
PATH_COLUMNS = (
    ("claude_runs", "run_dir"),
    ("resume_versions", "docx_path"),
    ("resume_versions", "pdf_path"),
    ("resume_versions", "suggestion_review_state"),
)
ACTIVE = ("running", "queued", "pending")


class CopyError(Exception):
    """A reason to stop, shown to the user as is."""


@dataclass
class Source:
    root: Path
    database: Path
    # Files that replace the copied tree's own: ``relative path -> source``.
    overrides: dict[str, Path] = field(default_factory=dict)


def checkout_source(root: Path) -> Source:
    """A plain checkout, whose database and live Gmail token sit in backend/."""
    source = Source(root, root / "backend" / DATABASE)
    if not source.database.is_file():
        source.database = root / DATABASE
    token = root / "backend" / "candidate_context" / "gmail" / "token.json"
    if token.is_file():
        source.overrides["candidate_context/gmail/token.json"] = token
    return source


def files_to_copy(source: Source) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for folder in FOLDERS:
        base = source.root / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_symlink():
                    raise CopyError(f"{path} is a link; copy what it points to by hand.")
                if path.is_file():
                    found[path.relative_to(source.root).as_posix()] = path
    found.update(source.overrides)
    return found


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _tables(db: sqlite3.Connection) -> list[str]:
    return [r[0] for r in db.execute("select name from sqlite_master where type='table' order by name")]


def row_counts(path: Path) -> dict[str, int]:
    db = _connect(path)
    try:
        return {t: db.execute(f'select count(*) from "{t}"').fetchone()[0] for t in _tables(db)}
    finally:
        db.close()


def active_runs(path: Path) -> int:
    db = _connect(path)
    try:
        if "claude_runs" not in _tables(db):
            return 0
        marks = ",".join("?" * len(ACTIVE))
        return db.execute(f"select count(*) from claude_runs where status in ({marks})", ACTIVE).fetchone()[0]
    finally:
        db.close()


def copy_database(source: Path, target: Path, old_root: str, new_root: str) -> int:
    """Copy the database, move its stored paths, and return how many moved."""
    src, dst = _connect(source), sqlite3.connect(target)
    changed = 0
    try:
        src.backup(dst)
        tables = _tables(dst)
        for table, column in PATH_COLUMNS:
            if table in tables:
                changed += dst.execute(
                    f'update "{table}" set "{column}" = replace("{column}", ?, ?) '
                    f'where instr("{column}", ?) > 0',
                    (old_root + "/", new_root + "/", old_root + "/"),
                ).rowcount
        dst.commit()
    finally:
        src.close()
        dst.close()
    return changed


def leftovers(path: Path, old_root: str) -> list[str]:
    """``table.column`` for each column that still names the old folder."""
    db = _connect(path)
    try:
        return [
            f"{table}.{column[1]}"
            for table in _tables(db)
            for column in db.execute(f'pragma table_info("{table}")').fetchall()
            if db.execute(
                f'select 1 from "{table}" where instr(cast("{column[1]}" as text), ?) > 0 limit 1',
                (old_root + "/",),
            ).fetchone()
        ]
    finally:
        db.close()


def missing_paths(path: Path, target: Path, stored_root: str) -> list[str]:
    """Stored run folders and resume files that the copy does not have."""
    db = _connect(path)
    try:
        tables = _tables(db)
        missing = []
        for table, column in PATH_COLUMNS[:3]:
            if table not in tables:
                continue
            for (value,) in db.execute(f'select "{column}" from "{table}" where "{column}" is not null'):
                if value.startswith(stored_root + "/") and not (target / value[len(stored_root) + 1 :]).exists():
                    missing.append(value)
        return missing
    finally:
        db.close()


def paths_elsewhere(path: Path, root: str) -> list[str]:
    """Stored full paths outside ``root``: the copy cannot take these along."""
    db = _connect(path)
    try:
        tables = _tables(db)
        return [
            value
            for table, column in PATH_COLUMNS[:3]
            if table in tables
            for (value,) in db.execute(f'select "{column}" from "{table}" where "{column}" like \'/%\'')
            if not value.startswith(root + "/")
        ]
    finally:
        db.close()


def copy(source: Source, target: Path, stored_as: str) -> dict[str, int]:
    files = files_to_copy(source)
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    for name, path in files.items():
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    old_root = str(source.root)
    already_missing = len(missing_paths(source.database, source.root, old_root))
    database = target / DATABASE
    moved = copy_database(source.database, database, old_root, stored_as)

    different = [name for name, path in files.items() if digest(path) != digest(target / name)]
    if different:
        raise CopyError(f"{len(different)} files differ from the original, e.g. {different[0]}. Is the app still running?")
    if row_counts(source.database) != row_counts(database):
        raise CopyError("The database changed during the copy. Stop the app and try again.")
    if stored_as != old_root and (left := leftovers(database, old_root)):
        raise CopyError(f"These columns still name the old folder: {', '.join(left)}.")
    missing = missing_paths(database, target, stored_as)
    if len(missing) > already_missing:
        raise CopyError(f"{len(missing)} stored paths are not in the copy, e.g. {missing[0]}.")
    return {"files": len(files), "paths_moved": moved, "rows": sum(row_counts(database).values())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", type=Path)
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT, help="a checkout or a data folder")
    parser.add_argument("--stored-as", help="the path the copy will be used from, if not the target")
    parser.add_argument("--copy", action="store_true", help="make the copy; without it nothing is written")
    args = parser.parse_args(argv)

    source = checkout_source(args.source.expanduser().resolve())
    target = args.target.expanduser().resolve()
    stored_as = (args.stored_as or str(target)).rstrip("/")
    try:
        if not source.database.is_file():
            raise CopyError(f"No {DATABASE} under {source.root}.")
        if target == source.root or source.root in target.parents:
            raise CopyError("The target must be outside the source folder.")
        if target.exists() and any(target.iterdir()):
            raise CopyError(f"{target} is not empty. Nothing was changed.")
        if active := active_runs(source.database):
            raise CopyError(f"{active} runs are in progress. Wait for them to finish.")
        if not args.copy:
            files = files_to_copy(source)
            size = sum(p.stat().st_size for p in files.values()) + source.database.stat().st_size
            print(f"Would copy {len(files)} files and the database ({size / 1e6:.0f} MB)")
            print(f"  from {source.root}\n  to   {target}\n  with stored paths under {stored_as}")
            print("Nothing was written. Add --copy to do it.")
            return 0
        result = copy(source, target, stored_as)
    except CopyError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Copied and checked {result['files']} files and {result['rows']} database rows to {target}.")
    print(f"Changed {result['paths_moved']} stored paths. The original is untouched.")
    if elsewhere := paths_elsewhere(target / DATABASE, stored_as):
        print(f"Warning: {len(elsewhere)} stored paths are outside {source.root} and were left as they are, e.g. {elsewhere[0]}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
