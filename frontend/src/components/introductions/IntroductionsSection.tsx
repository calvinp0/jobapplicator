import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import {
  createIntroduction,
  deleteContacts,
  deleteIntroduction,
  getContacts,
  importContacts,
  listIntroductions,
  updateIntroduction,
} from "../../api/introductions";
import type { ContactsState, Introduction } from "../../api/introductions";
import { extractApiDetail } from "../../lib/api-errors";
import { DiscoverSection } from "../discover/DiscoverSection";
import { Button, EmptyState } from "../ui";
import { IntroductionRow } from "./IntroductionRow";
import { askMessage, connectors } from "./introductionModel";

const people = (n: number) => `${n} ${n === 1 ? "connection" : "connections"}`;

/** Your connections, and everyone you could ask, grouped by person. */
export function IntroductionsSection() {
  const [contacts, setContacts] = useState<ContactsState | null>(null);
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
    const [state, list] = await Promise.all([getContacts(), listIntroductions()]);
    if (!mounted.current) return;
    setContacts(state);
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

  function pickFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    void act(async () => `${people((await importContacts(await file.text())).total)} imported.`);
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
        title="Your LinkedIn connections"
        description="Used only on this app's own server, to show who you know at a job's company."
      >
        <p>
          {contacts === null
            ? "Loading…"
            : contacts.total
              ? `${people(contacts.total)}, imported ${new Date(contacts.imported_at ?? "").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}.`
              : "None imported yet."}
        </p>
        <ol className="intro-steps">
          <li>In LinkedIn, open Settings, Data privacy, Get a copy of your data, and ask for Connections.</li>
          <li>When LinkedIn emails you the download, unzip it.</li>
          <li>Choose the file named Connections.csv here. A new file replaces the last one.</li>
        </ol>
        <div className="intro-buttons">
          <label className="field">
            <span>Connections.csv</span>
            <input type="file" accept=".csv,text/csv" disabled={busy} onChange={pickFile} />
          </label>
          {contacts?.total ? (
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Delete your imported connections from this app?")) {
                  void act(async () => {
                    await deleteContacts();
                    return "Imported connections deleted.";
                  });
                }
              }}
            >
              Delete imported connections
            </Button>
          ) : null}
        </div>
        <p className="intro-help">Email addresses in the file are not kept, and no name is sent to an AI model.</p>
      </DiscoverSection>
    </>
  );
}
