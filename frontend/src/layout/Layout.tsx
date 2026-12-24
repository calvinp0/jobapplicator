import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigationType } from "react-router-dom";
import { listApplications, listCaptures } from "../api";
import { DATA_CHANGED_EVENT } from "../api/client";
import { PhoneNav, PhoneTopBar } from "./PhoneNav";
import { SignedOutNotice } from "./SignedOutNotice";
import { SidebarActivityCenter } from "../components/activity/SidebarActivityCenter";
import { Icon, type IconName } from "../components/icons";
import { JumpPalette, type JumpPage } from "../components/JumpPalette";
import {
  STAGE_BUCKETS,
  countByStageBucket,
  type StageBucketId,
} from "../lib/applicationStages";
import { usePhone } from "../lib/phone";
import { useTheme, type ThemeChoice } from "../lib/theme";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

// Track / Create / Configure follow the redesign brief; only routes that
// actually exist in App.tsx are listed (no dead links).
const TRACK_GROUP: NavGroup = {
  label: "Track",
  items: [
    { to: "/", label: "Dashboard", icon: "dashboard" },
    { to: "/discover", label: "Discover", icon: "discover" },
    { to: "/jobs", label: "Jobs", icon: "jobs" },
    { to: "/applications", label: "Applications", icon: "applications" },
  ],
};

const CREATE_GROUP: NavGroup = {
  label: "Create",
  items: [{ to: "/runs", label: "Runs", icon: "runs" }],
};

// Captures are no longer a primary workflow surface (task 117). The browser
// extension still ingests them and the route stays live, but the nav link
// only appears — under its own "Inbox" section — when there is something
// pending to review. Otherwise pending captures surface through the
// activity center.
const CAPTURES_ITEM: NavItem = {
  to: "/captures",
  label: "Capture inbox",
  icon: "inbox",
};

const CONFIGURE_GROUP: NavGroup = {
  label: "Configure",
  items: [
    { to: "/prompts", label: "Prompt harnesses", icon: "prompts" },
    { to: "/settings", label: "Settings", icon: "settings" },
    { to: "/admin/local-llm", label: "Local LLM monitor", icon: "monitor" },
  ],
};

const JUMP_PAGES: readonly JumpPage[] = [
  ...TRACK_GROUP.items,
  ...CREATE_GROUP.items,
  CAPTURES_ITEM,
  ...CONFIGURE_GROUP.items,
];

// Routes that benefit from the wider content shell (dashboards / data tables).
const WIDE_PATHS = ["/applications", "/runs", "/jobs", "/discover", "/"];

function isWidePath(pathname: string): boolean {
  if (pathname === "/") return true;
  // The resume review workspace is a full three-panel surface that needs the
  // wide shell even though its base route is not in WIDE_PATHS.
  if (pathname.endsWith("/review")) return true;
  return WIDE_PATHS.some(
    (prefix) => prefix !== "/" && pathname.startsWith(prefix),
  );
}

/**
 * The content shell class for a route. The resume review workspace needs the
 * content area to NOT establish its own scroll container: its right-hand AI
 * review panel is `position: sticky` and must pin against the window scroll.
 * An `overflow: auto/hidden/scroll` ancestor would capture the sticky context
 * and silently break pinning, so the review route opts into `overflow: visible`
 * via `.content-review`.
 */
function contentClass(pathname: string): string {
  return pathname.endsWith("/review") ? "content content-review" : "content";
}

function contentInnerClass(pathname: string): string {
  if (pathname.endsWith("/review")) {
    return "content-inner content-inner-wide content-inner-review";
  }
  return isWidePath(pathname)
    ? "content-inner content-inner-wide"
    : "content-inner";
}

const COLLAPSE_KEY = "jobapply.sidebar.collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

const THEME_LABEL: Record<ThemeChoice, string> = {
  system: "System theme",
  light: "Light theme",
  dark: "Dark theme",
};

const THEME_ICON: Record<ThemeChoice, IconName> = {
  system: "system",
  light: "sun",
  dark: "moon",
};

const IS_MAC =
  typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

