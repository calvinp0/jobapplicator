import { useEffect, useMemo, useState } from "react";
import { useParams, Link } from "react-router-dom";
import {
  ApiError,
  acceptSuggestion,
  applyResumeSuggestions,
  getResumeSuggestions,
  getResumeVersion,
  getRun,
  getRunRecruiterReview,
  rejectSuggestion,
  reviseSuggestion,
  setEntryRemoved,
} from "../api";
import type {
  ProviderSummary,
  ResumeSuggestion,
  ResumeSuggestions,
} from "../api/types";
import { buildPreviewDocument } from "../lib/reviewModel";
import { NewerDraftNotice } from "../components/review/NewerDraftNotice";
import { ResumeDownloadActions } from "../components/ResumeDownloadActions";
import { ResumeReviewWorkspace } from "../components/review/ResumeReviewWorkspace";
import type { WorkflowStep } from "../components/review/WorkflowRail";
import type { SectionEntryChoice } from "../components/review/ReviewPanel";
import { StillWorthChecking } from "../components/review/StillWorthChecking";
import { EmptyState } from "../components/ui";

/**
 * Resume Review workspace (task 114). Replaces the earlier card stack with a
 * three-panel, Word-like document review surface: workflow rail (left), live
 * resume document preview (center), and the changes made (right). Data still
 * comes from the task-113 suggestion endpoints; the structured ``base_resume``
 * / ``working_resume`` now power the document preview.
 */
