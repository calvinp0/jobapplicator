import { useMemo } from "react";
import { reviewRemarks } from "../../lib/reviewRemarks";

/**
 * What the recruiter review of this draft still asks for. JobApply corrects a
 * draft once, so these were not acted on; nothing here is in the resume yet.
 */
export function StillWorthChecking({ review, open = false }: { review: string | null; open?: boolean }) {
  const { verdict, groups } = useMemo(() => reviewRemarks(review), [review]);
  if (groups.length === 0) return null;
  return (
    <details className="still-checking" open={open}>
      <summary>
        Still worth checking
        {verdict ? <span className="muted"> · reviewer said: {verdict}</span> : null}
      </summary>
      <p className="muted">The reviewer's remaining comments. These have not been changed in your resume.</p>
      {groups.map((group) => (
        <section key={group.title}>
          <h3>{group.title}</h3>
          <ul>
            {group.items.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
    </details>
  );
}
