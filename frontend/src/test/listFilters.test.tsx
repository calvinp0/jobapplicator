import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import type { JobCapture } from "../api";
import { InboxSection } from "../components/discover";
import { countriesOf } from "../lib/countries";
import { sortByScore } from "../lib/listFilters";
import { JobsPage } from "../pages/JobsPage";
import { makeJobsBackend } from "./jobFitBackend";
import { makeJob, scoredJob } from "./jobFitFixtures";

describe("countriesOf", () => {
  it.each([
    ["Tel Aviv", ["Israel"]],
    ["Israel Rosh Ha’ayin", ["Israel"]],
    ["IL-Tel Aviv-MSO", ["Israel"]],
    ["Tel Aviv-Yafo Municipality, ISR", ["Israel"]],
    ["AU-Brisbane-MSO", ["Australia"]],
    ["Chicago, IL", ["United States"]],
    ["Melbourne, AUS; Remote - Canberra, Australia", ["Australia"]],
    ["Bangalore, India; Remote, Israel; Remote, United Kingdom", ["India", "Israel", "United Kingdom"]],
    ["Sydney, New South Wales, Australia, APAC", ["Australia"]],
    ["Remote (EMEA)", ["Anywhere in EMEA"]],
    ["Home based - Worldwide", ["Worldwide"]],
    ["Austria", ["Austria"]],
    ["Remote", ["Country not given"]],
    [null, ["Country not given"]],
  ])("reads %s", (location, countries) => {
    expect(countriesOf(location).sort()).toEqual([...countries].sort());
  });
});

it("sorts both ways with unscored rows last", () => {
  const rows = [{ s: null }, { s: 40 }, { s: 90 }, { s: 0 }];
  const order = (sort: "newest" | "fit" | "fit-asc") => sortByScore(rows, (r) => r.s, sort).map((r) => r.s);
  expect(order("fit")).toEqual([90, 40, 0, null]);
  expect(order("fit-asc")).toEqual([0, 40, 90, null]);
  expect(order("newest")).toEqual([null, 40, 90, 0]);
});

function Search() {
  return <span data-testid="search">{useLocation().search}</span>;
}

afterEach(() => vi.unstubAllGlobals());

describe("the Jobs page", () => {
  const jobs = [
    makeJob({ id: "a", title: "Unscored Role", company: "Acme", location: "Tel Aviv" }),
    scoredJob({ score: 60, verdict: "possible" }, { id: "b", title: "Sixty Role", company: "ACME", location: "Sydney, Australia" }),
    scoredJob({ score: 90, verdict: "strong" }, { id: "c", title: "Ninety Role", company: "Globex", location: "Haifa, Israel" }),
  ];
  const show = (path: string) => {
    vi.stubGlobal("fetch", makeJobsBackend(jobs).fetchStub);
    render(<MemoryRouter initialEntries={[path]}><Search /><JobsPage /></MemoryRouter>);
    return userEvent.setup();
  };
  const titles = () => within(screen.getByRole("table")).getAllByRole("link").map((a) => a.textContent);

  it("sorts by lowest fit with unscored jobs last", async () => {
    const user = show("/jobs");
    await screen.findByRole("table");
    await user.click(screen.getByRole("button", { name: "Lowest fit" }));
    await waitFor(() => expect(titles()).toEqual(["Sixty Role", "Ninety Role", "Unscored Role"]));
    expect(screen.getByRole("columnheader", { name: "Fit" })).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getByTestId("search")).toHaveTextContent("sort=fit-asc");
  });

  it("filters by several companies and a country, and clears", async () => {
    const user = show("/jobs?sort=fit");
    await screen.findByRole("table");
    await user.selectOptions(screen.getByLabelText("Company"), "ACME (2)");
    expect(titles()).toHaveLength(2);
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Company"), "Globex (1)");
    expect(titles()).toHaveLength(3);
    await user.selectOptions(screen.getByLabelText("Country"), "Israel (2)");
    expect(titles().sort()).toEqual(["Ninety Role", "Unscored Role"]);
    await user.click(screen.getByRole("button", { name: /remove filter acme/i }));
    expect(titles()).toEqual(["Ninety Role"]);
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(titles()).toHaveLength(3);
    expect(screen.getByTestId("search")).toHaveTextContent("?sort=fit");
  });

  it("opens with the filters in the address, even when nothing matches", async () => {
    show("/jobs?company=nobody");
    expect(await screen.findByText("No jobs match these filters.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove filter nobody" })).toBeInTheDocument();
  });
});

describe("the review list", () => {
  const capture = (id: string, title: string) =>
    ({
      id, title, company: "Acme", location: "Haifa", capture_method: "ats_board_poll", description_text: "x",
      user_confirmed: false, dismissed_at: null, captured_at: `2026-12-2${id}T08:00:00Z`,
    }) as unknown as JobCapture;
  const props = {
    captures: [capture("1", "One"), capture("2", "Two"), capture("3", "Three")],
    loadError: null, hasSources: true, onRetry: vi.fn(), setCaptures: vi.fn(),
  };
  const order = () => screen.getAllByRole("listitem").map((li) => within(li).getAllByText(/^(One|Two|Three)$/)[0].textContent);

  it("shows scores and follows the chosen order", () => {
    const scores = { "1": { score: 88, verdict: "strong" }, "2": { score: 30, verdict: "skip" } };
    const view = render(<MemoryRouter><InboxSection {...props} shortlist={{ scores, best: [] }} sort="fit" /></MemoryRouter>);
    expect(order()).toEqual(["One", "Two", "Three"]);
    expect(screen.getByLabelText("Fit 88 of 100")).toBeInTheDocument();
    view.rerender(<MemoryRouter><InboxSection {...props} shortlist={{ scores, best: [] }} sort="fit-asc" /></MemoryRouter>);
    expect(order()).toEqual(["Two", "One", "Three"]);
    view.rerender(<MemoryRouter><InboxSection {...props} shortlist={{ scores, best: [] }} /></MemoryRouter>);
    expect(order()).toEqual(["Three", "Two", "One"]);
  });

  it("sets aside postings their board stopped listing", () => {
    const captures = [capture("1", "One"), { ...capture("2", "Two"), gone_at: "2026-12-24T08:00:00Z" }];
    render(<MemoryRouter><InboxSection {...props} captures={captures} /></MemoryRouter>);
    expect(screen.getByText("No longer on their boards (1)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm Two/ })).toBeNull();
  });

  it("says when the filters leave nothing", () => {
    render(<MemoryRouter><InboxSection {...props} keep={() => false} /></MemoryRouter>);
    expect(screen.getByText("No postings match these filters.")).toBeInTheDocument();
  });
});
