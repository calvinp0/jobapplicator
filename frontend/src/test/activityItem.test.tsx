import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ActivityItem } from "../components/activity/ActivityItem";
import type { ActivityItem as ActivityItemModel } from "../api";

function makeItem(overrides: Partial<ActivityItemModel> = {}): ActivityItemModel {
  return {
    id: "run_1",
    type: "tailoring_run",
    status: "running",
    group: "running",
    title: "Test run",
    href: "/runs/run_1",
    started_at: null,
    ...overrides,
  };
}

// Produce a backend-style tz-less UTC string (no trailing Z) from a Date.
function tzlessUTC(date: Date): string {
  return date.toISOString().replace("Z", "");
}

const FIXED_NOW = new Date("2026-06-16T12:00:05.000Z");

describe("ActivityItem elapsedLabel — tz-less timestamp parsing", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(FIXED_NOW);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows "just now" for a tz-less started_at 5 seconds ago (UTC)', () => {
    // The backend emits timestamps without a Z suffix. Without parseTimestamp()
    // a non-UTC user's JS engine would treat this as local time and show "Nh ago".
    const startedAt = tzlessUTC(new Date("2026-06-16T12:00:00.000Z"));
    render(
      <MemoryRouter>
        <ActivityItem item={makeItem({ started_at: startedAt })} onNavigate={() => {}} />
      </MemoryRouter>,
    );
    expect(screen.getByText("just now")).toBeInTheDocument();
    // Must NOT show an hours-ago label (the old new Date() bug for non-UTC users).
    expect(screen.queryByText(/\dh ago/)).toBeNull();
  });

  it('shows "5m ago" for a tz-less started_at 5 minutes in the past', () => {
    const fiveMinutesAgo = new Date(FIXED_NOW.getTime() - 5 * 60_000);
    render(
      <MemoryRouter>
        <ActivityItem
          item={makeItem({ started_at: tzlessUTC(fiveMinutesAgo) })}
          onNavigate={() => {}}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("5m ago")).toBeInTheDocument();
  });

  it('shows "2h ago" for a tz-less started_at 2 hours in the past', () => {
    const twoHoursAgo = new Date(FIXED_NOW.getTime() - 2 * 60 * 60_000);
    render(
      <MemoryRouter>
        <ActivityItem
          item={makeItem({ started_at: tzlessUTC(twoHoursAgo) })}
          onNavigate={() => {}}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("2h ago")).toBeInTheDocument();
  });

  it("omits the meta line when started_at is null", () => {
    render(
      <MemoryRouter>
        <ActivityItem item={makeItem({ started_at: null })} onNavigate={() => {}} />
      </MemoryRouter>,
    );
    expect(screen.queryByText("just now")).toBeNull();
    expect(screen.queryByText(/ago/)).toBeNull();
  });

  it("omits the meta line when started_at is an invalid string", () => {
    render(
      <MemoryRouter>
        <ActivityItem item={makeItem({ started_at: "not-a-date" })} onNavigate={() => {}} />
      </MemoryRouter>,
    );
    expect(screen.queryByText("just now")).toBeNull();
    expect(screen.queryByText(/ago/)).toBeNull();
  });
});
