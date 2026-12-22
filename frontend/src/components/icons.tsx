import type { ReactElement, SVGProps } from "react";

/**
 * Small hand-drawn stroke icons for the sidebar rail and palette. Kept local
 * (no icon library) and drawn on a 20px grid with a 1.5 stroke so they sit
 * beside 13–14px text.
 */
export type IconName =
  | "dashboard"
  | "discover"
  | "jobs"
  | "applications"
  | "runs"
  | "inbox"
  | "prompts"
  | "settings"
  | "monitor"
  | "search"
  | "sun"
  | "moon"
  | "system"
  | "collapse"
  | "expand"
  | "more";

const PATHS: Record<IconName, ReactElement> = {
  more: <path d="M3.5 6h13M3.5 10h13M3.5 14h13" />,
  dashboard: (
    <>
      <rect x="3" y="3" width="6" height="8" rx="1" />
      <rect x="11" y="3" width="6" height="5" rx="1" />
      <rect x="3" y="13" width="6" height="4" rx="1" />
      <rect x="11" y="10" width="6" height="7" rx="1" />
    </>
  ),
  discover: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M12.8 7.2 11.2 11.2 7.2 12.8 8.8 8.8Z" />
    </>
  ),
  jobs: (
    <>
      <rect x="3" y="6" width="14" height="10" rx="1.5" />
      <path d="M7.5 6V4.5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1V6M3 10.5h14" />
    </>
  ),
  applications: (
    <>
      <path d="M5 2.5h7l3.5 3.5v11a.5.5 0 0 1-.5.5H5a.5.5 0 0 1-.5-.5v-14A.5.5 0 0 1 5 2.5Z" />
      <path d="M12 2.5V6h3.5M7.5 10h5M7.5 13h5" />
    </>
  ),
  runs: (
    <>
      <path d="M4 15.5 9 4.5l2.2 5H16" />
      <path d="M12.5 13.5h3.5M14.25 11.75v3.5" />
    </>
  ),
  inbox: (
    <>
      <path d="M3 11h4l1 2h4l1-2h4" />
      <path d="M5 4h10l2 7v5H3v-5Z" />
    </>
  ),
  prompts: (
    <>
      <path d="M3.5 4.5h13v9h-7l-3.5 3v-3H3.5Z" />
      <path d="M7 8h6M7 10.5h4" />
    </>
  ),
  settings: (
    <>
      <path d="M3 6h8M15 6h2M3 14h2M9 14h8" />
      <circle cx="13" cy="6" r="2" />
      <circle cx="7" cy="14" r="2" />
    </>
  ),
  monitor: (
    <>
      <rect x="2.5" y="3.5" width="15" height="10" rx="1.5" />
      <path d="M5.5 10.5 8 8l2 2 4-4M7 16.5h6" />
    </>
  ),
  search: (
    <>
      <circle cx="9" cy="9" r="5.5" />
      <path d="m13 13 4 4" />
    </>
  ),
  sun: (
    <>
      <circle cx="10" cy="10" r="3.5" />
      <path d="M10 2v2M10 16v2M2 10h2M16 10h2M4.3 4.3l1.4 1.4M14.3 14.3l1.4 1.4M4.3 15.7l1.4-1.4M14.3 5.7l1.4-1.4" />
    </>
  ),
  moon: <path d="M16 12.5A6.5 6.5 0 0 1 7.5 4a6.5 6.5 0 1 0 8.5 8.5Z" />,
  system: (
    <>
      <circle cx="10" cy="10" r="7" />
      <path d="M10 3v14" />
      <path d="M10 3a7 7 0 0 1 0 14Z" fill="currentColor" stroke="none" />
    </>
  ),
  collapse: (
    <>
      <rect x="2.5" y="3.5" width="15" height="13" rx="1.5" />
      <path d="M7.5 3.5v13M12.5 8 10.5 10l2 2" />
    </>
  ),
  expand: (
    <>
      <rect x="2.5" y="3.5" width="15" height="13" rx="1.5" />
      <path d="M7.5 3.5v13M10.5 8l2 2-2 2" />
    </>
  ),
};

interface IconProps extends SVGProps<SVGSVGElement> {
  name: IconName;
}

export function Icon({ name, ...rest }: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {PATHS[name]}
    </svg>
  );
}
