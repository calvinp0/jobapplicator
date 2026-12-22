"""Seed the local SQLite database with a demo job + run + resume + application.

Run from the repo root:

    python scripts/seed_demo_data.py

The script is idempotent: if the demo job (matched by its stable URL) already
exists, it prints the existing IDs and exits without recreating anything.

This is for local development and smoke testing only. It does not call
Claude, does not contact LinkedIn or Gmail, and does not submit anything.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

# Make the backend package importable without installing it.
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import (  # noqa: E402
    Application,
    ApplicationEvent,
    ClaudeRun,
    EvidenceBank,
    Job,
    JobCapture,
    MasterResume,
)
from app.run_directory import (  # noqa: E402
    create_run_directory,
    default_candidate_context_root,
    default_runs_root,
    default_runtime_prompts_root,
)
from app.resume_docx_renderer import render_resume_from_run  # noqa: E402
from app.run_import import (  # noqa: E402
    EXPECTED_OUTPUT_FILES,
    approve_resume_version,
    import_run_outputs,
)


DEMO_JOB_URL = "https://www.linkedin.com/jobs/view/demo-backend-engineer"
DEMO_RUN_ID = "demo-run-0001"
DEMO_MASTER_RESUME_NAME = "Demo Master Resume"
DEMO_EVIDENCE_BANK_NAME = "Demo Evidence Bank"


# The person is invented; the files in examples/candidate_context match.
EXAMPLES = REPO_ROOT / "examples" / "candidate_context"

JOB_DESCRIPTION = """Example Aero Labs is hiring a Backend Engineer to build the services behind its flight-data platform.

Responsibilities:
- Build Python APIs for flight and maintenance data.
- Move batch jobs to an event-driven design.
- Work with the teams that use the data.

Requirements:
- Python
- PostgreSQL
- Message queues
- Clear written communication
- Kubernetes experience preferred
"""

MASTER_RESUME_MD = (EXAMPLES / "master_resumes" / "resume_content.md").read_text(encoding="utf-8")
EVIDENCE_BANK_MD = (EXAMPLES / "evidence_bank.md").read_text(encoding="utf-8")

TAILORED_RESUME_MD = """# Maya Lindqvist

## Summary

Backend engineer who builds reliable data services in Python and PostgreSQL, from ingestion pipelines to the APIs other teams depend on.

## Experience

- Designed and run the shipment tracking API used by three internal teams (Python, FastAPI, PostgreSQL).
- Replaced nightly batch jobs with a RabbitMQ queue and idempotent workers, cutting late updates from hours to minutes.
- Presented monthly reliability reports to utility customers.
"""

CLAIM_AUDIT_MD = """# Claim Audit

## Supported Claims

- Python, FastAPI and PostgreSQL: evidence bank, Software engineering.
- Message queues: the RabbitMQ migration.
- Communication: customer reports and the onboarding guide.

## Weak or Unsupported

- Kubernetes: used in a course only, so it was left out.
"""

CHANGE_LOG_MD = """# Change Log

