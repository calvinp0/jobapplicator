import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const api = vi.hoisted(() => ({
  getFitBatch: vi.fn(),
  listCompanies: vi.fn(),
  listCompanyRoles: vi.fn(),
  scanCompany: vi.fn(),
  scoreCompanyRoles: vi.fn(),
  setRoleIncluded: vi.fn(),
  updateRole: vi.fn(),
  listReferralPicks: vi.fn(),
  makeJobFromRole: vi.fn(),
}));
const bridge = vi.hoisted(() => ({ scanCompanyWorkday: vi.fn() }));

vi.mock("../api/companyRoles", () => api);
vi.mock("../lib/extensionBridge", () => ({
  scanCompanyWorkday: bridge.scanCompanyWorkday,
  ExtensionMissing: class ExtensionMissing extends Error {},
}));

import type { CompanyRole, FitBatchStatus } from "../api/companyRoles";
import type { FitVerdict } from "../api/types";
import { ReferralsSection } from "../components/discover/ReferralsSection";

function renderSection() {
  return render(
    <MemoryRouter initialEntries={["/discover"]}>
      <Routes>
        <Route path="/discover" element={<ReferralsSection />} />
        <Route path="/jobs/:jobId" element={<p>Job page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}
import {
  groupRoles,
  historyText,
  referralNote,
  scorableCount,
  sortPicks,
} from "../components/discover/referralModel";

const fit = (score: number, required: string[] = [], verdict: FitVerdict = "possible") => ({
  score,
  verdict,
  dealbreakers_hit: [],
  matched_requirements: [{ requirement: "Python", importance: "required" as const, skill: "python" }],
  missing_requirements: [
    ...required.map((skill) => ({ requirement: skill, importance: "required" as const, skill })),
    { requirement: "Jenkins", importance: "preferred" as const, skill: "jenkins" },
  ],
  reasons: ["Python and Linux match."],
  scored_at: "2026-12-20T10:00:00Z",
  meta: {} as never,
});

let n = 0;
function role(over: Partial<CompanyRole> = {}): CompanyRole {
  n += 1;
  return {
    id: `r${n}`,
    company: "NVIDIA",
    external_job_id: `JR${n}`,
    provider: "eightfold",
    title: `Role ${n}`,
    location: "Israel, Yokneam",
    url: `https://jobs.example.com/${n}`,
    posted_at: null,
    has_description: true,
    screen_reason: null,
    included: false,
    fit: null,
    fit_scoring: false,
    fit_scoring_error: null,
    first_seen_at: "2026-12-20T09:00:00Z",
    last_seen_at: "2026-12-20T09:00:00Z",
    gone_at: null,
    history: null,
    referral_stage: null,
    referral_stage_at: null,
    referral_note: null,
    ...over,
  };
}

const idle: FitBatchStatus = {
  running: false,
  current: null,
  queued: [],
  done: 0,
  failed: [],
  total: 0,
  started_at: null,
  finished_at: null,
  jobs: { unscored: 0, stale: 0, inputs_changed_at: "2026-12-19T00:00:00Z" },
};

describe("referral model", () => {
  it("ranks by score, then fewer required gaps, then roles you have not applied to", () => {
    const top = role({ title: "Top", fit: fit(80) });
    const gaps = role({ title: "Gaps", fit: fit(70, ["5+ years"]) });
    const clean = role({ title: "Clean", fit: fit(70) });
    const applied = role({
      title: "Applied",
      fit: fit(70),
      history: { job_id: "j", application_status: "submitted", applied_at: "2026-12-01T00:00:00Z" },
    });
    const aside = role({ title: "Chip", screen_reason: "chip design" });
    const putBack = role({ title: "Put back", screen_reason: "hardware", included: true });
    const gone = role({ title: "Gone", gone_at: "2026-12-19T00:00:00Z", fit: fit(99) });

    const groups = groupRoles([applied, gaps, top, clean, aside, putBack, gone]);
    expect(groups.ranked.map((r) => r.title)).toEqual(["Top", "Clean", "Applied", "Gaps"]);
    expect(groups.unscored.map((r) => r.title)).toEqual(["Put back"]);
    expect(groups.setAside.map((r) => r.title)).toEqual(["Chip"]);
    expect(groups.gone.map((r) => r.title)).toEqual(["Gone"]);
  });

  it("writes what a referrer needs: company, job id, title, place and link", () => {
    expect(referralNote(role({ external_job_id: "JR2027412", title: "VLSI Engineer", url: "https://x/1" }))).toBe(
      "NVIDIA · JR2027412 · VLSI Engineer · Israel, Yokneam\nhttps://x/1",
    );
  });

  it("says what you did with a role", () => {
    expect(historyText(role())).toBeNull();
    expect(
      historyText(role({ history: { job_id: "j", application_status: "rejected", applied_at: "2026-11-29T00:00:00Z" } })),
    ).toMatch(/^Applied .* · Rejected$/);
    expect(historyText(role({ history: { job_id: "j", application_status: null, applied_at: null } }))).toBe("In your jobs");
  });

  it("counts kept roles a score press would take", () => {
    const roles = [
      role(),
      role({ fit: { ...fit(50), scored_at: "2026-12-18T00:00:00Z" } }),
      role({ fit: fit(50) }),
      role({ has_description: false }),
      role({ screen_reason: "hardware" }),
      role({ gone_at: "2026-12-19T00:00:00Z" }),
    ];
    expect(scorableCount(roles, "2026-12-19T00:00:00Z")).toBe(2);
    expect(scorableCount(roles, null)).toBe(1);
  });

  it("orders your picks by stage, latest change first, not pursuing last", () => {
    const picks = [
      role({ title: "Dropped", referral_stage: "dropped", referral_stage_at: "2026-12-21T00:00:00Z" }),
      role({ title: "Asked", referral_stage: "asked", referral_stage_at: "2026-12-20T00:00:00Z" }),
      role({ title: "Picked old", referral_stage: "picked", referral_stage_at: "2026-12-18T00:00:00Z" }),
      role({ title: "Picked new", referral_stage: "picked", referral_stage_at: "2026-12-19T00:00:00Z" }),
    ];
    expect(sortPicks(picks).map((r) => r.title)).toEqual(["Picked new", "Picked old", "Asked", "Dropped"]);
  });
});

describe("ReferralsSection", () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset());
    bridge.scanCompanyWorkday.mockReset();
    api.getFitBatch.mockResolvedValue(idle);
    api.listReferralPicks.mockResolvedValue([]);
    api.listCompanies.mockResolvedValue([
      {
        key: "nvidia",
        company: "NVIDIA",
        sources: [
          { id: "s1", provider: "eightfold", board_token: "jobs.nvidia.com/nvidia.com", browser: false },
          { id: "s2", provider: "workday", board_token: "nvidia.wd5.myworkdayjobs.com/External", browser: true },
        ],
        roles: 3,
        scored: 1,
        last_seen_at: "2026-12-20T09:00:00Z",
      },
    ]);
  });

  it("lists the best roles first with their gaps, and copies a referral note", async () => {
    const best = role({ title: "Senior SRE Engineer", external_job_id: "JR100", fit: fit(82, [], "strong") });
    const rejected = role({
      title: "Software Validation Engineer",
      fit: fit(60, ["5+ years"]),
      history: { job_id: "j", application_status: "rejected", applied_at: "2026-11-29T00:00:00Z" },
    });
    const aside = role({ title: "Physical Design Engineer", screen_reason: "chip design" });
    api.listCompanyRoles.mockResolvedValue([rejected, aside, best]);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });

    renderSection();

    const items = await screen.findAllByRole("listitem");
    const ranked = items.filter((li) => li.classList.contains("referral-item"));
    expect(ranked.map((li) => within(li).getAllByRole("link")[0].textContent)).toEqual([
      "Senior SRE Engineer",
      "Software Validation Engineer",
    ]);
    expect(within(ranked[0]).getByText(/Meets every required item/)).toBeInTheDocument();
    expect(within(ranked[1]).getByText(/Missing required: 5\+ years/)).toBeInTheDocument();
    expect(within(ranked[1]).getByText(/Rejected/)).toBeInTheDocument();
    expect(screen.getByText("Set aside by title (1)")).toBeInTheDocument();
    expect(screen.getByText(/through the browser extension/)).toBeInTheDocument();

    await userEvent.click(within(ranked[0]).getByRole("button", { name: "Copy for referrer" }));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("NVIDIA · JR100 · Senior SRE Engineer"));
    expect(screen.getByRole("status")).toHaveTextContent("Copied Senior SRE Engineer");
  });

  it("scans the app's boards, then Workday through the extension", async () => {
    api.listCompanyRoles.mockResolvedValue([]);
    api.scanCompany.mockResolvedValue({
      results: [{ source_id: "s1", error: null, listed: 36, new: 36, gone: 0, set_aside: 14, described: 22 }],
      browser_source_ids: ["s2"],
    });
    bridge.scanCompanyWorkday.mockResolvedValue({ total: 1, listed: 41, created: 0, stopped: [], errors: [] });

    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Scan NVIDIA" }));

    expect(api.scanCompany).toHaveBeenCalledWith("nvidia");
    expect(bridge.scanCompanyWorkday).toHaveBeenCalledWith("nvidia");
    expect(await screen.findByText(/36 roles listed in your places\. Through your browser: 41 roles listed\./)).toBeInTheDocument();
  });

  it("queues the kept roles for scoring and shows progress", async () => {
    api.listCompanyRoles.mockResolvedValue([role({ title: "Unscored A" }), role({ title: "Unscored B" })]);
    api.scoreCompanyRoles.mockResolvedValue({
      ...idle,
      running: true,
      total: 2,
      current: { kind: "role", id: "r1", title: "Unscored A · NVIDIA" },
    });

    renderSection();
    await userEvent.click(await screen.findByRole("button", { name: "Score 2 roles" }));

    expect(api.scoreCompanyRoles).toHaveBeenCalledWith("nvidia");
    expect(await screen.findByText("Scoring 1 of 2: Unscored A · NVIDIA…")).toBeInTheDocument();
  });

  it("puts a role the title screen set aside back on the shortlist", async () => {
    const chip = role({ title: "Physical Design Engineer", screen_reason: "chip design" });
    api.listCompanyRoles.mockResolvedValue([chip]);
    api.setRoleIncluded.mockResolvedValue({ ...chip, included: true });

    renderSection();
    await userEvent.click(await screen.findByText("Set aside by title (1)"));
    await userEvent.click(screen.getByRole("button", { name: "Put back" }));

    expect(api.setRoleIncluded).toHaveBeenCalledWith(chip.id, true);
    expect(await screen.findByText("Not scored yet")).toBeInTheDocument();
  });

  it("shows what each gap is, required and preferred", async () => {
    const best = role({ title: "Senior SRE Engineer", fit: fit(70, ["5+ years"]) });
    api.listCompanyRoles.mockResolvedValue([best]);

    renderSection();
    const summary = await screen.findByText("What the 2 gaps are");
    expect(screen.getByText(/Missing preferred: jenkins/)).toBeInTheDocument();
    await userEvent.click(summary);

    const required = screen.getByRole("list", { name: "Required requirements" });
    expect(within(required).getByText("5+ years")).toBeInTheDocument();
    expect(within(required).getAllByText("Gap")).toHaveLength(1);
    expect(within(required).getByText("Python")).toBeInTheDocument();
    const preferred = screen.getByRole("list", { name: "Preferred requirements" });
    expect(within(preferred).getByText("Jenkins")).toBeInTheDocument();
    // The first reason shows in the row and again in the full list.
    expect(screen.getAllByText("Python and Linux match.")).toHaveLength(2);
  });

  it("picks a role, lists it under your picks, moves its stage and keeps a note", async () => {
    const sre = role({ title: "Senior SRE Engineer", external_job_id: "JR100", fit: fit(82, [], "strong") });
    api.listCompanyRoles.mockResolvedValue([sre]);
    const picked = { ...sre, referral_stage: "picked" as const, referral_stage_at: "2026-12-21T10:00:00Z" };
    api.updateRole.mockResolvedValueOnce(picked);

    renderSection();
    expect(screen.queryByText(/Your picks/)).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Pick" }));

    expect(api.updateRole).toHaveBeenCalledWith(sre.id, { referral_stage: "picked" });
    const picks = await screen.findByRole("region", { name: "Your picks (1)" });
    expect(within(picks).getByText(/NVIDIA · JR100 · fit 82/)).toBeInTheDocument();

    api.updateRole.mockResolvedValueOnce({ ...picked, referral_stage: "asked" });
    await userEvent.selectOptions(within(picks).getByRole("combobox"), "asked");
    expect(api.updateRole).toHaveBeenLastCalledWith(sre.id, { referral_stage: "asked" });
    expect(await screen.findByRole("status")).toHaveTextContent("Senior SRE Engineer: Asked for a referral.");

    api.updateRole.mockResolvedValueOnce({ ...picked, referral_stage: "asked", referral_note: "Asked Dana" });
    await userEvent.click(screen.getByText("What the 1 gap is"));
    await userEvent.type(screen.getByRole("textbox", { name: "Note" }), "Asked Dana");
    await userEvent.tab();
    expect(api.updateRole).toHaveBeenLastCalledWith(sre.id, { referral_note: "Asked Dana" });
    expect(await within(picks).findByText("Asked Dana")).toBeInTheDocument();
  });

  it("turns a picked role into a job and opens it to tailor for it", async () => {
    const sre = role({
      title: "Senior SRE Engineer",
      fit: fit(82, [], "strong"),
      referral_stage: "picked",
      referral_stage_at: "2026-12-21T10:00:00Z",
    });
    api.listCompanyRoles.mockResolvedValue([sre]);
    api.listReferralPicks.mockResolvedValue([sre]);
    api.makeJobFromRole.mockResolvedValue({ job_id: "j9", made: true });

    renderSection();
    const picks = await screen.findByRole("region", { name: "Your picks (1)" });
    await userEvent.click(within(picks).getByRole("button", { name: "Prepare application" }));

    expect(api.makeJobFromRole).toHaveBeenCalledWith(sre.id);
    expect(await screen.findByText("Job page")).toBeInTheDocument();
  });

  it("links a role that is already one of your jobs to that job", async () => {
    const applied = role({
      title: "System Software Engineer",
      fit: fit(70),
      history: { job_id: "j3", application_status: null, applied_at: null },
    });
    api.listCompanyRoles.mockResolvedValue([applied]);

    renderSection();
    expect(await screen.findByRole("link", { name: "Open job" })).toHaveAttribute("href", "/jobs/j3");
    expect(screen.queryByRole("button", { name: "Prepare application" })).not.toBeInTheDocument();
  });
});
