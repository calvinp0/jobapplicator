import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const getApplicationInsights = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({ getApplicationInsights }));

import { DashboardInsights } from "../components/dashboard/DashboardInsights";

const insights = (days: number | null, sent: number) => ({
  days,
  funnel: { sent, heard: 3, interview: 2, offer: 1, no_reply: sent - 3, rejected: 1, withdrawn: 0 },
  weeks: [
    { week_start: "2026-12-07", sent: 2, heard: 0 },
    { week_start: "2026-12-14", sent: 3, heard: 2 },
  ],
});

beforeEach(() => {
  getApplicationInsights.mockReset();
  getApplicationInsights.mockImplementation((days?: number) =>
    Promise.resolve(insights(days ?? null, days === undefined ? 9 : 5)),
  );
});

describe("DashboardInsights", () => {
  it("shows the funnel for the last 30 days by default", async () => {
    render(<DashboardInsights />);
    const funnel = await screen.findByRole("list", { name: "Funnel" });
    expect(getApplicationInsights).toHaveBeenCalledWith(30);
    const rows = within(funnel).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual([
      "Sent5",
      "Heard back3",
      "Interview2",
      "Offer1",
    ]);
    expect(rows[1]).toHaveAttribute("title", "Heard back: 3 (60% of sent)");
    expect(screen.getByText(/2 still waiting for a reply · 1 rejected/)).toBeInTheDocument();
  });

  it("refetches for a new range", async () => {
    render(<DashboardInsights />);
    await screen.findByRole("list", { name: "Funnel" });
    await userEvent.click(screen.getByRole("button", { name: "All time" }));
    expect(getApplicationInsights).toHaveBeenLastCalledWith(undefined);
    expect(await screen.findByText("9")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All time" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("describes each week for keyboard and screen-reader users", async () => {
    render(<DashboardInsights />);
    await screen.findByRole("list", { name: "Funnel" });
    const week = screen.getByLabelText(/week of (14 dec|dec 14): 3 sent, 2 first replies/i);
    expect(week).toHaveAttribute("tabindex", "0");
    fireEvent.focus(week);
    expect(within(week).getByText(/^week of/i)).toBeInTheDocument();
    fireEvent.blur(week);
    expect(within(week).queryByText(/^week of/i)).toBeNull();
  });

  it("invites a first send when nothing was sent in range", async () => {
    getApplicationInsights.mockResolvedValue({ ...insights(30, 0), funnel: { ...insights(30, 0).funnel, heard: 0, interview: 0, offer: 0, no_reply: 0 } });
    render(<DashboardInsights />);
    expect(await screen.findByText(/nothing sent in this range/i)).toBeInTheDocument();
  });
});
