import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  addIntroducer,
  createIntroduction,
  deleteIntroducer,
  deleteIntroduction,
  listIntroducers,
  listIntroductions,
  updateIntroduction,
} from "../../api/introductions";
import type { Introducer, Introduction } from "../../api/introductions";
import { extractApiDetail } from "../../lib/api-errors";
import { DiscoverSection } from "../discover/DiscoverSection";
import { Button, EmptyState } from "../ui";
import { IntroductionRow } from "./IntroductionRow";
import { askMessage, connectors } from "./introductionModel";

/** Who can introduce you, and everyone you could ask, grouped by person. */
export function IntroductionsSection() {
  const [introducers, setIntroducers] = useState<Introducer[] | null>(null);
  const [introducer, setIntroducer] = useState("");
  const [link, setLink] = useState("");
  const [rows, setRows] = useState<Introduction[] | null>(null);
  const [name, setName] = useState("");
  const [employee, setEmployee] = useState("");
  const [position, setPosition] = useState("");
  const [company, setCompany] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);

  const load = useCallback(async () => {
    const [helpers, list] = await Promise.all([listIntroducers(), listIntroductions()]);
    if (!mounted.current) return;
    setIntroducers(helpers);
    setRows(list);
  }, []);

  const act = useCallback(
    async (work: () => Promise<string | void>) => {
      setBusy(true);
      setError(null);
      try {
        const done = await work();
        await load();
        if (mounted.current) setStatus(done ?? "");
        return true;
      } catch (err: unknown) {
        if (mounted.current) setError(extractApiDetail(err));
        return false;
      } finally {
        if (mounted.current) setBusy(false);
      }
    },
    [load],
  );

  useEffect(() => {
    mounted.current = true;
    void act(async () => {});
    return () => {
      mounted.current = false;
    };
  }, [act]);

  const groups = useMemo(() => connectors(rows ?? []), [rows]);

  async function submitIntroducer(event: FormEvent) {
    event.preventDefault();
    if (busy || !introducer.trim() || !link.trim()) return;
    const saved = await act(async () => {
      await addIntroducer(introducer, link);
      return `Saved ${introducer.trim()}. Open a job and press Who can introduce me?`;
    });
    if (saved) {
      setIntroducer("");
      setLink("");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !name.trim() || !employee.trim() || !company.trim()) return;
    const saved = await act(async () => {
      await createIntroduction({ connector_name: name, employee_name: employee, employee_position: position, company });
      return `Saved ${employee.trim()}.`;
    });
    if (saved) {
      // The name of who to ask stays: the next person is often for them too.
      setEmployee("");
      setPosition("");
      setCompany("");
    }
  }

  async function copy(toAsk: Introduction[]) {
    try {
      await navigator.clipboard.writeText(askMessage(toAsk));
      setStatus(`Message to ${toAsk[0].connector_name} copied. Send it yourself, then mark these as asked.`);
    } catch {
      setError("The message could not be copied.");
    }
  }

  return (
    <>
      <DiscoverSection
        title="Introductions"
        description="People who could introduce you, and what to ask each of them. You send every message yourself."
      >
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : null}
        <p role="status" className="intro-help">
          {status}
        </p>
        {rows && !groups.length ? (
          <EmptyState
            title="Nobody to ask yet"
            description="Open a job and press Who can introduce me?, or add someone below."
          />
        ) : null}
        {groups.map((person) => (
          <section key={person.name.toLowerCase()} className="intro-person" aria-label={person.name}>
            <header className="intro-person-header">
              <h4>{person.name}</h4>
              {person.toAsk.length ? (
                <div className="intro-buttons">
                  <Button size="sm" variant="secondary" aria-label={`Copy message to ${person.name}`} onClick={() => void copy(person.toAsk)}>
                    Copy message
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    aria-label={`Mark ${person.name} as asked`}
                    onClick={() =>
                      void act(async () => {
                        for (const row of person.toAsk) await updateIntroduction(row.id, { status: "asked" });
                        return `${person.name} marked as asked.`;
                      })
                    }
                  >
                    Mark as asked
                  </Button>
                </div>
              ) : null}
            </header>
            {person.waiting ? (
              <p className="intro-help">
                The message covers {person.toAsk.length} of them. The other {person.waiting} can wait for the next one.
              </p>
            ) : null}
            <ul className="intro-list">
              {person.rows.map((row) => (
                <IntroductionRow
                  key={row.id}
                  row={row}
                  hide="connector"
                  onStatus={(r, next) => void act(async () => void (await updateIntroduction(r.id, { status: next })))}
                  onDelete={(r) => void act(async () => void (await deleteIntroduction(r.id)))}
                />
              ))}
            </ul>
          </section>
        ))}
        <form className="intro-form" onSubmit={(e) => void submit(e)}>
          <label className="field">
            <span>Who to ask</span>
            <input value={name} maxLength={256} required autoComplete="off" onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span>Person they may know</span>
            <input value={employee} maxLength={256} required autoComplete="off" onChange={(e) => setEmployee(e.target.value)} />
          </label>
          <label className="field">
            <span>Company</span>
            <input value={company} maxLength={512} required autoComplete="off" onChange={(e) => setCompany(e.target.value)} />
          </label>
          <label className="field">
            <span>Their job (optional)</span>
            <input value={position} maxLength={512} autoComplete="off" onChange={(e) => setPosition(e.target.value)} />
          </label>
          <Button type="submit" size="sm" disabled={busy}>
            Add
          </Button>
        </form>
      </DiscoverSection>

      <DiscoverSection
        title="People who can introduce you"
        description="Save someone once, and every job gets a button that searches their LinkedIn connections at that company."
      >
        {introducers?.length ? (
          <ul className="intro-list">
            {introducers.map((person) => (
              <li className="intro-row" key={person.id}>
                <div className="intro-main">
                  <p className="intro-who">{person.name}</p>
                </div>
                <div className="intro-actions">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    aria-label={`Remove ${person.name}`}
                    onClick={() =>
                      void act(async () => {
                        await deleteIntroducer(person.id);
                        return `Removed ${person.name}.`;
                      })
                    }
                  >
                    Remove
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
        <ol className="intro-steps">
          <li>In LinkedIn, search for any company, choose People, then All filters.</li>
          <li>Under Connections of, pick the person, and show the results.</li>
          <li>Copy the whole address of that page and paste it here.</li>
        </ol>
        <form className="intro-form" onSubmit={(e) => void submitIntroducer(e)}>
          <label className="field">
            <span>Their name</span>
            <input value={introducer} maxLength={256} required autoComplete="off" onChange={(e) => setIntroducer(e.target.value)} />
          </label>
          <label className="field">
            <span>LinkedIn search address</span>
            <input value={link} maxLength={4096} required autoComplete="off" onChange={(e) => setLink(e.target.value)} />
          </label>
          <Button type="submit" size="sm" disabled={busy}>
            Save person
          </Button>
        </form>
      </DiscoverSection>
    </>
  );
}
