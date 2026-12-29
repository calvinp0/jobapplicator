import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { levelOf, workTypesOf } from "../lib/workTypes";
import { JobsPage } from "../pages/JobsPage";
import { makeJobsBackend } from "./jobFitBackend";
import { makeJob } from "./jobFitFixtures";

describe("workTypesOf", () => {
  it.each([
    ["Senior DevOps Engineer", ["DevOps & platform"]],
    ["Site Reliability Engineer", ["DevOps & platform"]],
    ["MLOps Engineer", ["DevOps & platform", "AI, ML & data science"]],
    ["AI Platform Engineer", ["DevOps & platform", "AI, ML & data science"]],
    ["Solutions Architect - DevOps", ["DevOps & platform", "Solutions & support"]],
    ["Senior Forward Deployed Engineer", ["Solutions & support"]],
    ["Backend Engineer, Data Platform", ["Data engineering & analysis", "Backend"]],
    ["Junior System QA Engineer- ETR- Israel", ["QA, test & automation", "Systems, network & IT"]],
    ["ASIC Verification Engineer", ["Chip & hardware"]],
    ["Software Engineer", ["Software (general)"]],
    ["Math teacher", ["Other work"]],
    [null, ["Other work"]],
    // Sold or managed, not built.
    ["Account Executive - Data Foundations, Public Sector", ["Sales & marketing"]],
    ["Senior AI Platform Product Manager", ["Product & project management"]],
    ["Recruiter, Sales (APJ)", ["Sales & marketing"]],
    ["Senior FP&A Analyst", ["Business & office"]],
    // Built, though it names the office or the sale.
    ["Sales Engineer", ["Solutions & support"]],
    ["2027 Applied Scientist Internship – PhD, Amazon University Talent Acquisition", ["AI, ML & data science", "Research"]],
    ["מהנדס.ת ולידציה", ["QA, test & automation"]],
  ])("files %s", (title, types) => {
    expect(workTypesOf(title).sort()).toEqual([...types].sort());
  });
});

it.each([
  ["Senior Software Engineer", "Senior"],
  ["Sr. Engineer", "Senior"],
  ["Principal Software Engineer", "Lead, staff & architect"],
  ["Senior DevOps Team Lead", "Lead, staff & architect"],
  ["Engineering Manager - AppArmor", "Manager"],
  ["VP Operations", "Manager"],
  ["Technical Account Manager", "Level not given"],
  ["Junior Product Manager", "Junior & graduate"],
  ["AI software Graduate Developer", "Junior & graduate"],
  ["Automation Engineer - Student Position", "Student"],
  ["DevOps Engineer", "Level not given"],
])("reads the level of %s", (title, level) => {
  expect(levelOf(title)).toBe(level);
});

describe("on the Jobs page", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("combines the kind of work with the level", async () => {
    const titles = ["DevOps Engineer", "Senior DevOps Engineer", "Junior SRE", "Backend Engineer"];
    vi.stubGlobal("fetch", makeJobsBackend(titles.map((title, i) => makeJob({ id: `j${i}`, title }))).fetchStub);
    render(<MemoryRouter initialEntries={["/jobs"]}><JobsPage /></MemoryRouter>);
    const table = await screen.findByRole("table");
    const shown = () => within(table).getAllByRole("link").map((a) => a.textContent);
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Work"), "devops & platform");
    expect(shown()).toEqual(titles.slice(0, 3));
    await user.selectOptions(screen.getByLabelText("Level"), "Level not given (1)");
    await user.selectOptions(screen.getByLabelText("Level"), "junior & graduate");
    expect(shown()).toEqual(["DevOps Engineer", "Junior SRE"]);
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(shown()).toHaveLength(4);
  });
});
