import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({
  listIntroducers: vi.fn(),
  addIntroducer: vi.fn(),
  deleteIntroducer: vi.fn(),
  getJobIntroductions: vi.fn(),
  listIntroductions: vi.fn(),
  createIntroduction: vi.fn(),
  updateIntroduction: vi.fn(),
  deleteIntroduction: vi.fn(),
}));
vi.mock("../api/introductions", () => api);

import type { CompanyContact, Introduction } from "../api/introductions";
import { IntroductionsSection } from "../components/introductions/IntroductionsSection";
import { JobIntroductions } from "../components/introductions/JobIntroductions";
import {
  askMessage,
  connectors,
  needsNudge,
  peopleSearchUrl,
  searchField,
} from "../components/introductions/introductionModel";

let n = 0;
function ask(over: Partial<Introduction> = {}): Introduction {
  n += 1;
  return {
    id: `i${n}`, job_id: "j1", job_title: "ML Engineer", job_url: "https://jobs.example.com/1", company: "Acme",
    connector_name: "Sam Friend", direct: false, employee_name: "Dana Example", employee_position: "", status: "to_ask",
    status_at: "2026-12-24T08:00:00Z", note: "", ...over,
  };
}
const contact = (over: Partial<CompanyContact> = {}): CompanyContact => ({
  id: "c1", name: "Noa Sample", linkedin_url: "https://www.linkedin.com/in/noa-sample", company: "Acme",
  position: "Data Engineer", field: "technical", match: "yes", ...over,
});
const JOB = { id: "j1", title: "ML Engineer", company: "Acme" };
const show = (ui: React.ReactElement) => render(<MemoryRouter>{ui}</MemoryRouter>);

function clipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  return writeText;
}

beforeEach(() => {
  vi.resetAllMocks();
  api.listIntroducers.mockResolvedValue([]);
  api.listIntroductions.mockResolvedValue([]);
});

describe("introduction model", () => {
  it("searches second-degree connections by company and field", () => {
    const url = new URL(peopleSearchUrl("A&B Labs", "Senior MLOps Engineer"));
    expect(url.origin + url.pathname).toBe("https://www.linkedin.com/search/results/people/");
    expect(url.searchParams.get("keywords")).toBe('"A&B Labs" machine learning');
    expect(url.searchParams.get("network")).toBe('["S"]');
    expect(["DevOps Engineer", "Data Engineer", "Backend Developer"].map(searchField)).toEqual(["devops", "data", "software"]);
  });

  it("writes one message about everything there is to ask a person", () => {
    const one = askMessage([ask()]);
    expect(one).toContain("Hi Sam,");
    expect(one).toContain("connected to Dana Example at Acme.");
    expect(one).toContain("This is the role:\nML Engineer at Acme\nhttps://jobs.example.com/1");
    const companies = askMessage([
      ask({ employee_name: "", job_id: null, job_title: null, company: "Acme" }),
      ask({ employee_name: "", job_id: null, job_title: null, company: "Globex" }),
    ]);
    expect(companies).toContain("working at Acme and Globex. Do you know anyone there");
    expect(companies).not.toContain("the role");
    expect(askMessage([ask({ direct: true, employee_name: "" })])).toContain("a role at Acme, where you work");
  });

  it("groups by person, and suggests a reminder after a week", () => {
    const groups = connectors([ask({ connector_name: "Al" }), ask(), ask({ connector_name: "sam friend", company: "Globex", status: "asked" })]);
    expect(groups.map((g) => [g.name, g.companies.length, g.toAsk.length])).toEqual([["Sam Friend", 2, 1], ["Al", 1, 1]]);
    const many = connectors([ask({ employee_name: "", company: "Globex" }), ...Array.from({ length: 6 }, () => ask())])[0];
    expect([many.toAsk.length, many.waiting, many.toAsk.every((r) => r.employee_name)]).toEqual([5, 2, true]);
    const now = Date.parse("2026-12-31T09:00:00Z");
    expect(needsNudge(ask({ status: "asked" }), now)).toBe(true);
    expect(needsNudge(ask(), now)).toBe(false);
  });
});

