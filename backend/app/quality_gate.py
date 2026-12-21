"""Checks on a tailored resume that code can make without a model.

The tailoring prompt asks the worker to respect length budgets, to keep the
posting's sentences out of the resume, and to review its own draft. Nothing
enforced any of that: a run was imported as long as its files existed. This
module measures what can be measured and reads the worker's own recruiter
verdict, so that the import step can ask for one revision and the approve
step can refuse a draft the system itself said was not ready.

Two severities exist. ``block`` findings stop approval unless the user
overrides; ``warn`` findings are shown and feed the automatic revision but
do not stop approval.

The page count is an estimate. The backend cannot lay out a Word document,
so pages are derived from line counts under the renderer's fonts and
margins. Treat it as a tripwire, not a measurement.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from .length_budget import LengthBudget, budget_for, read_run_budget

SEVERITY_BLOCK = "block"
SEVERITY_WARN = "warn"

# Budgets come from the run's ``input/length_budget.json`` (app.length_budget),
# the same numbers the model was given, with a little slack on word counts so
# a draft that is one word over is not flagged.
_WORD_SLACK = 5

# Line model for the page estimate. The numbers follow
# resume_docx_renderer.py: Calibri body text on US Letter with 0.6 inch
# margins. An average Calibri character is about half an em wide.
_BODY_CHARS_PER_LINE = 105
_BULLET_CHARS_PER_LINE = 100
# Calibrated on 2026-11-29 against LibreOffice renders of seven drafts.
_LINES_PER_PAGE = 50.0

# A run of this many consecutive words shared with the job description
# counts as an echo of the posting.
ECHO_NGRAM_WORDS = 6

VERDICT_STRONG = "Strong submit"
VERDICT_MINOR = "Submit after minor edits"
VERDICT_REVISE = "Needs revision before submit"
VERDICT_DO_NOT_SUBMIT = "Do not submit yet"
KNOWN_VERDICTS = (
    VERDICT_STRONG,
    VERDICT_MINOR,
    VERDICT_REVISE,
    VERDICT_DO_NOT_SUBMIT,
)
BLOCKING_VERDICTS = (VERDICT_REVISE, VERDICT_DO_NOT_SUBMIT)
# Verdicts a revision pass can act on. "Do not submit yet" is left to the
# user: in practice it reports a gap in fit, which rewording cannot close.
REVISABLE_VERDICTS = (VERDICT_MINOR, VERDICT_REVISE)

# Findings a rewrite cannot repair: the verdict is acted on through the
# review text itself, and an empty evidence file needs the user to fill it.
_NOT_FIXABLE_BY_REVISION = frozenset({"review_verdict", "empty_evidence"})

_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#.'/-]*")
_HEADING_RE = re.compile(r"^\s*#")
_PLACEHOLDER_LINE_RE = re.compile(r"^\s*(todo|tbd|placeholder)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str


_PAGE_FINDING_CODES = frozenset({"over_page_limit", "near_page_limit"})


def _pages_word(pages: int) -> str:
    return "one page" if pages == 1 else f"{pages} pages"


@dataclass(frozen=True)
class QualityReport:
    verdict: Optional[str]
    estimated_pages: Optional[float]
    findings: tuple[Finding, ...]
    # Page count of the rendered Word file, when LibreOffice could render it.
    measured_pages: Optional[int] = None

    @property
    def blocking(self) -> bool:
        return any(f.severity == SEVERITY_BLOCK for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "estimated_pages": self.estimated_pages,
            "measured_pages": self.measured_pages,
            "blocking": self.blocking,
            "findings": [asdict(f) for f in self.findings],
        }


def is_placeholder_text(text: Optional[str]) -> bool:
    """True when ``text`` holds no evidence: blank, headings only, or TODO lines."""
    if not text:
        return True
    body = [
        line
        for line in text.splitlines()
        if line.strip() and not _HEADING_RE.match(line)
    ]
    return all(_PLACEHOLDER_LINE_RE.match(line) for line in body)


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text or "")


def _sections(resume: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [
        s
        for s in resume.get("sections") or []
        if isinstance(s, dict) and s.get("type") == kind
    ]


def _wrapped(text: str, chars_per_line: int) -> int:
    return max(1, math.ceil(len(text.strip()) / chars_per_line))


def estimate_pages(resume: dict[str, Any]) -> float:
    """Estimate the rendered page count of a structured resume."""
    header = resume.get("header") or {}
    lines = 2.4  # name
    if header.get("subtitle"):
        lines += 1.0
    contact = " | ".join(header.get("contact_items") or [])
    if contact:
        lines += _wrapped(contact, _BODY_CHARS_PER_LINE)
    lines += 0.6  # separator

    for section in resume.get("sections") or []:
        if not isinstance(section, dict):
            continue
        section_lines = 0.0
        kind = section.get("type")
        if kind == "summary":
            for paragraph in section.get("paragraphs") or []:
                section_lines += _wrapped(paragraph, _BODY_CHARS_PER_LINE)
        elif kind == "skills":
            for group in section.get("groups") or []:
                text = f"{group.get('label', '')}: {', '.join(group.get('items') or [])}"
                section_lines += _wrapped(text, _BODY_CHARS_PER_LINE)
        elif kind == "experience":
            for entry in section.get("entries") or []:
                section_lines += 1.4
                if any(entry.get(k) for k in ("organization", "location", "subtitle")):
                    section_lines += 1.2
                for bullet in entry.get("bullets") or []:
                    if bullet.strip():
                        section_lines += _wrapped(bullet, _BULLET_CHARS_PER_LINE)
        elif kind == "education":
            section_lines += 1.1 * len(section.get("entries") or [])
        else:
            for item in section.get("items") or []:
                section_lines += _wrapped(item, _BULLET_CHARS_PER_LINE)
        if section_lines:
            lines += 1.8 + section_lines  # heading plus body
    return round(lines / _LINES_PER_PAGE, 2)


def check_length(
    resume: dict[str, Any], budget: Optional[LengthBudget] = None
) -> tuple[float, list[Finding]]:
    budget = budget or budget_for(None)
    findings: list[Finding] = []

    summary_words = sum(
        len(_words(p))
        for s in _sections(resume, "summary")
        for p in s.get("paragraphs") or []
    )
    if summary_words > budget.summary_max_words + _WORD_SLACK:
        findings.append(
            Finding(
                "summary_too_long",
                SEVERITY_WARN,
                f"The summary has {summary_words} words; the budget is about "
                f"{budget.summary_max_words}.",
            )
        )

    groups = sum(len(s.get("groups") or []) for s in _sections(resume, "skills"))
    if groups > budget.skill_groups_max:
        findings.append(
            Finding(
                "too_many_skill_groups",
                SEVERITY_WARN,
                f"Skills has {groups} groups; the budget is {budget.skill_groups_max}.",
            )
        )

    entries = [e for s in _sections(resume, "experience") for e in s.get("entries") or []]
    if len(entries) > budget.entries_max:
        findings.append(
            Finding(
                "too_many_entries",
                SEVERITY_WARN,
                f"There are {len(entries)} experience and project entries; "
                f"the budget is {budget.entries_max}.",
            )
        )
    for entry in entries:
        bullets = [b for b in entry.get("bullets") or [] if b.strip()]
        title = (entry.get("title") or "an entry").strip()
        if len(bullets) > budget.bullets_per_entry_max:
            findings.append(
                Finding(
                    "too_many_bullets",
                    SEVERITY_WARN,
                    f"\"{title}\" has {len(bullets)} bullets; the budget is "
                    f"{budget.bullets_per_entry_max}.",
                )
            )
        long_bullets = [
            b for b in bullets if len(_words(b)) > budget.bullet_max_words + _WORD_SLACK
        ]
        if long_bullets:
            findings.append(
                Finding(
                    "bullet_too_long",
                    SEVERITY_WARN,
                    f"\"{title}\" has {len(long_bullets)} bullet(s) over "
                    f"{budget.bullet_max_words + _WORD_SLACK} words; the budget is about "
                    f"{budget.bullet_max_words}.",
                )
            )

    pages = estimate_pages(resume)
    limit = _pages_word(budget.max_pages)
    if pages > budget.pages_block_above:
        findings.append(
            Finding(
                "over_page_limit",
                SEVERITY_BLOCK,
                f"Estimated length is {pages:.1f} pages; the limit is {limit}. "
                "This is an estimate from line counts, so check the Word file.",
            )
        )
    elif pages > budget.pages_warn_above:
        findings.append(
            Finding(
                "near_page_limit",
                SEVERITY_WARN,
                f"Estimated length is {pages:.1f} pages, slightly over {limit}. "
                "This is an estimate from line counts, so check the Word file.",
            )
        )
    return pages, findings


def _resume_strings(resume: dict[str, Any]) -> list[str]:
    """Every piece of prose the reader sees, in document order."""
    out: list[str] = []
    header = resume.get("header") or {}
    out.extend(str(v) for v in (header.get("subtitle"),) if v)
    out.extend(header.get("contact_items") or [])
    for section in resume.get("sections") or []:
        if not isinstance(section, dict):
            continue
        out.extend(section.get("paragraphs") or [])
        out.extend(section.get("items") or [])
        for group in section.get("groups") or []:
            out.append(group.get("label") or "")
            out.extend(group.get("items") or [])
        for entry in section.get("entries") or []:
            for key in ("title", "organization", "location", "subtitle", "degree", "institution"):
                if entry.get(key):
                    out.append(entry[key])
            out.extend(entry.get("bullets") or [])
    return [s for s in out if isinstance(s, str) and s.strip()]


def _narrative_strings(resume: dict[str, Any]) -> list[str]:
    """Summary paragraphs and bullets: the text where an echo matters."""
    out: list[str] = []
    for section in _sections(resume, "summary"):
        out.extend(section.get("paragraphs") or [])
    for section in _sections(resume, "experience"):
        for entry in section.get("entries") or []:
            out.extend(entry.get("bullets") or [])
    return [s for s in out if isinstance(s, str) and s.strip()]


# A number next to "pull requests" or "PRs", in either order: "106 merged
# pull requests", "more than 100 pull requests reviewed", "reviews of 100+ PRs".
_PR = r"(?:pull\s+requests?|PRs?\b)"
_PR_COUNT_RE = re.compile(
    rf"(?<![\d,.])(?!(?:19|20)\d\d\b)\d(?:[\d,]*\d)?\+?\s+(?:[\w'’]+\s+){{0,4}}?{_PR}"
    rf"|{_PR}\s*[(:]?\s*\d",
    re.IGNORECASE,
)
# A bare score such as "52 of 77" or "52/77": a reader outside the field
# cannot tell what was counted or whether it is good.
_BARE_RATIO_RE = re.compile(r"(?<![\d/.])\d{1,4}\s*(?:of|out of|/)\s*\d{2,4}(?![\d/])\b", re.IGNORECASE)
_STATS_JARGON_RE = re.compile(
    r"\d\s*%\s+(?:at\s+)?\d+\s*%\s+confidence|confidence\s+(?:bound|interval|level)|one-sided|failure[- ]rate\s+bound"
    r"|\baccepted\s+\d+\b|\d\s*Å|\bmedian\b|\bDFT\s+jobs?\b",
    re.IGNORECASE,
)
_DATE_LIKE_RE = re.compile(r"\b\d{1,2}/(?:19|20)\d\d\b")


def check_text_rules(resume: dict[str, Any]) -> list[Finding]:
    strings = _resume_strings(resume)
    findings: list[Finding] = []
    counted = [s for s in strings if _PR_COUNT_RE.search(s)]
    if counted:
        findings.append(
            Finding(
                "pull_request_count",
                SEVERITY_BLOCK,
                "The resume states a number of pull requests "
                f"(\"{counted[0][:90]}\"). The candidate's rule is never to "
                "give one, merged or reviewed: say what was built or reviewed.",
            )
        )
    ratios = [
        s
        for s in _narrative_strings(resume)
        if _BARE_RATIO_RE.search(_DATE_LIKE_RE.sub("", s)) or _STATS_JARGON_RE.search(s)
    ]
    if ratios:
        findings.append(
            Finding(
                "bare_ratio",
                SEVERITY_BLOCK,
                f"A bullet gives a bare score or a statistics term (\"{ratios[0][:90]}\"). Someone in HR "
                "cannot tell what was counted or whether it is good. Say in plain "
                "words what was tested and what the result means, for example "
                "\"about two thirds needed no further calculation, and none were "
                "found to be wrong\".",
            )
        )
    count = sum(s.count("—") for s in strings)
    if count:
        findings.append(
            Finding(
                "em_dash",
                SEVERITY_WARN,
                f"The resume text contains {count} em dash(es); the candidate's "
                "rules ask for an en dash.",
            )
        )
    return findings


def _ngrams(text: str, n: int) -> list[tuple[str, ...]]:
    tokens = [w.lower().strip(".'") for w in _words(text)]
    return [tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def check_posting_echo(resume: dict[str, Any], job_description: str) -> list[Finding]:
    """Flag summary or bullet text that repeats a run of the posting's words."""
    posting = set(_ngrams(job_description or "", ECHO_NGRAM_WORDS))
    if not posting:
        return []
    echoes: list[str] = []
    for text in _narrative_strings(resume):
        for gram in _ngrams(text, ECHO_NGRAM_WORDS):
            if gram in posting:
                echoes.append(" ".join(gram))
                break
    if not echoes:
        return []
    shown = "; ".join(f"\"{e}\"" for e in echoes[:3])
    return [
        Finding(
            "posting_echo",
            SEVERITY_WARN,
            f"{len(echoes)} line(s) repeat a phrase from the job posting word "
            f"for word: {shown}.",
        )
    ]


