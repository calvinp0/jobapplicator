import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => {
  class ApiError extends Error {
    status: number;
    body: unknown;
    constructor(message: string, status: number, body: unknown) {
      super(message);
      this.status = status;
      this.body = body;
    }
  }
  return {
    ApiError,
    listInterviews: vi.fn(),
    addInterview: vi.fn(),
    updateInterview: vi.fn(),
    deleteInterview: vi.fn(),
    getOffer: vi.fn(),
    saveOffer: vi.fn(),
    deleteOffer: vi.fn(),
    getCoverLetter: vi.fn(),
    writeCoverLetter: vi.fn(),
    saveCoverLetter: vi.fn(),
    downloadCoverLetter: vi.fn(),
    listUpcoming: vi.fn(),
  };
});
vi.mock("../api", () => api);

import { InterviewsPanel } from "../components/applications/InterviewsPanel";
import { OfferPanel } from "../components/applications/OfferPanel";
import { CoverLetterPanel } from "../components/applications/CoverLetterPanel";
import { DashboardComingUp } from "../components/dashboard/DashboardComingUp";
import { fromLocalInputValue, toLocalInputValue } from "../lib/localTime";

const notFound = () => new api.ApiError("not found", 404, { detail: "not found" });

const letter = (over: Record<string, unknown> = {}) => ({
  id: "cl-1",
  application_id: "app-1",
  resume_version_id: "v1",
  letter_markdown: "Dear hiring team,\n\nI build ML platforms.",
  email_subject: "ML Engineer application",
  email_body: "Hello, my resume and cover letter are attached.",
  model: "claude",
  dry_run: false,
  generated_at: "2026-12-19T10:00:00Z",
  edited_at: null,
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
});
afterEach(() => {
  vi.unstubAllEnvs();
});

describe("local time at the input boundary", () => {
  it("stores a typed Jerusalem time as UTC and shows it back unchanged", () => {
    vi.stubEnv("TZ", "Asia/Jerusalem");
    // Winter: UTC+2.
    expect(fromLocalInputValue("2030-01-15T10:00")).toBe("2030-01-15T08:00:00.000Z");
    // Summer: UTC+3.
    expect(fromLocalInputValue("2030-07-15T10:00")).toBe("2030-07-15T07:00:00.000Z");
    expect(toLocalInputValue("2030-07-15T07:00:00Z")).toBe("2030-07-15T10:00");
    expect(fromLocalInputValue("")).toBeNull();
  });
});

