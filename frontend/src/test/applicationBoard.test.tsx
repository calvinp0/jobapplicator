import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { Application, Job } from "../api";

const api = vi.hoisted(() => ({
  listApplications: vi.fn(),
  listJobs: vi.fn(),
  getGmailStatus: vi.fn(),
  syncApplicationsGmail: vi.fn(),
  submitApplication: vi.fn(),
  markApplicationResponse: vi.fn(),
  markApplicationInterview: vi.fn(),
  markApplicationOffer: vi.fn(),
  markApplicationRejected: vi.fn(),
  markApplicationWithdrawn: vi.fn(),
  undoApplicationMove: vi.fn(),
  unmarkJobApplied: vi.fn(),
}));

vi.mock("../api", () => ({
  ...api,
  ApiError: class ApiError extends Error {},
}));

import { ApplicationsPage } from "../pages/ApplicationsPage";
import { onPhone } from "./phoneScreen";
import { BOARD_MOVES, canMove } from "../lib/boardMoves";

const DAY = 24 * 60 * 60 * 1000;
const iso = (daysAgo: number) => new Date(Date.now() - daysAgo * DAY).toISOString();

function app(over: Partial<Application>): Application {
  return {
    id: "a",
    job_id: "j",
    resume_version_id: null,
    status: "submitted",
    submitted_at: iso(2),
    created_at: iso(5),
    updated_at: iso(2),
    timeline_stage: "sent",
    last_email_link: null,
    email_link_count: 0,
    submission_status: "submitted",
    email_status: "watching",
    next_action: "Waiting for email",
    latest_run_id: null,
    latest_run_status: null,
    last_email_at: null,
    ...over,
  } as Application;
}

function job(id: string, title: string, company: string): Job {
  return { id, title, company, location: null } as Job;
}

const apps = [
  app({ id: "fresh", job_id: "j1" }),
  app({ id: "quiet", job_id: "j2", submitted_at: iso(10), updated_at: iso(10) }),
  app({
    id: "draft",
    job_id: "j3",
    status: "draft",
    submitted_at: null,
    timeline_stage: "draft",
    submission_status: "not_submitted",
  }),
];
const jobs = [
  job("j1", "ML Engineer", "Acme"),
  job("j2", "Data Scientist", "Borealis"),
  job("j3", "Platform Engineer", "Cobalt"),
  job("j4", "Researcher", "Dune"),
];