def parse_recruiter_verdict(review_markdown: Optional[str]) -> Optional[str]:
    """Return the verdict under "## Overall Recommendation", if it is a known one."""
    if not review_markdown:
        return None
    match = re.search(
        r"^##\s*Overall Recommendation\s*$(.*?)(?=^##\s|\Z)",
        review_markdown,
        re.MULTILINE | re.DOTALL | re.IGNORECASE,
    )
    if match is None:
        return None
    # The verdict is the first line of the section; the paragraphs after it
    # may quote other verdicts while explaining the choice.
    first_line = next(
        (line for line in match.group(1).splitlines() if line.strip()), ""
    ).lower()
    # The prompt's template line lists all four verdicts separated by "|".
    # A review that left that line in has not chosen one.
    found = [v for v in KNOWN_VERDICTS if v.lower() in first_line]
    return found[0] if len(found) == 1 else None


def check_verdict(verdict: Optional[str]) -> list[Finding]:
    if verdict in BLOCKING_VERDICTS:
        return [
            Finding(
                "review_verdict",
                SEVERITY_BLOCK,
                f"The run's own recruiter review says \"{verdict}\".",
            )
        ]
    return []


def check_staged_evidence(run_dir: Path) -> list[Finding]:
    sources = run_dir / "input" / "evidence_sources"
    if not sources.is_dir():
        return []
    empty = sorted(
        p.name
        for p in sources.glob("*.md")
        if is_placeholder_text(p.read_text(encoding="utf-8", errors="replace"))
    )
    if not empty:
        return []
    return [
        Finding(
            "empty_evidence",
            SEVERITY_WARN,
            "These evidence files were empty when the draft was written: "
            + ", ".join(empty)
            + ".",
        )
    ]