describe("InterviewsPanel", () => {
  it("adds a round with its time in UTC and asks the page to re-read the status", async () => {
    vi.stubEnv("TZ", "Asia/Jerusalem");
    api.listInterviews.mockResolvedValueOnce([]).mockResolvedValue([
      {
        id: "i1",
        application_id: "app-1",
        title: "Recruiter screen",
        kind: "phone",
        scheduled_at: "2030-01-15T08:00:00Z",
        with_whom: null,
        notes: null,
        state: "scheduled",
        created_at: "2026-12-19T10:00:00Z",
      },
    ]);
    api.addInterview.mockResolvedValue({});
    const onStatus = vi.fn();
    const user = userEvent.setup();
    render(<InterviewsPanel applicationId="app-1" onStatusMaybeChanged={onStatus} />);

    expect(await screen.findByText(/No rounds yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add a round" }));
    await user.type(screen.getByLabelText("Round"), "Recruiter screen");
    await user.selectOptions(screen.getByLabelText("Type"), "phone");
    await user.type(screen.getByLabelText("When (your time)"), "2030-01-15T10:00");
    await user.click(screen.getByRole("button", { name: "Save round" }));

    await waitFor(() => expect(onStatus).toHaveBeenCalled());
    expect(api.addInterview).toHaveBeenCalledWith("app-1", {
      title: "Recruiter screen",
      kind: "phone",
      scheduled_at: "2030-01-15T08:00:00.000Z",
      with_whom: null,
      notes: null,
    });
    expect(await screen.findByText("Recruiter screen")).toBeInTheDocument();
  });

  it("marks a round done", async () => {
    const round = {
      id: "i1",
      application_id: "app-1",
      title: "Technical",
      kind: "video",
      scheduled_at: null,
      with_whom: "Noa",
      notes: null,
      state: "scheduled",
      created_at: "2026-12-19T10:00:00Z",
    };
    api.listInterviews.mockResolvedValueOnce([round]).mockResolvedValue([{ ...round, state: "done" }]);
    api.updateInterview.mockResolvedValue({});
    const user = userEvent.setup();
    render(<InterviewsPanel applicationId="app-1" onStatusMaybeChanged={vi.fn()} />);

    expect(await screen.findByText("With Noa")).toBeInTheDocument();
    expect(screen.getByText("No date yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark done" }));
    expect(api.updateInterview).toHaveBeenCalledWith("app-1", "i1", { state: "done" });
    expect(await screen.findByText(/· Done/)).toBeInTheDocument();
  });
});

describe("OfferPanel", () => {
  it("records an offer and asks the page to re-read the status", async () => {
    api.getOffer.mockRejectedValue(notFound());
    api.saveOffer.mockImplementation(async (_id: string, input: Record<string, unknown>) => ({
      id: "o1",
      application_id: "app-1",
      created_at: "",
      updated_at: "",
      ...input,
    }));
    const onStatus = vi.fn();
    const user = userEvent.setup();
    render(<OfferPanel applicationId="app-1" onStatusMaybeChanged={onStatus} />);

    await user.click(await screen.findByRole("button", { name: "Record an offer" }));
    await user.type(screen.getByLabelText("Pay"), "32k a month");
    await user.click(screen.getByRole("radio", { name: "Accepted" }));
    await user.click(screen.getByRole("button", { name: "Save offer" }));

    expect(api.saveOffer).toHaveBeenCalledWith("app-1", {
      salary: "32k a month",
      equity: null,
      start_date: null,
      respond_by: null,
      notes: null,
      decision: "accepted",
    });
    expect(onStatus).toHaveBeenCalled();
    expect(await screen.findByText("32k a month")).toBeInTheDocument();
    expect(screen.getByText("Accepted")).toBeInTheDocument();
  });
});

describe("CoverLetterPanel", () => {
  it("downloads the letter as PDF or Word, saving changes first", async () => {
    api.getCoverLetter.mockResolvedValue(letter());
    api.saveCoverLetter.mockImplementation(async (_id: string, fields: object) =>
      letter({ ...fields, edited_at: "2026-12-23T11:00:00Z" }),
    );
    api.downloadCoverLetter.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);

    await user.click(await screen.findByRole("button", { name: "Download Word" }));
    expect(api.saveCoverLetter).not.toHaveBeenCalled();
    expect(api.downloadCoverLetter).toHaveBeenCalledWith("app-1", "docx");

    await user.type(screen.getByLabelText("Letter"), " More.");
    await user.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(api.saveCoverLetter).toHaveBeenCalledOnce();
    expect(api.downloadCoverLetter).toHaveBeenLastCalledWith("app-1", "pdf");

    api.saveCoverLetter.mockRejectedValue(new Error("offline"));
    await user.type(screen.getByLabelText("Letter"), " Again.");
    await user.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(api.downloadCoverLetter).toHaveBeenCalledTimes(2);
  });

  it("can't write without a resume draft and says why", async () => {
    api.getCoverLetter.mockRejectedValue(notFound());
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion={false} />);
    expect(
      await screen.findByRole("button", { name: "Write a cover letter and email" }),
    ).toBeDisabled();
    expect(screen.getByText(/Pick a resume draft/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing here is sent/)).toBeInTheDocument();
  });

  it("writes the letter, then saves an edit", async () => {
    api.getCoverLetter.mockRejectedValue(notFound());
    api.writeCoverLetter.mockResolvedValue(letter());
    api.saveCoverLetter.mockImplementation(async (_id: string, fields: object) =>
      letter({ ...fields, edited_at: "2026-12-19T11:00:00Z" }),
    );
    const user = userEvent.setup();
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);

    await user.click(await screen.findByRole("button", { name: "Write a cover letter and email" }));
    expect(api.writeCoverLetter).toHaveBeenCalledWith("app-1", false);
    const subject = await screen.findByLabelText("Email subject");
    expect(subject).toHaveValue("ML Engineer application");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();

    await user.clear(subject);
    await user.type(subject, "Application: ML Engineer");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(api.saveCoverLetter).toHaveBeenCalledWith("app-1", {
      letter_markdown: "Dear hiring team,\n\nI build ML platforms.",
      email_subject: "Application: ML Engineer",
      email_body: "Hello, my resume and cover letter are attached.",
    });
    expect(await screen.findByText(/^Edited /)).toBeInTheDocument();
  });

  it("asks before a rewrite replaces the user's edits", async () => {
    api.getCoverLetter.mockResolvedValue(letter({ edited_at: "2026-12-19T11:00:00Z" }));
    api.writeCoverLetter.mockResolvedValue(letter({ email_subject: "Fresh subject" }));
    const user = userEvent.setup();
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);

    await user.click(await screen.findByRole("button", { name: "Write again" }));
    expect(api.writeCoverLetter).not.toHaveBeenCalled();
    const confirm = screen.getByRole("alert");
    expect(confirm).toHaveTextContent("replaces your changes");
    await user.click(within(confirm).getByRole("button", { name: "Replace my changes" }));
    expect(api.writeCoverLetter).toHaveBeenCalledWith("app-1", true);
    expect(await screen.findByDisplayValue("Fresh subject")).toBeInTheDocument();
  });

  it("opens the email in the user's mail app, with unsaved edits", async () => {
    api.getCoverLetter.mockResolvedValue(letter());
    const user = userEvent.setup();
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);

    const subject = await screen.findByLabelText("Email subject");
    await user.clear(subject);
    await user.type(subject, "Edited subject");
    const link = screen.getByRole("link", { name: "Open in email" });
    const href = link.getAttribute("href") ?? "";
    expect(href.startsWith("mailto:?")).toBe(true);
    expect(new URL(href).searchParams.get("subject")).toBe("Edited subject");
    expect(api.saveCoverLetter).not.toHaveBeenCalled();
    expect(screen.queryByText(/some mail apps may open it cut short/)).not.toBeInTheDocument();
  });

  it("warns when the email is too long for some mail apps", async () => {
    api.getCoverLetter.mockResolvedValue(letter({ email_body: "word ".repeat(600) }));
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);
    expect(await screen.findByText(/some mail apps may open it cut short/)).toBeInTheDocument();
  });

  it("copies a part to the clipboard", async () => {
    api.getCoverLetter.mockResolvedValue(letter());
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    render(<CoverLetterPanel applicationId="app-1" hasResumeVersion />);

    await screen.findByLabelText("Email subject");
    const [, subjectCopy] = screen.getAllByRole("button", { name: "Copy" });
    await user.click(subjectCopy);
    expect(writeText).toHaveBeenCalledWith("ML Engineer application");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });
});

