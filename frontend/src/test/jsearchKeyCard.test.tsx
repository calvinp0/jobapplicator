import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const { getMock, setMock, deleteMock } = vi.hoisted(() => ({
  getMock: vi.fn(),
  setMock: vi.fn(),
  deleteMock: vi.fn(),
}));

vi.mock("../api", () => ({
  getJSearchKey: getMock,
  setJSearchKey: setMock,
  deleteJSearchKey: deleteMock,
  ApiError: class extends Error {},
}));

import { JSearchKeyCard } from "../components/settings/JSearchKeyCard";

describe("JSearchKeyCard", () => {
  beforeEach(() => {
    getMock.mockReset();
    setMock.mockReset();
    deleteMock.mockReset();
  });

  it("says searches are skipped until a key is added", async () => {
    getMock.mockResolvedValue({ configured: false, source: "none", key_last4: null });
    render(<JSearchKeyCard />);
    expect(await screen.findByText(/No key yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove saved key" })).not.toBeInTheDocument();
  });

  it("saves a pasted key and shows only its last four characters", async () => {
    getMock.mockResolvedValue({ configured: false, source: "none", key_last4: null });
    setMock.mockResolvedValue({ configured: true, source: "settings", key_last4: "9xyz" });
    render(<JSearchKeyCard />);
    await screen.findByText(/No key yet/);

    await userEvent.type(screen.getByLabelText("API key"), "  abcdefgh9xyz ");
    await userEvent.click(screen.getByRole("button", { name: "Save key" }));

    expect(setMock).toHaveBeenCalledWith("abcdefgh9xyz");
    expect(await screen.findByText("Saved. Key ending 9xyz.")).toBeInTheDocument();
    expect(screen.getByText(/Using your saved key, ending 9xyz/)).toBeInTheDocument();
    expect(screen.queryByDisplayValue(/abcdefgh/)).not.toBeInTheDocument();
  });

  it("asks for a key instead of sending an empty one", async () => {
    getMock.mockResolvedValue({ configured: false, source: "none", key_last4: null });
    render(<JSearchKeyCard />);
    await screen.findByText(/No key yet/);
    await userEvent.click(screen.getByRole("button", { name: "Save key" }));
    expect(setMock).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Paste your JSearch API key first.");
  });

  it("removes a saved key and says the environment key still applies", async () => {
    getMock
      .mockResolvedValueOnce({ configured: true, source: "settings", key_last4: "9xyz" })
      .mockResolvedValueOnce({ configured: true, source: "environment", key_last4: "env1" });
    deleteMock.mockResolvedValue(undefined);
    render(<JSearchKeyCard />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove saved key" }));

    expect(deleteMock).toHaveBeenCalled();
    expect(await screen.findByText(/JSEARCH_API_KEY is still used/)).toBeInTheDocument();
    expect(screen.getByText(/JSEARCH_API_KEY setting, ending env1/)).toBeInTheDocument();
  });
});
