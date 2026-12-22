import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { SidebarActivityCenter } from "../components/activity/SidebarActivityCenter";
import { Icon, type IconName } from "../components/icons";

export interface PhoneNavItem {
  to: string;
  label: string;
  icon: IconName;
}

/** The strip above a page on a phone: find, and what is running. */
export function PhoneTopBar({ onFind }: { onFind: () => void }) {
  return (
    <header className="phone-top">
      <h1 className="phone-brand">
        <Link to="/">jobapply</Link>
      </h1>
      <button
        type="button"
        className="icon-button phone-find"
        aria-label="Find a page, job or application"
        onClick={onFind}
      >
        <Icon name="search" />
      </button>
      <SidebarActivityCenter />
    </header>
  );
}

interface PhoneNavProps {
  /** The pages with a tab of their own. */
  tabs: readonly PhoneNavItem[];
  /** The pages behind More. */
  more: readonly PhoneNavItem[];
  pendingCount: number;
  themeLabel: string;
  themeIcon: IconName;
  onCycleTheme: () => void;
}

/** The bar at the bottom of a phone screen, with a sheet for the other pages. */
export function PhoneNav({
  tabs,
  more,
  pendingCount,
  themeLabel,
  themeIcon,
  onCycleTheme,
}: PhoneNavProps) {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const moreButton = useRef<HTMLButtonElement>(null);
  const sheet = useRef<HTMLDivElement>(null);

  useEffect(() => setOpen(false), [location.pathname, location.search]);

  useEffect(() => {
    if (!open) return;
    sheet.current?.querySelector<HTMLElement>("a, button")?.focus();
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      moreButton.current?.focus();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const inMore = more.some((item) => location.pathname.startsWith(item.to));

  return (
    <>
      {open ? (
        <div className="phone-sheet-overlay" onClick={() => setOpen(false)}>
          <div
            ref={sheet}
            id="phone-more"
            className="phone-sheet"
            role="dialog"
            aria-label="More pages"
            onClick={(event) => event.stopPropagation()}
          >
            <ul className="phone-sheet-list">
              {more.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    className={({ isActive }) =>
                      isActive
                        ? "phone-sheet-item phone-sheet-item-active"
                        : "phone-sheet-item"
                    }
                    onClick={() => setOpen(false)}
                  >
                    <Icon name={item.icon} />
                    <span>{item.label}</span>
                    {item.to === "/captures" && pendingCount > 0 ? (
                      <span className="nav-badge">{pendingCount}</span>
                    ) : null}
                  </NavLink>
                </li>
              ))}
              <li>
                <button
                  type="button"
                  className="phone-sheet-item"
                  aria-label={`${themeLabel}. Switch theme`}
                  onClick={onCycleTheme}
                >
                  <Icon name={themeIcon} />
                  <span>{themeLabel}</span>
                </button>
              </li>
            </ul>
          </div>
        </div>
      ) : null}
      <nav className="phone-nav" aria-label="Primary">
        {tabs.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              isActive ? "phone-tab phone-tab-active" : "phone-tab"
            }
          >
            <span className="phone-tab-icon">
              <Icon name={item.icon} />
            </span>
            {item.label}
          </NavLink>
        ))}
        <button
          ref={moreButton}
          type="button"
          className={open || inMore ? "phone-tab phone-tab-active" : "phone-tab"}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={open ? "phone-more" : undefined}
          aria-label={pendingCount > 0 ? `More, ${pendingCount} pending` : "More"}
          onClick={() => setOpen((now) => !now)}
        >
          <span className="phone-tab-icon">
            <Icon name="more" />
            {pendingCount > 0 ? <span className="phone-tab-dot" /> : null}
          </span>
          More
        </button>
      </nav>
    </>
  );
}