const localDay = (offset: number) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

describe("DashboardComingUp", () => {
  it("counts an offer deadline in calendar days, east of UTC too", async () => {
    vi.stubEnv("TZ", "Asia/Jerusalem");
    const today = localDay(0);
    // The server sends 23:59 UTC on the deadline, already tomorrow in Jerusalem.
    api.listUpcoming.mockResolvedValue([
      {
        kind: "offer_deadline",
        application_id: "app-2",
        job_title: "Data Scientist",
        company: null,
        when: `${today}T23:59:00Z`,
        day: today,
        title: "Reply to the offer",
      },
    ]);
    render(
      <MemoryRouter>
        <DashboardComingUp />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Reply today")).toBeInTheDocument();
  });

  it("lists what's ahead, soonest first, linking to each application", async () => {
    const inTwoDays = new Date(Date.now() + 2 * 86_400_000);
    inTwoDays.setHours(12, 0, 0, 0);
    api.listUpcoming.mockResolvedValue([
      {
        kind: "offer_deadline",
        application_id: "app-2",
        job_title: "Data Scientist",
        company: "Globex",
        when: new Date(Date.now() - 86_400_000).toISOString(),
        day: localDay(-1),
        title: "Reply to the offer",
      },
      {
        kind: "interview",
        application_id: "app-1",
        job_title: "ML Engineer",
        company: "Acme",
        when: inTwoDays.toISOString(),
        title: "Final round",
      },
    ]);
    render(
      <MemoryRouter>
        <DashboardComingUp />
      </MemoryRouter>,
    );
    const items = await screen.findAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Reply was due");
    expect(items[1]).toHaveTextContent("In 2 days");
    expect(within(items[1]).getByRole("link", { name: "Final round" })).toHaveAttribute(
      "href",
      "/applications/app-1",
    );
    expect(api.listUpcoming).toHaveBeenCalledWith(14);
  });

  it("shows nothing when nothing is coming up", async () => {
    api.listUpcoming.mockResolvedValue([]);
    const { container } = render(
      <MemoryRouter>
        <DashboardComingUp />
      </MemoryRouter>,
    );
    await waitFor(() => expect(api.listUpcoming).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
