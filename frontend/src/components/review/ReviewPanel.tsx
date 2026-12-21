import type { PreviewSection } from "../../lib/reviewModel";
import type { ResumeSuggestion } from "../../api/types";
import { SuggestionCard } from "../SuggestionCard";
import { Button, EmptyState } from "../ui";

/** One job or project block in the selected section, as the draft has it. */
export interface SectionEntryChoice {
  sectionId: string;
  entryId: string;
  label: string;
  removed: boolean;
}

interface ReviewPanelProps {
  section: PreviewSection | null;
  busyId: string | null;
  onAccept: (suggestion: ResumeSuggestion) => void;
  onReject: (suggestion: ResumeSuggestion) => void;
  onRevise: (suggestion: ResumeSuggestion, instruction: string) => void;
  entries?: SectionEntryChoice[];
  busyEntryId?: string | null;
  onToggleEntry?: (entry: SectionEntryChoice) => void;
}

/**
 * Right panel: the AI review / track-changes surface for the currently
 * selected section. Renders one SuggestionCard per suggestion (previous vs.
 * suggested text, reason, evidence, ATS keywords, risk, and accept / reject /
 * revise actions) or a useful empty state when the section has no suggestions.
 */
export function ReviewPanel({
  section,
  busyId,
  onAccept,
  onReject,
  onRevise,
  entries = [],
  busyEntryId = null,
  onToggleEntry,
}: ReviewPanelProps) {
  return (
    <aside className="review-panel" aria-label="AI review" data-testid="review-panel">
      <div className="review-panel-header">
        <span className="review-panel-eyebrow">AI Review</span>
        <h2 className="review-panel-title">
          {section ? section.heading : "No section selected"}
        </h2>
      </div>

      <div className="review-panel-body">
        {section && entries.length > 0 && onToggleEntry ? (
          <div className="review-entries" role="group" aria-label={`Entries in ${section.heading}`}>
            <p className="review-entries-title">Entries in this section</p>
            <ul className="review-entries-list">
              {entries.map((entry) => (
                <li key={entry.entryId} className={entry.removed ? "review-entry review-entry-removed" : "review-entry"}>
                  <span className="review-entry-label">
                    {entry.label}
                    {entry.removed ? <span className="muted"> · left out</span> : null}
                  </span>
                  <Button
                    variant={entry.removed ? "secondary" : "ghost"}
                    size="sm"
                    aria-disabled={busyEntryId === entry.entryId ? "true" : undefined}
                    aria-label={`${entry.removed ? "Put back" : "Leave out"} ${entry.label}`}
                    onClick={() => {
                      if (busyEntryId !== entry.entryId) onToggleEntry(entry);
                    }}
                  >
                    {entry.removed ? "Put back" : "Leave out"}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {!section ? (
          <EmptyState
            variant="inline"
            title="Select a section"
            description="Click a section in the document to review its AI suggestions."
          />
        ) : section.suggestions.length === 0 ? (
          <EmptyState
            variant="inline"
            title="No AI suggestions available for this section yet."
            description="Run tailoring or open an existing tailored draft."
          />
        ) : (
          <div className="review-panel-cards">
            {section.suggestions.map((suggestion) => (
              <SuggestionCard
                key={suggestion.id}
                suggestion={suggestion}
                busy={busyId === suggestion.id}
                onAccept={() => onAccept(suggestion)}
                onReject={() => onReject(suggestion)}
                onRevise={(instruction) => onRevise(suggestion, instruction)}
              />
            ))}
          </div>
        )}
      </div>
    </aside>
  );
}
