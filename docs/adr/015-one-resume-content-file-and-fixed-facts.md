# ADR-015: One Resume Content File, Fixed Facts From The Profile

## Status

Accepted (2026-12-15)

## Context

A tailoring run took a master resume chosen by the user (or, in the
application-fill flow, by a model call) from several role-slanted files, and
an optional selection of evidence sources (ADR-011).

Three things went wrong with that arrangement:

- The same bullets lived in every master resume, so a wording rule had to be
  fixed in each of them and in every export made from them.
- The header and the education section were rewritten by the model on every
  run, although they are the same on every resume. Grades kept in the
  candidate's records never reached the resume.
- All evidence together is a few thousand words. Choosing a subset per job
  saved nothing and could silently leave relevant evidence out.

The master resume was never the layout template: the renderer builds every
DOCX from one fixed style.

## Decision

1. **One resume content file.** `resume_content.md` in the master resumes
   folder is a pool of approved wording per role, larger than any one resume,
   with alternative wordings of the same fact grouped under "one of". The
   tailoring picks from it, adapts it, and writes from the evidence only what
   the pool lacks. It is staged as `input/master_resume.md`, as before.
2. **Fixed facts from the profile.** The header and the education section
   are kept in `resume` in `application_profile.json`. They are staged as
   `input/resume_fixed_facts.json` and written over the model's output before
   the DOCX is rendered (`app.resume_facts`). The content file carries
   neither.
3. **Nothing to choose.** `POST /runs` needs only `job_id`: the backend uses
   the content file and every evidence file with content
   (`app.tailoring_defaults`). The job page no longer offers a master resume
   or evidence choice. A caller may still name either explicitly.

## Consequences

- A wording rule is fixed in one file.
- `master_resume_id` stays on runs and resume versions; it now names the
  content file. A draft whose own master resume is gone is revised against
  the content file.
- The per-job evidence selection of ADR-011 is no longer read when a run is
  created from the app or the application-fill flow. Its endpoints and
  column remain.
- Fit scoring reads the content file with the fixed facts put first, so
  degree requirements are judged against the real degrees.
- Suggestions record the difference from the pool's wording; pool content
  left out of a resume is not a suggestion.
- A folder holding several master resumes and no content file still works
  for callers that name one; with none named and no single usable file,
  run creation is refused with `no_resume_content`.
