import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const { findMock, recordMock } = vi.hoisted(() => ({
  findMock: vi.fn(),
  recordMock: vi.fn(),
}));

vi.mock("../api", () => ({
  findPastApplications: findMock,
  recordPastApplication: recordMock,
  ApiError: class extends Error {
    body: unknown;
    constructor(message: string, _status: number, body: unknown) {
      super(message);
      this.body = body;
    }
  },
}));

import {
  PastApplicationsFinder,
  proposalOutcome,
} from "../components/PastApplicationsFinder";
import type { PastApplicationProposal } from "../api";

const email = (id: string, classification: string, received_at: string, subject: string) => ({
  message_id: id,
  thread_id: `t-${id}`,
  subject,
  sender: "Example HR <example@myworkday.com>",
  snippet: "…",
  received_at,
  classification,
});

const NAMED: PastApplicationProposal = {
  company: "Example Co",
  job_id: "job-1",
  job_title: "Platform Engineer",
  candidate_jobs: [],
  applied_on: "2026-11-29T09:00:00Z",
  emails: [
    email("m1", "submission_confirmation", "2026-11-29T09:00:00Z", "Thank you for your interest"),
    email("m2", "rejection", "2026-12-07T09:00:00Z", "Thank you from Example Co"),
  ],
};

const UNNAMED: PastApplicationProposal = {
  company: "Example Co",
  job_id: null,
  job_title: null,
  candidate_jobs: [
    { id: "job-2", title: "Data Engineer" },
    { id: "job-3", title: "QA Engineer" },
  ],
  applied_on: "2026-12-05T09:00:00Z",
  emails: [email("m3", "submission_confirmation", "2026-12-05T09:00:00Z", "We got your application")],
};

function renderFinder(onRecorded = vi.fn()) {
  render(
    <MemoryRouter>
      <PastApplicationsFinder onRecorded={onRecorded} />
    </MemoryRouter>,
  );
  return onRecorded;
}

describe("PastApplicationsFinder", () => {
  beforeEach(() => {
    findMock.mockReset();
    recordMock.mockReset();
  });

  it("says where a proposal would end up: the latest reply decides", () => {
    expect(proposalOutcome(NAMED)).toBe("Rejected");
    expect(proposalOutcome(UNNAMED)).toBe("Sent");
  });

  it("lists what Gmail found and records nothing until asked", async () => {
    findMock.mockResolvedValue({ gmail_connected: true, proposals: [NAMED], messages_read: 2, message: null });
    renderFinder();

    await userEvent.click(screen.getByRole("button", { name: "Find past applications in Gmail" }));

    expect(await screen.findByText(/Found 1 past application in Gmail/)).toBeInTheDocument();
    const item = screen.getByText("Platform Engineer").closest("li")!;
    expect(within(item).getByText("Rejected")).toBeInTheDocument();
    expect(within(item).getByText("Confirmation")).toBeInTheDocument();
    expect(within(item).getByText("Rejection")).toBeInTheDocument();
    expect(recordMock).not.toHaveBeenCalled();
  });

  it("records a confirmed proposal on its date with its emails", async () => {
    findMock.mockResolvedValue({ gmail_connected: true, proposals: [NAMED], messages_read: 2, message: null });
    recordMock.mockResolvedValue({});
    const onRecorded = renderFinder();

    await userEvent.click(screen.getByRole("button", { name: "Find past applications in Gmail" }));
    await userEvent.click(await screen.findByRole("button", { name: "Record as applied" }));

    expect(recordMock).toHaveBeenCalledWith("job-1", {
      applied_at: "2026-11-29T09:00:00Z",
      emails: NAMED.emails,
    });
    expect(await screen.findByText(/Recorded Platform Engineer at Example Co/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record as applied" })).not.toBeInTheDocument();
    expect(onRecorded).toHaveBeenCalled();
  });

  it("asks which job when the mail does not name one", async () => {
    findMock.mockResolvedValue({ gmail_connected: true, proposals: [UNNAMED], messages_read: 1, message: null });
    recordMock.mockResolvedValue({});
    renderFinder();

    await userEvent.click(screen.getByRole("button", { name: "Find past applications in Gmail" }));
    const record = await screen.findByRole("button", { name: "Record as applied" });
    await userEvent.click(record);
    expect(recordMock).not.toHaveBeenCalled();

    await userEvent.selectOptions(screen.getByLabelText(/doesn't name the job/), "job-3");
    await userEvent.click(record);
    expect(recordMock).toHaveBeenCalledWith("job-3", expect.objectContaining({ applied_at: UNNAMED.applied_on }));
  });

  it("drops a proposal the user says is not theirs", async () => {
    findMock.mockResolvedValue({ gmail_connected: true, proposals: [NAMED], messages_read: 2, message: null });
    renderFinder();

    await userEvent.click(screen.getByRole("button", { name: "Find past applications in Gmail" }));
    await userEvent.click(await screen.findByRole("button", { name: "Not this" }));
    expect(screen.queryByText("Platform Engineer")).not.toBeInTheDocument();
    expect(recordMock).not.toHaveBeenCalled();
  });

  it("points to Settings when Gmail is not connected", async () => {
    findMock.mockResolvedValue({
      gmail_connected: false,
      proposals: [],
      messages_read: 0,
      message: "Your Gmail login has expired or was revoked. Reconnect Gmail in Settings.",
    });
    renderFinder();

    await userEvent.click(screen.getByRole("button", { name: "Find past applications in Gmail" }));
    expect(await screen.findByText(/login has expired/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings");
  });
});
