import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const { listCaptures } = vi.hoisted(() => ({ listCaptures: vi.fn() }));

vi.mock("../api", () => ({
  listCaptures,
  listApplications: vi.fn().mockResolvedValue([]),
  listJobs: vi.fn().mockResolvedValue([]),
  getActivity: vi.fn().mockResolvedValue({
    summary: { running_count: 0, attention_count: 0, pending_capture_count: 0 },
    items: [],
  }),
}));

import { Layout } from "../layout/Layout";
import { onPhone } from "./phoneScreen";

function renderShell(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<div>home</div>} />
          <Route path="/jobs" element={<div>jobs page</div>} />
          <Route path="/settings" element={<div>settings page</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("Phone shell", () => {
  let back: () => void;
  beforeEach(() => {
    listCaptures.mockResolvedValue([]);
    back = onPhone();
  });
  afterEach(() => back());

  it("has the four main pages and More in the bottom bar, and no rail", () => {
    const { container } = renderShell("/jobs");
    const bar = screen.getByRole("navigation", { name: "Primary" });
    expect(within(bar).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "Dashboard",
      "Discover",
      "Jobs",
      "Applications",
    ]);
    expect(within(bar).getByRole("link", { name: "Jobs" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(container.querySelector(".sidebar")).toBeNull();
  });

  it("opens the other pages from More, and closes after going to one", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.click(screen.getByRole("button", { name: "More" }));
    const sheet = screen.getByRole("dialog", { name: "More pages" });
    expect(within(sheet).getByRole("link", { name: "Runs" })).toHaveFocus();
    expect(within(sheet).queryByRole("link", { name: /capture/i })).toBeNull();
    await user.click(within(sheet).getByRole("link", { name: "Settings" }));
    expect(screen.getByText("settings page")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "More pages" })).toBeNull();
  });

  it("closes More with Escape and puts focus back on it", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "More pages" })).toBeNull();
    expect(screen.getByRole("button", { name: "More" })).toHaveFocus();
  });

  it("says on More how many captures wait", async () => {
    listCaptures.mockResolvedValue([
      { id: "c1", user_confirmed: false },
      { id: "c2", user_confirmed: true },
    ]);
    renderShell();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "More, 1 pending" })).toBeInTheDocument(),
    );
  });
});
