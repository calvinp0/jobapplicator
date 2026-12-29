import type { CSSProperties } from "react";
import type { ActivityResponse } from "../../api";
import { ActivityItem } from "./ActivityItem";

// Render order for the grouped sections. The backend tags each item with a
// ``group`` so the popover stays a dumb renderer — it never inspects run or
// capture types to decide where a row belongs.
const GROUPS: { key: string; label: string }[] = [
  { key: "running", label: "Running" },
  { key: "attention", label: "Needs attention" },
  { key: "recent", label: "Recent" },
];

interface ActivityPopoverProps {
  activity: ActivityResponse | null;
  /** Closes the popover once the user clicks an item. */
  onNavigate: () => void;
  onClear: () => void;
  clearError?: boolean;
  style?: CSSProperties;
}

export function ActivityPopover({ activity, onNavigate, onClear, clearError, style }: ActivityPopoverProps) {
  const items = activity?.items ?? [];
  // Work in progress stays until it is done.
  const clearable = items.some((item) => item.group !== "running");

  return (
    <div className="activity-popover" role="dialog" aria-label="Activity center" style={style}>
      <div className="activity-popover-header">
        <p className="activity-popover-title">Activity</p>
        {clearable ? (
          <button type="button" className="link-button" onClick={onClear}>
            Clear
          </button>
        ) : null}
      </div>
      {clearError ? (
        <p role="alert" className="error activity-popover-empty">
          Could not clear the list. Try again.
        </p>
      ) : null}
      {items.length === 0 ? (
        <p className="activity-popover-empty">
          Nothing running — you&rsquo;re all caught up.
        </p>
      ) : (
        GROUPS.map((group) => {
          const groupItems = items.filter((item) => item.group === group.key);
          if (groupItems.length === 0) return null;
          return (
            <div className="activity-group" key={group.key}>
              <p className="activity-group-label">{group.label}</p>
              <ul className="activity-list">
                {groupItems.map((item) => (
                  <ActivityItem
                    key={item.id}
                    item={item}
                    onNavigate={onNavigate}
                  />
                ))}
              </ul>
            </div>
          );
        })
      )}
    </div>
  );
}