function renderBoard() {
  return render(
    <MemoryRouter initialEntries={["/applications?view=board"]}>
      <Routes>
        <Route path="/applications" element={<ApplicationsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function column(name: RegExp) {
  return screen.getByRole("region", { name });
}

beforeEach(() => {
  vi.clearAllMocks();
  api.listApplications.mockResolvedValue(apps);
  api.listJobs.mockResolvedValue(jobs);
  api.getGmailStatus.mockResolvedValue({ configured: true, connected: true });
});

describe("canMove", () => {
  const move = (id: string) => BOARD_MOVES.find((m) => m.id === id)!;

  it("lets a draft be sent or withdrawn, nothing else", () => {
    const draft = apps[2];
    expect(BOARD_MOVES.filter((m) => canMove(draft, m)).map((m) => m.id)).toEqual([
      "sent",
      "withdrawn",
    ]);
  });

  it("moves a sent application forward or closed, never back to sent", () => {
    const sent = apps[0];
    expect(canMove(sent, move("sent"))).toBe(false);
    expect(canMove(sent, move("interview"))).toBe(true);
    const interviewing = app({ status: "interview", timeline_stage: "interview" });
    expect(canMove(interviewing, move("heard"))).toBe(false);
    expect(canMove(interviewing, move("offer"))).toBe(true);
    expect(canMove(interviewing, move("rejected"))).toBe(true);
  });

  it("keeps closed applications closed", () => {
    const rejected = app({ status: "rejected", timeline_stage: "rejected" });
    expect(BOARD_MOVES.some((m) => canMove(rejected, m))).toBe(false);
  });
});

describe("Applications board", () => {
  it("places cards in their stage columns", async () => {
    renderBoard();
    await screen.findByTestId("application-board");
    const sent = column(/^sent$/i);
    expect(within(sent).getByRole("link", { name: "ML Engineer" })).toBeInTheDocument();
    expect(within(sent).getByRole("link", { name: "Data Scientist" })).toBeInTheDocument();
    expect(
      within(column(/^draft$/i)).getByRole("link", { name: "Platform Engineer" }),
    ).toBeInTheDocument();
    expect(within(column(/^offer$/i)).getByText(/nothing here/i)).toBeInTheDocument();
  });

  it("nudges a follow-up when a sent application has been quiet over a week", async () => {
    renderBoard();
    await screen.findByTestId("application-board");
    expect(screen.getByText("No news for 10 days")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Follow up" })).toHaveLength(1);
    expect(screen.getByText("Sent 2 days ago")).toBeInTheDocument();
  });

  it("moves a card from its Move to menu", async () => {
    api.markApplicationResponse.mockResolvedValue(
      app({ id: "fresh", job_id: "j1", status: "response_received", timeline_stage: "response_received" }),
    );
    renderBoard();
    await screen.findByTestId("application-board");
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: /move ml engineer to/i }),
      "heard",
    );
    expect(api.markApplicationResponse).toHaveBeenCalledWith("fresh");
    expect(
      await within(column(/^heard back$/i)).findByRole("link", { name: "ML Engineer" }),
    ).toBeInTheDocument();
  });

  it("moves a card dropped on a later stage, and ignores a drop on an earlier one", async () => {
    api.markApplicationInterview.mockResolvedValue(
      app({ id: "fresh", job_id: "j1", status: "interview", timeline_stage: "interview" }),
    );
    renderBoard();
    await screen.findByTestId("application-board");
    const card = within(column(/^sent$/i))
      .getByRole("link", { name: "ML Engineer" })
      .closest("li")!;

    fireEvent.dragStart(card, { dataTransfer: { setData() {}, effectAllowed: "" } });
    fireEvent.dragOver(column(/^draft$/i), { dataTransfer: { dropEffect: "" } });
    fireEvent.drop(column(/^draft$/i), { dataTransfer: {} });
    expect(api.submitApplication).not.toHaveBeenCalled();

    fireEvent.dragStart(card, { dataTransfer: { setData() {}, effectAllowed: "" } });
    fireEvent.dragOver(column(/^interview$/i), { dataTransfer: { dropEffect: "" } });
    fireEvent.drop(column(/^interview$/i), { dataTransfer: {} });
    expect(api.markApplicationInterview).toHaveBeenCalledWith("fresh");
  });

  it("offers an undo after a move, and puts the card back", async () => {
    renderBoard();
    await screen.findByTestId("application-board");
    api.markApplicationRejected.mockResolvedValue(
      app({ id: "fresh", job_id: "j1", status: "rejected", timeline_stage: "rejected" }),
    );
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: /move ml engineer to/i }),
      "rejected",
    );
    expect(api.markApplicationRejected).toHaveBeenCalledWith("fresh");
    // The page has other live regions (the Gmail finder's); pick the undo bar.
    const bar = await waitFor(() => {
      const found = screen
        .getAllByRole("status")
        .find((el) => el.textContent?.includes("Moved ML Engineer"));
      if (!found) throw new Error("no undo bar yet");
      return found;
    });
    expect(bar).toHaveTextContent("Moved ML Engineer to Rejected.");

    api.undoApplicationMove.mockResolvedValue(apps[0]);
    api.listApplications.mockResolvedValue(apps);
    await userEvent.click(within(bar).getByRole("button", { name: "Undo" }));
    expect(api.undoApplicationMove).toHaveBeenCalledWith("fresh");
    expect(screen.queryByText(/moved ml engineer/i)).toBeNull();
    const sent = screen.getByRole("region", { name: "Sent" });
    expect(within(sent).getByText("ML Engineer")).toBeInTheDocument();
  });

  it("undoes a Sent move through the job's un-mark", async () => {
    const move = BOARD_MOVES.find((m) => m.id === "sent")!;
    api.unmarkJobApplied.mockResolvedValue({});
    await move.undo(app({ id: "d", job_id: "j9", status: "draft" }));
    expect(api.unmarkJobApplied).toHaveBeenCalledWith("j9");
    expect(api.undoApplicationMove).not.toHaveBeenCalledWith("d");
  });

  it("switches back to the list view", async () => {
    renderBoard();
    await screen.findByTestId("application-board");
    await userEvent.click(screen.getByRole("button", { name: "List" }));
    expect(screen.queryByTestId("application-board")).toBeNull();
    expect(await screen.findByTestId("applications-table")).toBeInTheDocument();
  });
});

describe("Applications board on a phone", () => {
  let back: () => void;
  beforeEach(() => {
    back = onPhone();
  });
  afterEach(() => back());

  it("shows one stage at a time, starting with the furthest open one", async () => {
    const user = userEvent.setup();
    renderBoard();
    const board = await screen.findByTestId("application-board");
    expect(within(board).getAllByRole("region")).toHaveLength(1);
    expect(within(column(/^sent$/i)).getByText("ML Engineer")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Sent/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: /^Draft/ }));
    expect(within(column(/^draft$/i)).getByText("Platform Engineer")).toBeInTheDocument();
    expect(screen.queryByText("ML Engineer")).toBeNull();
  });
});