- Put the shipment tracking API and the queue migration first.
- Kept the customer reports as evidence of clear communication.
- Did not claim Kubernetes.
"""


TAILORED_RESUME = {
    "header": {
        "name": "Maya Lindqvist",
        "contact_items": ["maya.lindqvist@example.com", "github.com/example", "Gothenburg, Sweden"],
    },
    "sections": [
        {
            "id": "sec_summary",
            "type": "summary",
            "heading": "SUMMARY",
            "paragraphs": [
                "Backend engineer who builds reliable data services in Python and PostgreSQL, "
                "from ingestion pipelines to the APIs other teams depend on."
            ],
        },
        {
            "id": "sec_experience",
            "type": "experience",
            "heading": "EXPERIENCE",
            "entries": [
                {
                    "id": "exp_northwind",
                    "title": "Backend Engineer",
                    "organization": "Northwind Freight",
                    "dates": "2021 – Present",
                    "bullets": [
                        "Designed and run the shipment tracking API used by three internal teams (Python, FastAPI, PostgreSQL).",
                        "Replaced nightly batch jobs with a RabbitMQ queue and idempotent workers, cutting late updates from hours to minutes.",
                    ],
                },
                {
                    "id": "exp_tallgrass",
                    "title": "Software Developer",
                    "organization": "Tallgrass Energy Analytics",
                    "dates": "2018 – 2021",
                    "bullets": ["Presented monthly reliability reports to utility customers."],
                },
            ],
        },
        {
            "id": "sec_skills",
            "type": "skills",
            "heading": "SKILLS",
            "groups": [{"label": "Services", "items": ["FastAPI", "PostgreSQL", "RabbitMQ"]}],
        },
        {
            "id": "sec_education",
            "type": "education",
            "heading": "EDUCATION",
            "entries": [
                {
                    "institution": "Example University of Technology",
                    "degree": "MSc Computer Science",
                    "dates": "2016 – 2018",
                    "location": "Sweden",
                }
            ],
        },
    ],
    "metadata": {
        "target_company": "Example Aero Labs",
        "target_job_title": "Backend Engineer",
        "generated_for_ats": True,
    },
}


SUGGESTIONS = {
    "target_company": "Example Aero Labs",
    "target_job_title": "Backend Engineer",
    "suggestions": [
        {
            "id": "sug_001",
            "section_id": "sec_experience",
            "entry_id": "exp_northwind",
            "bullet_index": 1,
            "section_heading": "EXPERIENCE",
            "operation": "rewrite_bullet",
            "current_text": "Moved nightly batch jobs to a queue.",
            "suggested_text": TAILORED_RESUME["sections"][1]["entries"][0]["bullets"][1],
            "reason": "The job asks for an event-driven design, and this says what changed.",
            "evidence_refs": [
                {
                    "source": "evidence_bank.md",
                    "quote": "Replaced nightly batch jobs with a RabbitMQ queue and idempotent workers.",
                }
            ],
            "ats_keywords": ["message queues"],
            "confidence": "high",
            "risk": "low",
            "status": "pending",
        }
    ],
}


def _existing_demo_job(db) -> Job | None:
    return db.query(Job).filter(Job.external_url == DEMO_JOB_URL).first()


def remove_stale_demo_run_dir(runs_root: Path) -> None:
    """Remove runs/demo-run-0001 if it exists.

    The seed script owns the fixed demo run id, so it's allowed to clear
    its own namespace before recreating it. Refuses to delete anything
    that isn't exactly runs/demo-run-0001 under runs_root.
    """
    demo_run_dir = (runs_root / DEMO_RUN_ID).resolve()
    allowed_parent = runs_root.resolve()

    if not demo_run_dir.exists():
        return

    if demo_run_dir.parent != allowed_parent or demo_run_dir.name != DEMO_RUN_ID:
        raise RuntimeError(f"Refusing to remove unexpected path: {demo_run_dir}")

    print(f"Removing stale demo run directory: {demo_run_dir}")
    shutil.rmtree(demo_run_dir)


def _print_summary(
    job_id: str,
    resume_version_id: str,
    application_id: str,
    *,
    header: str = "Demo data created.",
) -> None:
    print(header)
    print()
    print("Job:")
    print(f"  {job_id}")
    print("Resume version:")
    print(f"  {resume_version_id}")
    print("Application:")
    print(f"  {application_id}")
    print()
    print("Open frontend:")
    print("  http://127.0.0.1:5173")


def seed() -> int:
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        existing = _existing_demo_job(db)
        if existing is not None:
            resume_version = (
                existing.resume_versions[0]
                if existing.resume_versions
                else None
            )
            application = (
                existing.applications[0] if existing.applications else None
            )
            _print_summary(
                job_id=existing.id,
                resume_version_id=resume_version.id if resume_version else "(none)",
                application_id=application.id if application else "(none)",
                header="Demo data already exists.",
            )
            return 0

        # Only without its record: an existing demo still uses the folder.
        remove_stale_demo_run_dir(default_runs_root())
        capture = JobCapture(
            source_platform="linkedin",
            capture_method="manual_paste",
            external_url=DEMO_JOB_URL,
            company="Example Aero Labs",
            title="Backend Engineer",
            location="Remote",
            description_text=JOB_DESCRIPTION,
            application_method="easy_apply",
            user_confirmed=True,
        )
        db.add(capture)
        db.flush()

        job = Job(
            source_platform="linkedin",
            external_url=DEMO_JOB_URL,
            company="Example Aero Labs",
            title="Backend Engineer",
            location="Remote",
            description_text=JOB_DESCRIPTION,
            application_method="easy_apply",
            created_from_capture_id=capture.id,
        )
        db.add(job)
        db.flush()

        master_resume = MasterResume(
            name=DEMO_MASTER_RESUME_NAME,
            content_markdown=MASTER_RESUME_MD,
        )
        evidence_bank = EvidenceBank(
            name=DEMO_EVIDENCE_BANK_NAME,
            content_markdown=EVIDENCE_BANK_MD,
        )
        db.add_all([master_resume, evidence_bank])
        db.flush()

        info = create_run_directory(
            job=job,
            master_resume=master_resume,
            evidence_bank=evidence_bank,
            candidate_context_root=default_candidate_context_root(),
            runs_root=default_runs_root(),
            runtime_prompts_root=default_runtime_prompts_root(),
            job_capture=capture,
            run_id=DEMO_RUN_ID,
        )

        run = ClaudeRun(
            id=info.run_id,
            job_id=job.id,
            master_resume_id=master_resume.id,
            evidence_bank_id=evidence_bank.id,
            run_dir=str(info.run_dir),
            status="completed",
            prompt_hash=info.prompt_hash,
            input_hash=info.input_hash,
        )
        db.add(run)
        db.flush()

        output_dir = info.run_dir / "output"
        (output_dir / "tailored_resume.md").write_text(
            TAILORED_RESUME_MD, encoding="utf-8"
        )
        (output_dir / "change_log.md").write_text(CHANGE_LOG_MD, encoding="utf-8")
        (output_dir / "claim_audit.md").write_text(CLAIM_AUDIT_MD, encoding="utf-8")
        for name in EXPECTED_OUTPUT_FILES:
            if name.endswith(".md") and not (output_dir / name).exists():
                (output_dir / name).write_text("Example data.\n", encoding="utf-8")
        (output_dir / "tailored_resume.json").write_text(
            json.dumps(TAILORED_RESUME, indent=2), encoding="utf-8"
        )
        (output_dir / "resume_suggestions.json").write_text(
            json.dumps(SUGGESTIONS, indent=2), encoding="utf-8"
        )
        render_resume_from_run(info.run_dir)

        db.commit()

        import_result = import_run_outputs(run.id, db)
        approved = approve_resume_version(import_result.resume_version.id, db)

        application = Application(
            job_id=job.id,
            resume_version_id=approved.id,
            status="approved",
        )
        db.add(application)
        db.flush()

        event = ApplicationEvent(
            application_id=application.id,
            event_type="resume_approved",
            notes="Demo seed: resume approved for Example Aero Labs role.",
            source="seed_demo_data",
        )
        db.add(event)
        db.commit()

        _print_summary(
            job_id=job.id,
            resume_version_id=approved.id,
            application_id=application.id,
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(seed())
