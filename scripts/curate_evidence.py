"""Draft the evidence bank from source material, for human review.

Run from the repo root with the backend environment active:

    python scripts/curate_evidence.py --dry-run
    python scripts/curate_evidence.py
    python scripts/curate_evidence.py --extra path/to/README.md

The curator stages the candidate-context files, resume DOCX text and any
``--extra`` ``.md``/``.txt`` files into a working directory under the
runs root, runs the isolated Claude Code worker on them, and writes
three files to ``candidate_context/_drafts/``:

* ``evidence_bank.draft.md``
* ``candidate_profile.draft.md``
* ``open_questions.md``

It never writes any other candidate-context file. ``--dry-run`` stages
the inputs and writes placeholder drafts without launching the worker.
Only local files are read; nothing is fetched from the network.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"

PROMOTION_REMINDER = (
    "Promotion is manual: review the drafts and copy accepted entries into "
    "the real candidate_context files yourself."
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Draft the evidence bank into candidate_context/_drafts/ for review."
    )
    parser.add_argument(
        "--candidate-context-root",
        type=Path,
        default=None,
        help="Candidate context directory (default: JOBAPPLY_CANDIDATE_CONTEXT_ROOT or candidate_context/).",
    )
    parser.add_argument(
        "--runs-root",
        type=Path,
        default=None,
        help="Directory for the curation working directory (default: JOBAPPLY_RUNS_ROOT or runs/).",
    )
    parser.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="PATH",
        help="Additional local .md or .txt source file; repeatable.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Stage inputs and write placeholder drafts without launching the worker.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    from app import run_directory
    from app.evidence_curator import curate

    candidate_root = args.candidate_context_root or run_directory.default_candidate_context_root()
    runs_root = args.runs_root or run_directory.default_runs_root()
    result = curate(candidate_root, runs_root, args.extra, dry_run=args.dry_run)
    if not result.ok:
        print(f"Curation failed: {result.error}", file=sys.stderr)
        if result.work_dir is not None:
            print(f"Working directory: {result.work_dir}", file=sys.stderr)
        return 1
    print("Drafts written:")
    for path in result.draft_paths:
        print(f"  {path}")
    print(f"Working directory: {result.work_dir}")
    print(PROMOTION_REMINDER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
