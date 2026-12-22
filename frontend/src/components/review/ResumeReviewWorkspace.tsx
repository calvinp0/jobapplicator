import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { usePhone } from "../../lib/phone";
import type { PreviewDocument, PreviewSection } from "../../lib/reviewModel";
import type { ProviderSummary, ResumeSuggestion } from "../../api/types";
import { Button, Tabs } from "../ui";
import { ProvenanceStrip } from "../ProviderTrace";
import { WorkflowRail } from "./WorkflowRail";
import type { WorkflowStep } from "./WorkflowRail";
import { ResumeDocumentPreview } from "./ResumeDocumentPreview";
import { ReviewPanel } from "./ReviewPanel";
import type { SectionEntryChoice } from "./ReviewPanel";

interface ResumeReviewWorkspaceProps {
  targetLine: string;
  backLink: ReactNode;
  steps: WorkflowStep[];
  document: PreviewDocument;
  selectedKey: string | null;
  selectedSection: PreviewSection | null;
  onSelectSection: (key: string) => void;
  busyId: string | null;
  onAccept: (suggestion: ResumeSuggestion) => void;
  onReject: (suggestion: ResumeSuggestion) => void;
  onRevise: (suggestion: ResumeSuggestion, instruction: string) => void;
  acceptedCount: number;
  totalCount: number;
  appliedAt: string | null;
  onApply: () => void;
  isApplying: boolean;
  applyMessage: string | null;
  actionError: string | null;
  /** Resume download/export actions (task 122), rendered in the top bar. */
  downloadActions?: ReactNode;
  /** Provider summary (task 129) for the compact provenance strip. */
  providerSummary?: ProviderSummary | null;
  sectionEntries?: SectionEntryChoice[];
  busyEntryId?: string | null;
  onToggleEntry?: (entry: SectionEntryChoice) => void;
}

function isUndecided(suggestion: ResumeSuggestion): boolean {
  return suggestion.status === "pending" || suggestion.status === "revised";
}

/**
 * The three-panel resume review workspace (task 114):
 *   left   — workflow rail
 *   center — live resume document preview
 *   right  — AI change review panel
 * A slim top bar carries the document title, review progress, and the
 * Apply action so the surface reads as a document editor, not a dashboard.
 *
 * On a phone the panels take turns: tapping a section of the resume opens its
 * suggestions, and going back returns to that section.
 */
export function ResumeReviewWorkspace({
  targetLine,
  backLink,
  steps,
  document,
  selectedKey,
  selectedSection,
  onSelectSection,
  busyId,
  onAccept,
  onReject,
  onRevise,
  acceptedCount,
  totalCount,
  appliedAt,
  onApply,
  isApplying,
  applyMessage,
  actionError,
  downloadActions,
  providerSummary,
  sectionEntries,
  busyEntryId,
  onToggleEntry,
}: ResumeReviewWorkspaceProps) {
  const phone = usePhone();
  const [phonePanel, setPhonePanel] = useState<"resume" | "suggestions">(
    "resume",
  );
  const undecided = document.sections
    .flatMap((section) => section.suggestions)
    .filter(isUndecided).length;
  const grid = useRef<HTMLDivElement>(null);
  const shownPanel = useRef(phonePanel);

  // After the panels swap: suggestions start at the top, and the resume is
  // back at the section being reviewed.
  useEffect(() => {
    if (shownPanel.current === phonePanel) return;
    shownPanel.current = phonePanel;
    const target =
      phonePanel === "resume"
        ? grid.current?.querySelector(".doc-section-selected")
        : grid.current;
    target?.scrollIntoView?.({ block: "start" });
  }, [phonePanel]);

  const preview = (
    <ResumeDocumentPreview
      document={document}
      selectedKey={selectedKey}
      onSelectSection={(key) => {
        onSelectSection(key);
        if (phone) setPhonePanel("suggestions");
      }}
    />
  );
  const review = (
    <ReviewPanel
      section={selectedSection}
      busyId={busyId}
      onAccept={onAccept}
      onReject={onReject}
      onRevise={onRevise}
      entries={sectionEntries}
      busyEntryId={busyEntryId}
      onToggleEntry={onToggleEntry}
    />
  );

  return (
    <div className="review-workspace" data-testid="review-workspace">
      <header className="review-topbar">
        <div className="review-topbar-lead">
          {backLink}
          <div className="review-topbar-titles">
            <h1 className="review-topbar-title">Resume Review</h1>
            {targetLine ? (
              <p className="review-topbar-subtitle">{targetLine}</p>
            ) : null}
            <ProvenanceStrip summary={providerSummary} />
          </div>
        </div>
        <div className="review-topbar-actions">
          <span className="review-progress" data-testid="accepted-count">
            {acceptedCount} accepted · {totalCount} total
            {appliedAt ? " · working resume saved" : ""}
          </span>
          {downloadActions}
          <Button
            variant="primary"
            size="sm"
            onClick={onApply}
            disabled={isApplying}
            data-testid="apply-suggestions"
          >
            {isApplying ? "Applying…" : "Apply my review"}
          </Button>
        </div>
      </header>

      {actionError ? (
        <p className="review-banner review-banner-error" role="alert">
          {actionError}
        </p>
      ) : null}
      {applyMessage ? (
        <p
          className="review-banner review-banner-success"
          role="status"
          data-testid="apply-message"
        >
          {applyMessage}
        </p>
      ) : null}

      {phone ? (
        <div className="review-phone" ref={grid}>
          <Tabs
            label="Review"
            idPrefix="review"
            tabs={[
              { key: "resume", label: "Resume" },
              { key: "suggestions", label: "Suggestions", count: undecided },
            ]}
            active={phonePanel}
            onChange={setPhonePanel}
          >
            {phonePanel === "resume" ? (
              preview
            ) : (
              <>
                <label className="review-phone-section">
                  Section
                  <select
                    value={selectedKey ?? ""}
                    onChange={(event) => onSelectSection(event.target.value)}
                  >
                    {document.sections.map((section) => {
                      const open = section.suggestions.filter(isUndecided).length;
                      return (
                        <option key={section.key} value={section.key}>
                          {open > 0
                            ? `${section.heading} (${open} to review)`
                            : section.heading}
                        </option>
                      );
                    })}
                  </select>
                </label>
                {review}
              </>
            )}
          </Tabs>
        </div>
      ) : (
        <div className="review-grid">
          <WorkflowRail steps={steps} />
          <main className="review-center">{preview}</main>
          <div className="review-panel-column" data-testid="review-panel-column">
            {review}
          </div>
        </div>
      )}
    </div>
  );
}