def _read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def evaluate(
    resume: Optional[dict[str, Any]],
    *,
    job_description: Optional[str] = None,
    review_markdown: Optional[str] = None,
    run_dir: Optional[Path] = None,
    measured_pages: Optional[int] = None,
    budget: Optional[LengthBudget] = None,
) -> QualityReport:
    """Evaluate a draft.

    ``budget`` is the run's length budget (two pages when not given).
    ``measured_pages`` is the page count of the rendered Word file. When it
    is known it replaces the line-count estimate for the page limit.
    """
    budget = budget or budget_for(None)
    findings: list[Finding] = []
    pages: Optional[float] = None
    verdict = parse_recruiter_verdict(review_markdown)
    findings.extend(check_verdict(verdict))
    if isinstance(resume, dict) and resume.get("sections"):
        pages, length_findings = check_length(resume, budget)
        if measured_pages is not None:
            length_findings = [
                f for f in length_findings if f.code not in _PAGE_FINDING_CODES
            ]
        findings.extend(length_findings)
        findings.extend(check_text_rules(resume))
        findings.extend(check_posting_echo(resume, job_description or ""))
    if measured_pages is not None and measured_pages > budget.max_pages:
        findings.append(
            Finding(
                "over_page_limit",
                SEVERITY_BLOCK,
                f"The Word file is {measured_pages} pages; the limit is "
                f"{_pages_word(budget.max_pages)}. Cut the content that matters least for this job.",
            )
        )
    if run_dir is not None:
        findings.extend(check_staged_evidence(run_dir))
    return QualityReport(
        verdict=verdict,
        estimated_pages=pages,
        findings=tuple(findings),
        measured_pages=measured_pages,
    )


