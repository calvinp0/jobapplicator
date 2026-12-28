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
  undoneCount: number;
  totalCount: number;
  /** True when the resume does not have your latest choices in it yet. */
  needsUpdate: boolean;
  /** The reviewer's remaining comments, shown above the resume. */
  remarks?: ReactNode;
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

/**
 * The three-panel resume review workspace (task 114):
 *   left   — workflow rail
 *   center — live resume document preview
 *   right  — AI change review panel
 * A slim top bar carries the document title and what was changed, so the surface reads as a document editor, not a dashboard.
 *
 * On a phone the panels take turns: tapping a section of the resume opens its
 * changes, and going back returns to that section.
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
  undoneCount,
  totalCount,
  needsUpdate,
  remarks,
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
  const grid = useRef<HTMLDivElement>(null);
  const shownPanel = useRef(phonePanel);

  // After the panels swap: changes start at the top, and the resume is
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
            <h1 className="review-topbar-title">Changes made to your resume</h1>
            {targetLine ? (
              <p className="review-topbar-subtitle">{targetLine}</p>
            ) : null}
            <ProvenanceStrip summary={providerSummary} />
          </div>
        </div>
        <div className="review-topbar-actions">
          <span className="review-progress" data-testid="change-count">
            {totalCount} {totalCount === 1 ? "change" : "changes"}
            {undoneCount > 0 ? ` · ${undoneCount} undone` : ""}
          </span>
          {downloadActions}
          {needsUpdate ? (
            <Button
              variant="primary"
              size="sm"
              onClick={onApply}
              disabled={isApplying}
              data-testid="apply-suggestions"
            >
              {isApplying ? "Updating…" : "Update my resume"}
            </Button>
          ) : null}
        </div>
      </header>

      <p className="muted review-note">
        All of these are already in your draft, so you can leave them as they are. Undo puts the old wording back.
      </p>
      {remarks}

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
              { key: "suggestions", label: "Changes", count: totalCount },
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
                      const count = section.suggestions.length;
                      return (
                        <option key={section.key} value={section.key}>
                          {count > 0
                            ? `${section.heading} (${count} ${count === 1 ? "change" : "changes"})`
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
