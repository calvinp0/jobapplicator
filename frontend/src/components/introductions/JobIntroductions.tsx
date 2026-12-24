import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  createIntroduction,
  deleteIntroduction,
  getJobIntroductions,
  updateIntroduction,
} from "../../api/introductions";
import type { CompanyContact, Introduction, JobIntroductionsView, NewIntroduction } from "../../api/introductions";
import type { Job } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button, ButtonLink } from "../ui";
import { IntroductionRow } from "./IntroductionRow";
import { askMessage, ownPeopleSearchUrl, peopleSearchUrl, searchField } from "./introductionModel";

type JobLike = Pick<Job, "id" | "title" | "company">;

/** On a job: who you know at the company, and who could introduce you. */
export function JobIntroductions({ job }: { job: JobLike }) {
  const ids = useId();
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<JobIntroductionsView | null>(null);
  const [connector, setConnector] = useState("");
  const [employee, setEmployee] = useState("");
  const [position, setPosition] = useState("");
  const [worksThere, setWorksThere] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    const next = await getJobIntroductions(job.id);
    if (mounted.current) setView(next);
  }, [job.id]);

  /** Do something, then show the list as the server now has it. */
  async function act(work: () => Promise<unknown>, done = "") {
    setBusy(true);
    setError(null);
    try {
      await work();
      await load();
      if (mounted.current) setStatus(done);
      return true;
    } catch (err: unknown) {
      if (mounted.current) setError(extractApiDetail(err));
      return false;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }

  function toggle() {
    if (!open && !view) void act(async () => {});
    setOpen(!open);
  }

  const add = (body: Omit<NewIntroduction, "job_id">) =>
    act(() => createIntroduction({ ...body, job_id: job.id }), `Saved ${body.connector_name}.`);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !connector.trim()) return;
    const body = worksThere
      ? { connector_name: connector, direct: true, employee_position: position }
      : { connector_name: connector, employee_name: employee, employee_position: position };
    if (await add(body)) {
      setConnector("");
      setEmployee("");
      setPosition("");
    }
  }

  async function copy(rows: Introduction[]) {
    try {
      await navigator.clipboard.writeText(askMessage(rows));
      setStatus(`Message to ${rows[0].connector_name} copied. Send it yourself, then set the status to Asked.`);
    } catch {
      setError("The message could not be copied.");
    }
  }

  const mine = view?.introductions ?? [];
  const recorded = new Set(mine.filter((r) => r.direct).map((r) => r.connector_name));

  function contactRow(contact: CompanyContact) {
    return (
      <li className="intro-row" key={contact.id}>
        <div className="intro-main">
          <p className="intro-who">
            {contact.linkedin_url ? (
              <a href={contact.linkedin_url} target="_blank" rel="noreferrer">
                {contact.name}
              </a>
            ) : (
              contact.name
            )}
          </p>
          <p className="intro-meta">
            {[contact.position, contact.company].filter(Boolean).join(" · ")}
            {contact.field === "technical" ? " · your field" : contact.field === "recruiting" ? " · recruiting" : ""}
          </p>
        </div>
        <div className="intro-actions">
          {recorded.has(contact.name) ? (
            <span className="intro-meta">Added</span>
          ) : (
            <Button
              variant="secondary"
              size="sm"
              disabled={busy}
              aria-label={`Plan to ask ${contact.name}`}
              onClick={() => void add({ connector_name: contact.name, direct: true, employee_position: contact.position })}
            >
              Plan to ask
            </Button>
          )}
        </div>
      </li>
    );
  }

  const sure = view?.contacts.filter((c) => c.match === "yes") ?? [];
  const maybe = view?.contacts.filter((c) => c.match === "maybe") ?? [];

  return (
    <div className="job-introductions">
      <button
        type="button"
        className="workspace-description-toggle"
        aria-expanded={open}
        aria-controls={`${ids}-body`}
        onClick={toggle}
      >
        {open ? "Hide introductions" : "Who can introduce me?"}
      </button>
      {open ? (
        <div id={`${ids}-body`} className="intro-body">
          <p className="intro-help">Ask before you apply: some companies do not count a referral that comes after.</p>
          {error ? (
            <p role="alert" className="error">
              {error}
            </p>
          ) : null}
          <p role="status" className="intro-help">
            {status}
          </p>
          {!view && !error ? <p className="intro-help">Loading…</p> : null}
          {view ? (
            <>
              {mine.length ? (
                <section aria-labelledby={`${ids}-asks`}>
                  <h4 id={`${ids}-asks`}>Your asks at {job.company}</h4>
                  <ul className="intro-list">
                    {mine.map((row) => (
                      <IntroductionRow
                        key={row.id}
                        row={row}
                        hide={row.job_id === job.id ? "job" : undefined}
                        onStatus={(r, next) => void act(() => updateIntroduction(r.id, { status: next }))}
                        onDelete={(r) => void act(() => deleteIntroduction(r.id), `Removed ${r.connector_name}.`)}
                      />
                    ))}
                  </ul>
                  <div className="intro-buttons">
                    {mine
                      .filter((r) => r.status === "to_ask")
                      .map((r) => (
                        <Button key={r.id} variant="secondary" size="sm" onClick={() => void copy([r])}>
                          Copy message to {r.connector_name}
                        </Button>
                      ))}
                  </div>
                </section>
              ) : null}

              <section aria-labelledby={`${ids}-first`}>
                <h4 id={`${ids}-first`}>People you know there</h4>
                <p className="intro-help">
                  Your own connections who mention {job.company}. Check that they work there now, then save the name below.
                </p>
                <ButtonLink
                  variant="secondary"
                  size="sm"
                  href={ownPeopleSearchUrl(job.company)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Search your connections for {job.company}
                </ButtonLink>
                {sure.length ? <ul className="intro-list">{sure.map(contactRow)}</ul> : null}
                {maybe.length ? (
                  <details className="intro-maybe">
                    <summary>Similar company names ({maybe.length})</summary>
                    <ul className="intro-list">{maybe.map(contactRow)}</ul>
                  </details>
                ) : null}
              </section>

              <section aria-labelledby={`${ids}-second`}>
                <h4 id={`${ids}-second`}>People your connections know</h4>
                {view.introducers.length ? (
                  <div className="intro-buttons">
                    {view.introducers.map((person) => (
                      <ButtonLink
                        key={person.id}
                        size="sm"
                        href={peopleSearchUrl(job.company, job.title, person.member_id)}
                        target="_blank"
                        rel="noreferrer"
                        onClick={() => {
                          setConnector(person.name);
                          setWorksThere(false);
                        }}
                      >
                        Who does {person.name} know at {job.company}?
                      </ButtonLink>
                    ))}
                  </div>
                ) : (
                  <p className="intro-help">
                    Has someone offered to introduce you? Add them on Discover, Introductions, and every job gets a
                    search of their connections.
                  </p>
                )}
                <p className="intro-help">
                  LinkedIn shows them to you: open the search, set Current companies to {job.company} so that only people who
                  work there now are left, and look for the
                  connection you share under each name. Then save the two names below.
                </p>
                <ButtonLink
                  variant="secondary"
                  size="sm"
                  href={peopleSearchUrl(job.company, job.title)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Search all connections for {job.company} {searchField(job.title)}
                </ButtonLink>
              </section>

              <section aria-labelledby={`${ids}-save`}>
                <h4 id={`${ids}-save`}>Save who to ask</h4>
                <form className="intro-form" onSubmit={(e) => void submit(e)}>
                  <label className="field">
                    <span>Your connection</span>
                    <input value={connector} maxLength={256} required autoComplete="off" onChange={(e) => setConnector(e.target.value)} />
                  </label>
                  {worksThere ? null : (
                    <label className="field">
                      <span>Knows (optional)</span>
                      <input value={employee} maxLength={256} autoComplete="off" onChange={(e) => setEmployee(e.target.value)} />
                    </label>
                  )}
                  <label className="field">
                    <span>Their job (optional)</span>
                    <input value={position} maxLength={512} autoComplete="off" onChange={(e) => setPosition(e.target.value)} />
                  </label>
                  <label className="intro-check">
                    <input type="checkbox" checked={worksThere} onChange={(e) => setWorksThere(e.target.checked)} />{" "}
                    My connection works at {job.company}
                  </label>
                  <Button type="submit" size="sm" disabled={busy}>
                    Save
                  </Button>
                </form>
              </section>
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
