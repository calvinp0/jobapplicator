import { useEffect, useState } from "react";

/** One thing a form asks for. A tap anywhere on it copies it. */
export function CopyRow({ label, value, long = false }: { label: string; value: string; long?: boolean }) {
  const [state, setState] = useState<"" | "copied" | "failed">("");

  useEffect(() => {
    if (!state) return undefined;
    const timer = window.setTimeout(() => setState(""), 2000);
    return () => window.clearTimeout(timer);
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setState("copied");
    } catch {
      setState("failed");
    }
  }

  return (
    <li>
      <button type="button" className="copy-row" aria-label={`Copy ${label}`} onClick={() => void copy()}>
        <span className="copy-row-label">{label}</span>
        <span className={long ? "copy-row-value copy-row-long" : "copy-row-value"}>{value}</span>
        <span className="copy-row-action" aria-live="polite">
          {state === "copied" ? "Copied" : state === "failed" ? "Select it by hand" : "Copy"}
        </span>
      </button>
    </li>
  );
}
