import { useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";

export interface TabItem<K extends string> {
  key: K;
  label: string;
  /** Shown after the label; null or undefined shows nothing. */
  count?: number | null;
}

interface TabsProps<K extends string> {
  /** Names the tab list for assistive technology. */
  label: string;
  /** Prefix for the tab and panel ids; unique on the page. */
  idPrefix: string;
  tabs: TabItem<K>[];
  active: K;
  onChange: (key: K) => void;
  children: ReactNode;
}

/**
 * A row of tabs over one panel. Only the active tab is in the tab order; the
 * arrow keys, Home and End move between tabs and select them.
 */
export function Tabs<K extends string>({
  label,
  idPrefix,
  tabs,
  active,
  onChange,
  children,
}: TabsProps<K>) {
  const refs = useRef(new Map<K, HTMLButtonElement>());
  const tabId = (key: K) => `${idPrefix}-tab-${key}`;
  const panelId = `${idPrefix}-panel`;

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const at = tabs.findIndex((tab) => tab.key === active);
    const next =
      event.key === "ArrowRight"
        ? (at + 1) % tabs.length
        : event.key === "ArrowLeft"
          ? (at - 1 + tabs.length) % tabs.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? tabs.length - 1
              : -1;
    if (next < 0) return;
    event.preventDefault();
    const key = tabs[next].key;
    onChange(key);
    refs.current.get(key)?.focus();
  }

  return (
    <div className="tabs">
      <div role="tablist" aria-label={label} className="tabs-list" onKeyDown={onKeyDown}>
        {tabs.map((tab) => {
          const selected = tab.key === active;
          return (
            <button
              key={tab.key}
              ref={(el) => {
                if (el) refs.current.set(tab.key, el);
                else refs.current.delete(tab.key);
              }}
              type="button"
              role="tab"
              id={tabId(tab.key)}
              aria-selected={selected}
              aria-controls={panelId}
              tabIndex={selected ? 0 : -1}
              className={selected ? "tabs-tab tabs-tab-active" : "tabs-tab"}
              onClick={() => onChange(tab.key)}
            >
              {tab.label}
              {tab.count != null ? <span className="tabs-count">{tab.count}</span> : null}
            </button>
          );
        })}
      </div>
      <div role="tabpanel" id={panelId} aria-labelledby={tabId(active)} className="tabs-panel">
        {children}
      </div>
    </div>
  );
}
