import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getRun, listResumeVersions, listRevisionFeedbacks } from "../../api";
import type { ClaudeRun } from "../../api";
import { usePollWhile } from "../jobs/usePollWhile";

const POLL_MS = 5000;
/** The server asks for the correction a few seconds after saving the draft. */
const LOOKS_WITHOUT_ONE = 4;

interface Props {
  jobId: string;
  versionId: string;
  /** Each time the follow-up draft's run is read. */
  onRun?: (run: ClaudeRun) => void;
}

interface Followup {
  automatic: boolean;
  state: "working" | "ready" | "failed";
  newerId: string | null;
}

/**
 * Says when this draft is still being corrected, or has a newer version.
 * The server reviews each first draft and corrects it once by itself, so
 * without this a first draft looks finished while the better one is written.
 */
export function NewerDraftNotice({ jobId, versionId, onRun }: Props) {
  const [followup, setFollowup] = useState<Followup | null>(null);
  const [looks, setLooks] = useState(0);
  useEffect(() => {
    setFollowup(null);
    setLooks(0);
  }, [versionId]);

  const look = useCallback(async () => {
    setLooks((n) => n + 1);
    const newest = (await listRevisionFeedbacks(jobId))
      .filter((f) => f.source_resume_version_id === versionId && f.followup_claude_run_id)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
    if (!newest) return;
    const run = await getRun(newest.followup_claude_run_id!);
    const newer =
      run.status === "imported" ? (await listResumeVersions()).find((v) => v.claude_run_id === run.id) : undefined;
    setFollowup({
      automatic: newest.origin === "quality_gate",
      state: newer ? "ready" : run.status === "failed" ? "failed" : "working",
      newerId: newer?.id ?? null,
    });
    onRun?.(run);
  }, [jobId, versionId, onRun]);

  usePollWhile({
    active: followup ? followup.state === "working" : looks < LOOKS_WITHOUT_ONE,
    key: versionId,
    intervalMs: POLL_MS,
    immediate: true,
    tick: look,
  });

  if (!followup) return null;
  const { automatic, state, newerId } = followup;
  return (
    <div className={`newer-draft newer-draft-${state}`} role="status">
      {state === "working" ? (
        <>
          <strong>{automatic ? "Not final yet: JobApply is still correcting this draft." : "Your change is being made."}</strong>{" "}
          The new version usually takes 5 to 8 minutes and will be linked here. Wait for it before you send this one.
        </>
      ) : state === "ready" ? (
        <>
          <strong>{automatic ? "A corrected version of this draft is ready." : "A newer version of this draft is ready."}</strong>{" "}
          <Link to={`/resume-versions/${newerId}`}>Open the newer version</Link>
        </>
      ) : (
        <>{automatic ? "The automatic correction did not finish" : "The change did not finish"}, so this is still the latest version.</>
      )}
    </div>
  );
}
