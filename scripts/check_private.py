"""Look for private data in the commits about to be pushed.

    python scripts/check_private.py                 # origin/main..HEAD
    python scripts/check_private.py --range A..B
    python scripts/check_private.py --tree HEAD     # every file at a commit

Two things are looked for: secrets, by their shape, and the user's own terms
(names, phone, employers), one per line in ``private_terms.txt`` in the data
folder. The terms are private too, so they are never in this repository, and a
finding names the place but does not print the text.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS_FILENAME = "private_terms.txt"
SECRETS = {
    "Google client secret": r"GOCSPX-[A-Za-z0-9_-]{20,}",
    "Google API key": r"AIza[0-9A-Za-z_-]{35}",
    "Google token": r"\b1//0[A-Za-z0-9_-]{30,}|ya29\.[A-Za-z0-9_-]{30,}",
    "Anthropic key": r"sk-ant-[a-z0-9]+-[A-Za-z0-9_-]{30,}",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36}",
    "private key": r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
}
PRIVATE_PATHS = re.compile(
    r"^(?:backend/)?(?:candidate_context|exports|resume_versions|application_files|backups)/|^runs/(?!\.gitkeep$)|\.db$|(?:^|/)token\.json$"
)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True, errors="replace"
    ).stdout


def read_terms(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def patterns(terms: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    found = [(name, re.compile(p)) for name, p in SECRETS.items()]
    found += [(f"private term {n}", re.compile(re.escape(t), re.IGNORECASE)) for n, t in enumerate(terms, 1)]
    return found


def added_lines(commits: str):
    """``(commit, file, text)`` for each line the commits add, merges included."""
    commit = file = ""
    log = git("log", "--format=%x00%h", "-p", "-U0", "-m", "--first-parent", "--no-color", "--no-ext-diff", commits)
    if commits:
        log += git("log", "--format=%x00%h", "-p", "-U0", "--no-merges", "--no-color", "--no-ext-diff", commits)
    for line in log.splitlines():
        if line.startswith("\x00"):
            commit = line[1:]
        elif line.startswith("+++ "):
            file = line[6:] if line.startswith("+++ b/") else ""
            if file:
                yield commit, file, None
        elif line.startswith("+"):
            yield commit, file, line[1:]


def messages(commits: str):
    for block in git("log", "--format=%x00%h%n%B", commits).split("\x00")[1:]:
        commit, _, body = block.partition("\n")
        for line in body.splitlines():
            yield commit, "(commit message)", line


def tree_lines(commit: str):
    for file in git("ls-tree", "-r", "--name-only", commit).splitlines():
        yield commit, file, None
    for line in git("grep", "-I", "--no-color", "-n", "", commit).splitlines():
        _, file, _, text = line.split(":", 3)
        yield commit, file, text


def scan(lines, checks) -> Counter:
    found: Counter = Counter()
    seen: set = set()
    for commit, file, text in lines:
        if text is None:
            if PRIVATE_PATHS.search(file) and (commit, file) not in seen:
                seen.add((commit, file))
                found[(commit, file, "private file")] += 1
            continue
        if (commit, file, text) in seen:
            continue
        seen.add((commit, file, text))
        for name, pattern in checks:
            if pattern.search(text):
                found[(commit, file, name)] += 1
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--range", default="origin/main..HEAD", dest="commits")
    parser.add_argument("--tree", help="scan every file at this commit instead of a range")
    parser.add_argument("--terms", type=Path)
    args = parser.parse_args(argv)
    data = Path(os.environ.get("JOBAPPLY_DATA_ROOT") or Path.home() / "jobapply-data").expanduser()
    terms_path = args.terms or data / TERMS_FILENAME
    terms = read_terms(terms_path)
    if not terms:
        print(f"No terms in {terms_path}: only secrets and private files are checked.")
    checks = patterns(terms)
    if args.tree:
        found = scan(tree_lines(args.tree), checks)
    else:
        found = scan(added_lines(args.commits), checks) + scan(messages(args.commits), checks)
    for (commit, file, name), count in sorted(found.items(), key=lambda item: (item[0][2], item[0][1])):
        print(f"{name}: {file} at {commit} ({count} lines)")
    print("Nothing private found." if not found else f"{len(found)} places to look at before pushing.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