export function Layout() {
  const [pendingCount, setPendingCount] = useState<number | null>(null);
  const [stageCounts, setStageCounts] = useState<Record<
    StageBucketId,
    number
  > | null>(null);
  const [collapsed, setCollapsed] = useState<boolean>(() => readCollapsed());
  const [jumpOpen, setJumpOpen] = useState(false);
  const { choice: theme, cycle: cycleTheme } = useTheme();
  const location = useLocation();
  const phone = usePhone();
  const navigation = useNavigationType();

  // On a phone the page itself scrolls, so a new page would open part-way
  // down. Going back keeps the browser's own place.
  useEffect(() => {
    if (phone && navigation !== "POP") window.scrollTo(0, 0);
  }, [phone, navigation, location.pathname]);

  // Bumped after any write through the API client, so the counts follow
  // in-page changes (mark rejected, Gmail sync) and not only navigation.
  const [dataVersion, setDataVersion] = useState(0);
  useEffect(() => {
    const onChange = () => setDataVersion((v) => v + 1);
    window.addEventListener(DATA_CHANGED_EVENT, onChange);
    return () => window.removeEventListener(DATA_CHANGED_EVENT, onChange);
  }, []);

  useEffect(() => {
    let cancelled = false;
    listCaptures()
      .then((rows) => {
        if (cancelled) return;
        setPendingCount(rows.filter((c) => !c.user_confirmed && !c.gone_at).length);
      })
      .catch(() => {
        if (!cancelled) setPendingCount(null);
      });
    listApplications()
      .then((apps) => {
        if (!cancelled) setStageCounts(countByStageBucket(apps));
      })
      .catch(() => {
        if (!cancelled) setStageCounts(null);
      });
    return () => {
      cancelled = true;
    };
  }, [location.pathname, location.search, dataVersion]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setJumpOpen((open) => !open);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const closeJump = useCallback(() => setJumpOpen(false), []);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      } catch {
        // Ignore: the rail still toggles for this session.
      }
      return next;
    });
  }

  const activeStage =
    location.pathname === "/applications"
      ? new URLSearchParams(location.search).get("stage")
      : null;

  function renderStages() {
    if (!stageCounts) return null;
    return (
      <ul className="nav-stages" aria-label="Applications by stage">
        {STAGE_BUCKETS.map((bucket) => {
          const count = stageCounts[bucket.id];
          const classes = ["nav-stage"];
          if (count === 0) classes.push("nav-stage-empty");
          if (activeStage === bucket.id) classes.push("nav-stage-active");
          return (
            <li key={bucket.id}>
              <Link
                to={`/applications?stage=${bucket.id}`}
                className={classes.join(" ")}
                aria-current={activeStage === bucket.id ? "page" : undefined}
              >
                <span
                  className={`stage-dot stage-dot-${bucket.id}`}
                  aria-hidden="true"
                />
                <span className="nav-stage-label">{bucket.label}</span>
                <span className="nav-stage-count">{count}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    );
  }

  function renderItem(item: NavItem) {
    const showBadge =
      item.to === "/captures" && pendingCount !== null && pendingCount > 0;
    return (
      <li key={item.to}>
        <NavLink
          to={item.to}
          end={item.to === "/"}
          // The label is hidden when the rail is collapsed (by choice or
          // below 900px), so the link carries its name explicitly.
          aria-label={
            showBadge ? `${item.label}, ${pendingCount} pending` : item.label
          }
          title={item.label}
          className={({ isActive }) =>
            isActive ? "nav-link nav-link-active" : "nav-link"
          }
        >
          <Icon name={item.icon} className="nav-icon" />
          <span className="nav-link-body">
            <span className="nav-link-label">{item.label}</span>
          </span>
          {showBadge ? (
            <span
              className="nav-badge"
              aria-label={`${pendingCount} pending captures`}
            >
              {pendingCount}
            </span>
          ) : null}
        </NavLink>
        {item.to === "/applications" ? renderStages() : null}
      </li>
    );
  }

  function renderGroup(group: NavGroup) {
    return (
      <div className="nav-group" key={group.label}>
        <p className="nav-group-label">{group.label}</p>
        <ul className="nav-list">{group.items.map(renderItem)}</ul>
      </div>
    );
  }

  if (phone) {
    const pending = pendingCount ?? 0;
    return (
      <div className="layout layout-phone">
        <PhoneTopBar onFind={() => setJumpOpen(true)} />
        <main className={contentClass(location.pathname)}>
          <SignedOutNotice />
          <div className={contentInnerClass(location.pathname)}>
            <Outlet />
          </div>
        </main>
        <PhoneNav
          tabs={TRACK_GROUP.items}
          more={[
            ...(pending > 0 ? [CAPTURES_ITEM] : []),
            ...CREATE_GROUP.items,
            ...CONFIGURE_GROUP.items,
          ]}
          pendingCount={pending}
          themeLabel={THEME_LABEL[theme]}
          themeIcon={THEME_ICON[theme]}
          onCycleTheme={cycleTheme}
        />
        {jumpOpen ? <JumpPalette pages={JUMP_PAGES} onClose={closeJump} /> : null}
      </div>
    );
  }

  return (
    <div className="layout">
      <aside className={collapsed ? "sidebar sidebar-collapsed" : "sidebar"}>
        <div className="sidebar-brand">
          <h1 className="sidebar-title">jobapply</h1>
          <span className="sidebar-title-mark" aria-hidden="true">
            j
          </span>
        </div>

        <button
          type="button"
          className="jump-trigger"
          onClick={() => setJumpOpen(true)}
          aria-label="Find a page, job or application"
          aria-keyshortcuts={IS_MAC ? "Meta+K" : "Control+K"}
          title="Find a page, job or application"
        >
          <Icon name="search" width={15} height={15} />
          <span className="jump-trigger-label">Find…</span>
          <span className="kbd">{IS_MAC ? "⌘K" : "Ctrl K"}</span>
        </button>

        <nav aria-label="Primary" className="sidebar-nav">
          {renderGroup(TRACK_GROUP)}
          {renderGroup(CREATE_GROUP)}
          {pendingCount !== null && pendingCount > 0
            ? renderGroup({ label: "Inbox", items: [CAPTURES_ITEM] })
            : null}
        </nav>

        <div className="sidebar-divider" role="presentation" />

        <nav aria-label="Configuration" className="sidebar-nav">
          {renderGroup(CONFIGURE_GROUP)}
        </nav>

        <div className="sidebar-footer">
          <SidebarActivityCenter />
          <div className="sidebar-controls">
            <button
              type="button"
              className="icon-button"
              onClick={cycleTheme}
              aria-label={`${THEME_LABEL[theme]}. Switch theme`}
              title={THEME_LABEL[theme]}
            >
              <Icon name={THEME_ICON[theme]} />
              <span className="theme-toggle-label">{THEME_LABEL[theme]}</span>
            </button>
            <button
              type="button"
              className="icon-button collapse-toggle"
              onClick={toggleCollapsed}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-pressed={collapsed}
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              <Icon name={collapsed ? "expand" : "collapse"} />
            </button>
          </div>
        </div>
      </aside>
      <main className={contentClass(location.pathname)}>
        <SignedOutNotice />
        <div className={contentInnerClass(location.pathname)}>
          <Outlet />
        </div>
      </main>
      {jumpOpen ? <JumpPalette pages={JUMP_PAGES} onClose={closeJump} /> : null}
    </div>
  );
}