describe("introductions on a job", () => {
  it("asks for nothing until opened, then lists who you know there", async () => {
    api.getJobIntroductions.mockResolvedValue({
      connections: 300,
      contacts: [contact(), contact({ id: "c2", name: "Tal Other", company: "Acme Robotics", match: "maybe" })],
      introductions: [],
      introducers: [],
    });
    const user = userEvent.setup();
    show(<JobIntroductions job={JOB} />);
    expect(api.getJobIntroductions).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Who can introduce me?" }));
    expect(await screen.findByRole("link", { name: "Noa Sample" })).toHaveAttribute("href", "https://www.linkedin.com/in/noa-sample");
    expect(screen.getByText("Data Engineer · Acme · your field")).toBeInTheDocument();
    expect(screen.getByText("Similar company names (1)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Search all connections for Acme machine learning" })).toHaveAttribute("target", "_blank");

    const own = new URL(screen.getByRole("link", { name: "Search your connections for Acme" }).getAttribute("href")!);
    expect([own.searchParams.get("keywords"), own.searchParams.get("network")]).toEqual(['"Acme"', '["F"]']);

    api.createIntroduction.mockResolvedValue(ask());
    await user.click(screen.getByRole("button", { name: "Plan to ask Noa Sample" }));
    expect(api.createIntroduction).toHaveBeenCalledWith({
      job_id: "j1", connector_name: "Noa Sample", direct: true, employee_position: "Data Engineer",
    });
  });

  it("saves a match found on LinkedIn, copies the message and follows the answer", async () => {
    const row = ask();
    api.getJobIntroductions
      .mockResolvedValueOnce({ connections: 0, contacts: [], introductions: [], introducers: [] })
      .mockResolvedValue({ connections: 0, contacts: [], introductions: [row], introducers: [] });
    api.createIntroduction.mockResolvedValue(row);
    api.updateIntroduction.mockResolvedValue({ ...row, status: "asked" });
    const user = userEvent.setup();
    const writeText = clipboard();
    show(<JobIntroductions job={JOB} />);
    await user.click(screen.getByRole("button", { name: "Who can introduce me?" }));
    await user.type(await screen.findByLabelText("Your connection"), "Sam Friend");
    await user.type(screen.getByLabelText("Knows (optional)"), "Dana Example");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(await screen.findByRole("button", { name: "Copy message to Sam Friend" }));
    expect(writeText.mock.calls[0][0]).toContain("Dana Example at Acme");
    await user.selectOptions(screen.getByLabelText("Status of Sam Friend, Acme"), "asked");
    expect(api.updateIntroduction).toHaveBeenCalledWith(row.id, { status: "asked" });
  });

  it("searches one person's connections, and fills in their name", async () => {
    api.getJobIntroductions.mockResolvedValue({
      connections: 0, contacts: [], introductions: [],
      introducers: [{ id: "p1", name: "Sam Friend", member_id: "ACoAAExample1" }],
    });
    const user = userEvent.setup();
    show(<JobIntroductions job={JOB} />);
    await user.click(screen.getByRole("button", { name: "Who can introduce me?" }));
    const link = await screen.findByRole("link", { name: "Who does Sam Friend know at Acme?" });
    const query = new URL(link.getAttribute("href")!).searchParams;
    expect([query.get("keywords"), query.get("network"), query.get("connectionOf")]).toEqual([
      '"Acme"', '["S"]', '["ACoAAExample1"]',
    ]);
    link.addEventListener("click", (e) => e.preventDefault());
    await user.click(link);
    expect(screen.getByLabelText("Your connection")).toHaveValue("Sam Friend");
  });

  it("saves a connection who works there", async () => {
    api.getJobIntroductions.mockResolvedValue({ connections: 0, contacts: [], introductions: [], introducers: [] });
    api.createIntroduction.mockResolvedValue(ask());
    const user = userEvent.setup();
    show(<JobIntroductions job={JOB} />);
    await user.click(screen.getByRole("button", { name: "Who can introduce me?" }));
    await user.type(await screen.findByLabelText("Your connection"), "Noa Sample");
    await user.click(screen.getByLabelText("My connection works at Acme"));
    expect(screen.queryByLabelText("Knows (optional)")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(api.createIntroduction).toHaveBeenCalledWith({
      job_id: "j1", connector_name: "Noa Sample", direct: true, employee_position: "",
    });
  });

  it("shows why the list could not be read", async () => {
    api.getJobIntroductions.mockRejectedValue(new Error("no server"));
    show(<JobIntroductions job={JOB} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Who can introduce me?" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no server");
  });
});

describe("the Introductions tab", () => {
  it("adds people by name for one connection and marks them all as asked", async () => {
    const rows = [ask(), ask({ employee_name: "Lee Else", company: "Globex" })];
    api.listIntroductions.mockResolvedValueOnce([]).mockResolvedValue(rows);
    const user = userEvent.setup();
    const writeText = clipboard();
    show(<IntroductionsSection />);
    expect(await screen.findByText("Nobody to ask yet")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Who to ask"), "Sam Friend");
    await user.type(screen.getByLabelText("Person they may know"), "Dana Example");
    await user.type(screen.getByLabelText("Company"), "Acme");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(api.createIntroduction).toHaveBeenCalledWith({
      connector_name: "Sam Friend", employee_name: "Dana Example", employee_position: "", company: "Acme",
    });
    expect(screen.getByLabelText("Who to ask")).toHaveValue("Sam Friend");
    const person = await screen.findByRole("region", { name: "Sam Friend" });
    await user.click(within(person).getByRole("button", { name: "Copy message to Sam Friend" }));
    expect(writeText.mock.calls[0][0]).toContain("Dana Example at Acme and Lee Else at Globex");
    await user.click(within(person).getByRole("button", { name: "Mark Sam Friend as asked" }));
    await waitFor(() => expect(api.updateIntroduction).toHaveBeenCalledTimes(2));
  });

  it("saves a person from a LinkedIn search, and removes them", async () => {
    const sam = { id: "p1", name: "Sam Friend", member_id: "ACoAAExample1" };
    api.listIntroducers.mockResolvedValueOnce([]).mockResolvedValue([sam]);
    const user = userEvent.setup();
    show(<IntroductionsSection />);
    await user.type(await screen.findByLabelText("Their name"), "Sam Friend");
    await user.type(screen.getByLabelText("LinkedIn search address"), "https://www.linkedin.com/x");
    await user.click(screen.getByRole("button", { name: "Save person" }));
    expect(api.addIntroducer).toHaveBeenCalledWith("Sam Friend", "https://www.linkedin.com/x");
    await user.click(await screen.findByRole("button", { name: "Remove Sam Friend" }));
    expect(api.deleteIntroducer).toHaveBeenCalledWith("p1");
  });
});
