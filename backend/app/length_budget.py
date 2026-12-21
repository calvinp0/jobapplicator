"""How long a tailored resume may be: one page or two.

The page target is chosen per draft (the writing brief's ``pages``) and
defaults to the Settings value, which defaults to one page: Israeli tech
recruiters expect one page below senior level. Each run records its budget in
``input/length_budget.json``. The model reads it in place of fixed numbers in
the prompt, and the quality gate reads the same file, so the two can never
disagree. A run staged before this file existed was written for two pages and
is checked against two.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from .models import AppSetting

LENGTH_BUDGET_FILENAME = "length_budget.json"
PAGE_TARGET_KEY = "resume_page_target"
PAGE_TARGETS = (1, 2)
DEFAULT_PAGE_TARGET = 1
#: Runs staged before ``input/length_budget.json`` existed.
LEGACY_PAGE_TARGET = 2


@dataclass(frozen=True)
class LengthBudget:
    max_pages: int
    summary_max_lines: int
    summary_max_words: int
    skill_groups_max: int
    entries_max: int
    top_role_bullets: str
    other_role_bullets: str
    bullets_per_entry_max: int
    bullet_max_words: int
    # The line-count estimate is rough: warn just above the limit, block
    # only clearly above it. A measured Word file is held to the limit itself.
    pages_warn_above: float
    pages_block_above: float


BUDGETS: dict[int, LengthBudget] = {
    1: LengthBudget(
        max_pages=1,
        summary_max_lines=3,
        summary_max_words=50,
        skill_groups_max=4,
        entries_max=5,
        top_role_bullets="3-4",
        other_role_bullets="1-2, or leave the entry out",
        bullets_per_entry_max=4,
        bullet_max_words=22,
        pages_warn_above=1.0,
        pages_block_above=1.1,
    ),
    2: LengthBudget(
        max_pages=2,
        summary_max_lines=4,
        summary_max_words=70,
        skill_groups_max=6,
        entries_max=8,
        top_role_bullets="3-5",
        other_role_bullets="1-3, or leave the entry out",
        bullets_per_entry_max=5,
        bullet_max_words=25,
        pages_warn_above=2.0,
        pages_block_above=2.2,
    ),
}


class InvalidPageTarget(ValueError):
    pass


def budget_for(pages: Optional[int]) -> LengthBudget:
    return BUDGETS.get(pages or LEGACY_PAGE_TARGET, BUDGETS[LEGACY_PAGE_TARGET])


def get_default_page_target(db: Session) -> int:
    row = db.get(AppSetting, PAGE_TARGET_KEY)
    try:
        value = int((row.value if row is not None else "") or DEFAULT_PAGE_TARGET)
    except ValueError:
        return DEFAULT_PAGE_TARGET
    return value if value in PAGE_TARGETS else DEFAULT_PAGE_TARGET


def set_default_page_target(db: Session, pages: int) -> int:
    if pages not in PAGE_TARGETS:
        raise InvalidPageTarget("A resume can be one or two pages.")
    row = db.get(AppSetting, PAGE_TARGET_KEY)
    if row is None:
        db.add(AppSetting(key=PAGE_TARGET_KEY, value=str(pages)))
    else:
        row.value = str(pages)
    db.commit()
    return pages


def render_budget_file(pages: int) -> str:
    """``input/length_budget.json``: the numbers the prompt tells the model to follow."""
    return json.dumps(asdict(budget_for(pages)), indent=2) + "\n"


def read_run_page_target(run_dir: Path) -> int:
    """The page target a run was written for (two for runs that predate the file)."""
    path = Path(run_dir) / "input" / LENGTH_BUDGET_FILENAME
    try:
        pages = int(json.loads(path.read_text(encoding="utf-8")).get("max_pages"))
    except (OSError, ValueError, TypeError, AttributeError):
        return LEGACY_PAGE_TARGET
    return pages if pages in PAGE_TARGETS else LEGACY_PAGE_TARGET


def read_run_budget(run_dir: Path) -> LengthBudget:
    return budget_for(read_run_page_target(run_dir))
