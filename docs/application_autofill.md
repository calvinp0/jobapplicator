# Filling application forms

Employers' application forms ask again for what the resume says. The browser
extension can type it in. It works on Workday application pages
(`*.myworkdayjobs.com/.../apply`), which have the same structure at every
employer.

## Which sites

- **Workday** (`*.myworkdayjobs.com`): the application is several pages; the
  fill goes through them up to Review.
- **Greenhouse** (`job-boards.greenhouse.io`, `boards.greenhouse.io`) and
  **Lever** (`jobs.lever.co`): the application is one page. The fill puts in
  name, email, phone, location and links from the profile, attaches the
  job's resume, answers the remaining required questions the same way as on
  Workday, and stops. On a Lever posting it first opens the `/apply` page;
  press the button again there. A job's id on these sites is
  `<board>:<posting id>`, the same id the job discovery run files it under.
  Forms embedded in an employer's own site are not handled.

It never presses Submit on any of them.

## Starting from the app

A job page in the app has **Apply: fill the application** when its posting is
on a site the extension fills. It records that a fill is wanted
(`POST /application-form/launch`) and opens the posting in a new tab. The
extension asks on each page it loads on those sites whether a fill is waiting
for that job (`POST /application-form/launch/claim`, valid for ten minutes,
claimed once) and starts without a button press. It reports how far it got
(`POST /application-form/progress`), which the job page and the jobs list
show (`GET /application-form/fills`). "Filled" never means submitted.

For this the extension has standing access to Workday, Greenhouse and Lever
pages. Capturing any other page still needs a press of its button.

## Jobs that are gone or already applied to

- **Gone, Greenhouse and Lever:** `POST /jobs/check-postings` (the jobs list's
  "Check which postings are still open") asks each job's site for that one
  posting; `POST /jobs/{id}/check-posting` does one job, and Apply runs it
  first. A job is called closed only when the site says the posting is not
  there. A site that is down leaves the job as it was. LinkedIn is never
  asked (ADR-014): the jobs list says so and leaves it to the applicant.
- **Gone, Workday:** Workday answers a program with a security check (HTTP
  429), so the backend never asks it. The extension's popup has "Check which
  Workday postings are still open": it gets the list from
  `GET /jobs/browser-check/postings`, asks Workday from the applicant's own
  browser one posting at a time with a pause, leaves a company's site at its
  first 429 or 403 (other companies are still asked), and reports each answer to `POST /jobs/{id}/posting-answer`. The jobs
  list's own button starts the same check after the server's, for Workday
  jobs with no answer in the last 3 days. A posting already gone is not asked
  about again, and one that a referral scan saw on the company's own list since
  its last check counts as open. The page asks the
  extension through its bridge script (`extension/src/app_bridge.js`), which
  runs on the app's address only and passes on three requests: `PING`,
  `SCAN_WORKDAY_SOURCES` and `CHECK_WORKDAY_POSTINGS`. Without the
  extension the list says how to add it. "Find new jobs" on the Discover
  page uses `SCAN_WORKDAY_SOURCES` the same way for the Workday boards.
- **Applied:** the applicant submits on the site, so the app cannot see it.
  "Mark as applied" on the job (`POST /jobs/{id}/mark-applied`) records a
  submitted application; "Not applied after all" undoes it.

Closed and applied jobs are hidden from the jobs list unless asked for, and
a fill cannot be started for them.

## Using it

1. Export the tailored resume with the job's requisition id in the file name
   (`..._JR2030594_...pdf`), under `exports/` or `candidate_context/exports/`.
   Keep the `.docx` next to it: the work experience text is read from that.
2. Start the backend and open the job posting in the browser, signed in.
3. Open the extension popup and press **Fill the application up to review**.
   From the posting it presses Apply and "Use My Last Application" itself; it
   also works from a form page that is already open. From a careers site that
   hands over to Workday (`jobs.nvidia.com/careers?pid=…`) it reads the job,
   starts the resume, opens the Workday application and carries on there.
   It fills each page, saves it with the page's own Save and Continue, and goes
   on to the next. A panel on the page lists what it did.
4. It stops on the last page, for you to read and submit, and on any page
   where something needs you or where Claude answered a question: that page is
   left unsaved for you to read. Finish it and press the button again. It never
   presses Submit. **Fill this page only** fills one page and saves nothing.

Step 1 can be skipped. With no export for the job, the run tailors one: it
reads the posting from the employer's site, starts the same tailoring run the
workspace starts, waits for it and its automatic revision (about ten minutes),
exports the result with the job id in its name, renders a PDF and attaches it.
The panel says so, and lists what the quality gate found. Nobody has read
that resume: open it before you submit. A job tailored in the app but never
exported is exported, not tailored again.

