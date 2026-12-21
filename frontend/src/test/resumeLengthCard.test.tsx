import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const api = vi.hoisted(() => ({
  getResumeLength: vi.fn(),
  setResumeLength: vi.fn(),
}));
vi.mock("../api", () => ({ ...api, ApiError: class ApiError extends Error {} }));

import { ResumeLengthCard } from "../components/settings/ResumeLengthCard";

beforeEach(() => {
  vi.clearAllMocks();
  api.getResumeLength.mockResolvedValue({ default_pages: 1 });
  api.setResumeLength.mockImplementation(async (pages: 1 | 2) => ({ default_pages: pages }));
});

describe("ResumeLengthCard", () => {
  it("shows the saved limit and saves a new one", async () => {
    const user = userEvent.setup();
    render(<ResumeLengthCard />);
    expect(await screen.findByRole("radio", { name: "One page" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await user.click(screen.getByRole("radio", { name: "Two pages" }));
    expect(api.setResumeLength).toHaveBeenCalledWith(2);
    expect(await screen.findByText("New drafts may use two pages.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Two pages" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });
});