export function ResumeReviewPage() {
  const { versionId } = useParams<{ versionId: string }>();
  const [data, setData] = useState<ResumeSuggestions | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [isApplying, setIsApplying] = useState(false);
  const [applyMessage, setApplyMessage] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [busyEntryId, setBusyEntryId] = useState<string | null>(null);
  // The run that produced this draft — needed for the DOCX download/export
  // actions, which key off the run's ``output/`` artifacts.
  const [runId, setRunId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  // Provider summary (task 129) for the compact provenance strip.
  const [providerSummary, setProviderSummary] =
    useState<ProviderSummary | null>(null);

  // The reviewer's remaining comments on this draft.
  const [review, setReview] = useState<string | null>(null);
  // The resume on disk is behind the choices made here.
  const [needsUpdate, setNeedsUpdate] = useState(false);

  useEffect(() => {
    if (!versionId) return;
    let cancelled = false;
    getResumeSuggestions(versionId)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setNeedsUpdate(!result.applied_at && result.suggestions.some((s) => s.status === "rejected"));
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setLoadError(
            "This draft has no list of changes. Newer drafts come with one.",
          );
        } else {
          setLoadError("The changes could not be loaded. Reload the page to try again.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [versionId]);

  // Resolve the originating run so the workspace can offer a DOCX download
  // and show the provider provenance strip (task 129). Best-effort: a draft
  // without a backing run simply hides both.
  useEffect(() => {
    if (!versionId) return;
    let cancelled = false;
    getResumeVersion(versionId)
      .then((version) => {
        if (cancelled) return null;
        setRunId(version.claude_run_id);
        setJobId(version.job_id);
        return version.claude_run_id ? getRun(version.claude_run_id) : null;
      })
      .then((run) => {
        if (!cancelled && run) setProviderSummary(run.provider_summary ?? null);
      })
      .catch(() => {
        if (!cancelled) {
          setRunId(null);
          setProviderSummary(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [versionId]);

  // Best-effort too: older runs have no review.
  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    getRunRecruiterReview(runId)
      .then((result) => {
        if (!cancelled) setReview(result.available ? result.content : null);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const document = useMemo(
    () => (data ? buildPreviewDocument(data) : null),
    [data],
  );

  // Default the selection to the first section that actually has suggestions,
  // so the right panel opens on something meaningful.
  useEffect(() => {
    if (!document || selectedKey !== null) return;
    const firstWithSuggestions = document.sections.find(
      (s) => s.suggestions.length > 0,
    );
    const fallback = document.sections[0];
    const target = firstWithSuggestions ?? fallback;
    if (target) setSelectedKey(target.key);
  }, [document, selectedKey]);

  const selectedSection = useMemo(
    () =>
      document?.sections.find((s) => s.key === selectedKey) ?? null,
    [document, selectedKey],
  );

  // The selected section's entries as the draft has them, so one left out
  // can be put back.
  const sectionEntries = useMemo<SectionEntryChoice[]>(() => {
    if (!data?.base_resume || !selectedSection) return [];
    const wanted = selectedSection.structured;
    const section = data.base_resume.sections.find((s) =>
      wanted?.id ? s.id === wanted.id : s.heading === selectedSection.heading,
    );
    if (!section?.id) return [];
    const removed = new Set(
      (data.removed_entries ?? [])
        .filter((e) => e.section_id === section.id)
        .map((e) => e.entry_id),
    );
    return (section.entries ?? [])
      .filter((entry) => entry.id)
      .map((entry) => ({
        sectionId: section.id!,
        entryId: entry.id!,
        label:
          [entry.title || entry.degree, entry.organization || entry.institution]
            .filter(Boolean)
            .join(", ") || entry.id!,
        removed: removed.has(entry.id!),
      }));
  }, [data, selectedSection]);

  async function handleToggleEntry(entry: SectionEntryChoice) {
    if (!versionId) return;
    setBusyEntryId(entry.entryId);
    setActionError(null);
    setApplyMessage(null);
    try {
      await setEntryRemoved(
        versionId,
        { section_id: entry.sectionId, entry_id: entry.entryId },
        !entry.removed,
      );
      // Rebuild at once, so the preview shows the resume with or without it.
      await applyResumeSuggestions(versionId);
      setData(await getResumeSuggestions(versionId));
      setApplyMessage(
        entry.removed
          ? `Put back ${entry.label}.`
          : `Left out ${entry.label}. Put it back from this panel at any time.`,
      );
    } catch {
      setActionError(`Could not change ${entry.label}. Please try again.`);
    } finally {
      setBusyEntryId(null);
    }
  }

  const undoneCount = useMemo(
    () =>
      data ? data.suggestions.filter((s) => s.status === "rejected").length : 0,
    [data],
  );

  function replaceSuggestion(updated: ResumeSuggestion) {
    setData((prev) =>
      prev
        ? {
            ...prev,
            suggestions: prev.suggestions.map((s) =>
              s.id === updated.id ? updated : s,
            ),
          }
        : prev,
    );
  }

  async function runAction(
    suggestionId: string,
    action: () => Promise<ResumeSuggestion>,
  ) {
    if (!versionId) return;
    const before = data?.suggestions.find((s) => s.id === suggestionId)?.status;
    setBusyId(suggestionId);
    setActionError(null);
    setApplyMessage(null);
    try {
      const updated = await action();
      replaceSuggestion(updated);
      // Only undoing a change, or putting one back, alters the resume.
      if ((updated.status === "rejected") !== (before === "rejected")) {
        await updateResume(
          updated.status === "rejected"
            ? "Undone. Your resume has the old wording back."
            : "Put back. The change is in your resume again.",
        );
      }
    } catch {
      setActionError("Could not save that. Please try again.");
    } finally {
      setBusyId(null);
    }
  }

  /** Rebuild the resume from the choices made here, and show the result. */
  async function updateResume(done: string) {
    if (!versionId) return;
    setIsApplying(true);
    setActionError(null);
    setApplyMessage(null);
    try {
      await applyResumeSuggestions(versionId);
      setNeedsUpdate(false);
      setData(await getResumeSuggestions(versionId));
      setApplyMessage(done);
    } catch {
      setNeedsUpdate(true);
      setActionError("Your choice is saved, but the resume was not updated. Press Update my resume to try again.");
    } finally {
      setIsApplying(false);
    }
  }

  // The draft can be downloaded at any time, reviewed or not.
  const steps: WorkflowStep[] = [
    { label: "Job", status: "complete" },
    { label: "Evidence", status: "complete" },
    { label: "Tailoring", status: "complete" },
    { label: "Review", status: "active" },
    { label: "Export", status: "pending" },
  ];

  if (loadError) {
    return (
      <div className="page">
        <EmptyState
          title="No changes to show"
          description={loadError}
          actions={
            versionId ? (
              <Link to={`/resume-versions/${versionId}`}>Back to draft</Link>
            ) : null
          }
        />
      </div>
    );
  }

  if (!data || !document) {
    return (
      <div className="page">
        <p>Loading the changes…</p>
      </div>
    );
  }

  const targetLine = [data.target_job_title, data.target_company]
    .filter(Boolean)
    .join(" · ");

  return (
    <ResumeReviewWorkspace
      targetLine={targetLine}
      backLink={
        versionId ? (
          <Link
            className="review-back-link ui-button ui-button-secondary ui-button-sm"
            to={`/resume-versions/${versionId}`}
          >
            ← Draft
          </Link>
        ) : null
      }
      steps={steps}
      document={document}
      selectedKey={selectedKey}
      selectedSection={selectedSection}
      onSelectSection={setSelectedKey}
      busyId={busyId}
      onAccept={(s) =>
        runAction(s.id, () => acceptSuggestion(versionId!, s.id))
      }
      onReject={(s) =>
        runAction(s.id, () => rejectSuggestion(versionId!, s.id))
      }
      onRevise={(s, instruction) =>
        runAction(s.id, () => reviseSuggestion(versionId!, s.id, instruction))
      }
      undoneCount={undoneCount}
      totalCount={data.suggestions.length}
      needsUpdate={needsUpdate}
      remarks={
        <>
          {jobId && versionId ? <NewerDraftNotice jobId={jobId} versionId={versionId} /> : null}
          <StillWorthChecking review={review} />
        </>
      }
      onApply={() => void updateResume("Your resume is up to date.")}
      isApplying={isApplying}
      applyMessage={applyMessage}
      actionError={actionError}
      downloadActions={
        runId ? <ResumeDownloadActions runId={runId} showExport /> : null
      }
      providerSummary={providerSummary}
      sectionEntries={sectionEntries}
      busyEntryId={busyEntryId}
      onToggleEntry={(entry) => void handleToggleEntry(entry)}
    />
  );
}