The master resume is the one named by `tailoring.master_resume` in the profile
file (part of its name is enough); without that, Claude picks by the posting.
Evidence is the job's own selection, or every evidence file that is not empty.

Fields are outlined by where the value came from: green for the resume or the
profile file, blue for an answer Claude wrote, orange for one left to you.
A field that already holds the right value is not touched.

## Where the values come from

Work experience text is only ever taken from an exported resume, which has
been through the quality gate, the recruiter review and one revision. Nothing
is written straight into those boxes by a model, so the form says what the
attached resume says. With no resume, the boxes are left for you.

| Source | Used for |
| --- | --- |
| The exported resume (`.docx`) | Work experience descriptions. Entries at one employer are grouped into one box. |
| `candidate_context/application_profile.json` | Contact details, months of employment, education, links, files to attach, fixed answers. |
| Claude, through the Claude Code login | Required questions neither of the above answers. It sees the candidate profile, the resume and the job description, and leaves a question open when they do not settle it. |

Questions about protected characteristics, pay and the right to work are never
sent to a model. They are filled only from a fixed answer in the profile file.

## Text on the page is not trusted

A page can hold text nobody sees (white on white, zero-sized, pushed off
screen), and such text has been used to give instructions to language models.

- Only the text a person can see is read from a question and its choices.
- A question that also holds unseen text, reads as an instruction to an AI, or
  is too long to be a question is not sent to the model. It is marked orange
  with the reason.
- The model is told that the questions and the job description are data, and
  to leave a question open when its text tries to direct it.

## The profile file

`candidate_context/application_profile.json` is private and is not committed.

```json
{
  "personal": {
    "first_name": "Sam", "last_name": "Example", "email": "sam@example.com",
    "address_line1": "1 Example St", "city": "Haifa", "country": "Israel",
    "phone_type": "Mobile", "phone_country_code": "Israel (+972)", "phone": "050-000-0000",
    "previous_worker": "No",
    "source": ["Website", "NVIDIA.COM"]
  },
  "links": {"linkedin": "https://www.linkedin.com/in/example", "github": "https://github.com/example", "websites": ["https://example.com/"]},
  "employers": [
    {"match": "Example Institute", "job_title": "PhD Researcher",
     "company": "Example Institute of Technology", "location": "Haifa, Israel",
     "from": "2023-01", "to": null, "intro": "One or two sentences that open the description."}
  ],
  "education": [
    {"school": "Example University", "degree": "Masters", "field_of_study": "Chemical Engineering",
     "gpa": "90", "from_year": 2020, "to_year": 2022}
  ],
  "skills": [],
  "attachments": [
    {"file": "application_documents/Transcript_MSc.pdf", "replaces": ["scan0001.pdf"]}
  ],
  "answers": [
    {"question": "legally authori[sz]ed to work", "answer": "Yes"}
  ],
  "resume_files": {"JR2017236": "Name_of_the_export_to_use.pdf"},
  "tailoring": {"master_resume": "Systems"}
}
```

- `employers[].match` is looked for in the organisation line of each resume
  entry. `to: null` means the job is current.
- `degree` is matched by its level, so "Masters" also finds "Master's Degree".
  A choice that says more ("Master of Business Administration") is left to you.
- `field_of_study` must be spelled as the form's own choice. Employers offer
  different lists: put other names for the same field in
  `field_of_study_alternatives`, a list tried in order.
- A field an employer does not ask for, such as the grade, is skipped.
- `attachments[].file` is relative to `candidate_context/`. `replaces` names
  earlier uploads of the same document, which are removed when the new one is
  attached.
- `answers[].question` is a regular expression matched against the question's
  label; the first match wins. A rule may add `step` (matched against the
  page's title) and `options_include` (one of the question's choices must
  match), for a question the form labels with only "Please Select One". A
  tick box takes "Yes": a rule matching "terms and conditions" accepts them.
  Without such a rule the tick is left to the applicant.
- Nothing on a voluntary disclosures page is ever sent to a model, whatever
  its label: those questions fill only from fixed answers.
- `resume_files` picks one export when a job has several. Otherwise the newest
  is used.

## Endpoints

- `GET /application-form?url=` (or `external_job_id=`): the data for a job.
- `GET /application-form/file?url=&name=`: one file the data listed.
- `POST /application-form/resume`, then `GET /application-form/resume/{id}`:
  makes sure the job has an exported resume; reports its stage while it works.
- `POST /application-form/answers`, then `GET /application-form/answers/{id}`:
  answers to questions. Polled because a model call outlasts the 30 seconds a
  Chrome extension worker may wait on one request.
