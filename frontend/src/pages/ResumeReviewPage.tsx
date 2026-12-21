import { useEffect, useMemo, useState } from "react";
import { useParams, Link } from "react-router-dom";
import {
  ApiError,
  acceptSuggestion,
  applyResumeSuggestions,
  getResumeSuggestions,
  getResumeVersion,
  getRun,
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
import { ResumeDownloadActions } from "../components/ResumeDownloadActions";
import { ResumeReviewWorkspace } from "../components/review/ResumeReviewWorkspace";
import type { WorkflowStep } from "../components/review/WorkflowRail";
import type { SectionEntryChoice } from "../components/review/ReviewPanel";
import { EmptyState } from "../components/ui";

/**
 * Resume Review workspace (task 114). Replaces the earlier card stack with a
 * three-panel, Word-like document review surface: workflow rail (left), live
 * resume document preview (center), and AI change panel (right). Data still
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
  // Provider summary (task 129) for the compact provenance strip.
  const [providerSummary, setProviderSummary] =
    useState<ProviderSummary | null>(null);

  useEffect(() => {
    if (!versionId) return;
    let cancelled = false;
    getResumeSuggestions(versionId)
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setLoadError(
            "This draft has no AI suggestions to review. Suggestions are " +
              "produced by newer tailoring runs.",
          );
        } else {
          setLoadError("Failed to load resume suggestions.");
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

  const acceptedCount = useMemo(
    () =>
      data ? data.suggestions.filter((s) => s.status === "accepted").length : 0,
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
    setBusyId(suggestionId);
    setActionError(null);
    try {
      replaceSuggestion(await action());
    } catch {
      setActionError("Could not update the suggestion. Please try again.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleApply() {
    if (!versionId) return;
    setIsApplying(true);
    setActionError(null);
    setApplyMessage(null);
    try {
      const result = await applyResumeSuggestions(versionId);
      const left = data?.removed_entries?.length ?? 0;
      setApplyMessage(
        `Applied ${result.accepted_count} accepted suggestion${
          result.accepted_count === 1 ? "" : "s"
        } to the working resume${
          left ? `, with ${left} entr${left === 1 ? "y" : "ies"} left out` : ""
        }. Rejected suggestions were taken out.`,
      );
      // Refresh so applied_at / working_resume reflect the new state.
      const refreshed = await getResumeSuggestions(versionId);
      setData(refreshed);
    } catch {
      setActionError("Could not apply suggestions. Please try again.");
    } finally {
      setIsApplying(false);
    }
  }

  const steps = useMemo<WorkflowStep[]>(() => {
    const exported = Boolean(data?.applied_at);
    return [
      { label: "Job", status: "complete" },
      { label: "Evidence", status: "complete" },
      { label: "Tailoring", status: "complete" },
      { label: "Review", status: "active" },
      { label: "Export", status: exported ? "complete" : "blocked" },
    ];
  }, [data?.applied_at]);

  if (loadError) {
    return (
      <div className="page">
        <EmptyState
          title="No suggestions to review"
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
        <p>Loading review workspace…</p>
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
      acceptedCount={acceptedCount}
      totalCount={data.suggestions.length}
      appliedAt={data.applied_at}
      onApply={handleApply}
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
