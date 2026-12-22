import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getSentResume, sentResumeUrl } from "../../api/applyKit";
import type { SentResume } from "../../api/applyKit";

/** Which file the employer got, on the application's own page. */
export function SentResumeLine({ jobId }: { jobId: string }) {
  const [sent, setSent] = useState<SentResume | null | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    getSentResume(jobId)
      .then((row) => !cancelled && setSent(row))
      .catch(() => {
        // Extra information: the page is whole without it.
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  if (sent === undefined) return null;
  return (
    <p className="sent-resume">
      {sent ? (
        <>
          Resume sent: <a href={sentResumeUrl(jobId)} download>{sent.name}</a> ({sent.source}).{" "}
          <Link to={`/jobs/${jobId}/apply`}>Change</Link>
        </>
      ) : (
        <>
          Which resume was sent is not recorded. <Link to={`/jobs/${jobId}/apply`}>Record it</Link>
        </>
      )}
    </p>
  );
}
