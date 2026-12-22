import { useId, useState } from "react";
import type { FormEvent } from "react";
import { askFormQuestion, deleteFormQuestion, saveFormAnswer } from "../../api/applyKit";
import type { FormQuestion } from "../../api/applyKit";
import { extractApiDetail } from "../../lib/api-errors";
import { Button, SectionCard } from "../ui";

function QuestionItem({
  jobId,
  item,
  onChange,
  onRemoved,
}: {
  jobId: string;
  item: FormQuestion;
  onChange: (next: FormQuestion) => void;
  onRemoved: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(item.answer);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function save() {
    if (draft === item.answer) return;
    try {
      onChange(await saveFormAnswer(jobId, item.id, draft));
      setNote("Saved");
      setError(null);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(draft);
      setNote("Copied");
    } catch {
      setNote("Select the text to copy it");
    }
  }

  async function remove() {
    try {
      await deleteFormQuestion(jobId, item.id);
      onRemoved();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  return (
    <li className="form-question">
      <label htmlFor={id}>{item.question}</label>
      <textarea
        id={id}
        rows={Math.min(10, Math.max(3, Math.ceil(draft.length / 42)))}
        value={draft}
        placeholder="Write your answer"
        onChange={(event) => {
          setDraft(event.target.value);
          setNote("");
        }}
        onBlur={() => void save()}
      />
      {item.reason ? <p className="form-question-reason">{item.reason}</p> : null}
      <div className="form-question-actions">
        <Button size="sm" onClick={() => void copy()} disabled={!draft.trim()}>
          Copy answer
        </Button>
        <Button size="sm" variant="ghost" aria-label={`Remove: ${item.question}`} onClick={() => void remove()}>
          Remove
        </Button>
        <span role="status">{note}</span>
      </div>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
    </li>
  );
}

/** Paste a question from the form, get a draft answer to check and copy. */
export function FormQuestions({ jobId, initial }: { jobId: string; initial: FormQuestion[] }) {
  const id = useId();
  const [items, setItems] = useState(initial);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const made = await askFormQuestion(jobId, question.trim());
      setItems((now) => [made, ...now]);
      setQuestion("");
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <SectionCard
      title="Questions"
      description="Paste a question from the form. Your fixed answers come first; otherwise Claude drafts one from your profile and resume. Check it before you use it."
    >
      <form className="form-question-ask" onSubmit={(event) => void ask(event)}>
        <label htmlFor={id}>Question from the form</label>
        <textarea id={id} rows={2} value={question} onChange={(event) => setQuestion(event.target.value)} />
        <Button type="submit" variant="secondary" aria-disabled={busy ? "true" : undefined} disabled={!question.trim()}>
          {busy ? "Drafting, up to a minute…" : "Draft an answer"}
        </Button>
      </form>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      {items.length > 0 ? (
        <ul className="form-question-list">
          {items.map((item) => (
            <QuestionItem
              key={item.id}
              jobId={jobId}
              item={item}
              onChange={(next) => setItems((now) => now.map((row) => (row.id === next.id ? next : row)))}
              onRemoved={() => setItems((now) => now.filter((row) => row.id !== item.id))}
            />
          ))}
        </ul>
      ) : null}
    </SectionCard>
  );
}