def evaluate_run(run_dir: Path, resume: Optional[dict[str, Any]] = None) -> QualityReport:
    """Evaluate a run directory. ``resume`` overrides ``output/tailored_resume.json``."""
    import json

    from .docx_pages import count_docx_pages

    run_dir = Path(run_dir)
    # The applied DOCX is the render of a working resume the caller passes in;
    # without one, the draft's own DOCX is what would be sent.
    docx_path = run_dir / "output" / "tailored_resume.docx"
    applied = run_dir / "output" / "applied_resume.docx"
    if resume is not None and applied.is_file():
        docx_path = applied
    measured_pages = count_docx_pages(docx_path)
    if resume is None:
        raw = _read(run_dir / "output" / "tailored_resume.json")
        try:
            resume = json.loads(raw) if raw else None
        except ValueError:
            resume = None
    return evaluate(
        resume,
        job_description=_read(run_dir / "input" / "job_description.md"),
        review_markdown=_read(run_dir / "output" / "recruiter_review.md"),
        run_dir=run_dir,
        measured_pages=measured_pages,
        budget=read_run_budget(run_dir),
    )


def should_auto_revise(report: QualityReport) -> bool:
    """One revision pass is worth running when it has something to act on."""
    if report.verdict == VERDICT_DO_NOT_SUBMIT:
        return False
    if report.verdict in REVISABLE_VERDICTS:
        return True
    return any(f.code not in _NOT_FIXABLE_BY_REVISION for f in report.findings)


def revision_feedback_markdown(
    report: QualityReport, review_markdown: Optional[str]
) -> str:
    """Feedback for the automatic revision: the gate's findings and the review."""
    lines = [
        "This feedback was written by the backend after the first draft, from",
        "the draft's own recruiter review and from automatic checks. Apply it",
        "under the usual truthfulness rules: do not add a claim to satisfy it.",
        "",
    ]
    actionable = [
        f for f in report.findings if f.code not in _NOT_FIXABLE_BY_REVISION
    ]
    if actionable:
        lines.append("## Automatic checks to fix")
        lines.append("")
        lines.extend(f"- {f.message}" for f in actionable)
        lines.append("")
    if review_markdown and review_markdown.strip():
        lines.append("## Recruiter review of the first draft")
        lines.append("")
        lines.append(
            "Apply every change this review recommends that the evidence "
            "supports, including its \"Lines or Bullets to Improve\" and "
            "\"Final Recommendation\" sections. Where it reports a gap in "
            "fit that no evidence closes, leave the resume as it is and say "
            "so in the claim audit."
        )
        lines.append("")
        lines.append(review_markdown.strip())
        lines.append("")
    return "\n".join(lines)
