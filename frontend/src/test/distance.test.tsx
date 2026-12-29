import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { distanceNote, kmBetween, setHomeTown, townNamed } from "../lib/distance";
import { JobsPage } from "../pages/JobsPage";
import { makeJobsBackend } from "./jobFitBackend";
import { makeJob } from "./jobFitFixtures";

describe("kmBetween", () => {
  it.each([
    ["Haifa, Haifa, ISR (Israel)", 0],
    ["Haifa HEALTHCARE HA IL 2", 0],
    ["חיפה, Israel", 0],
    ["Israel, Yokneam", 19],
    ["Yoqneam Illit, North, Israel", 19],
    ["IL-Tel Aviv-MSO", 82],
    ["Tel Aviv-Yafo, Tel Aviv District, Israel", 82],
    ["תל אביב - יפו, Israel", 82],
    ["Tel Aviv District, Israel (Hybrid)", 82],
  ])("measures %s from Haifa", (location, km) => {
    expect(kmBetween("Haifa", location)).toBe(km);
  });

  it("reads the town, not the district or city added to it", () => {
    expect(kmBetween("Herzliya", "Herzliya, Tel Aviv District, Israel")).toBe(0);
    expect(kmBetween("Caesarea", "Caesarea, Haifa, Israel")).toBe(0);
    expect(kmBetween("Petah Tikva", "Petach - Tikva, Israel")).toBe(0);
    expect(kmBetween("Rosh HaAyin", "Israel Rosh Ha’ayin")).toBe(0);
  });

  it("takes the nearest of several", () => {
    expect(kmBetween("Netanya", "Tel Aviv/ Netanya, Israel")).toBe(0);
    expect(kmBetween("Raanana", "Israel, Yokneam; Israel, Raanana")).toBe(0);
    expect(kmBetween("Haifa", "2 Locations (Israel, Tel Aviv, Israel, Haifa)")).toBe(0);
  });

  it.each(["Israel", "Haifa District, Israel", "Home based - EMEA", "Sydney, Australia", "Lodz, Poland", "", null])(
    "does not know %s",
    (location) => {
      expect(kmBetween("Haifa", location)).toBeNull();
      expect(distanceNote("Haifa", location)).toBe("");
    },
  );

  it("knows a town however it is typed", () => {
    expect(["haifa", " חיפה ", "Ra'anana", "Atlantis", ""].map(townNamed)).toEqual(["Haifa", "Haifa", "Raanana", null, null]);
  });
});

function Search() {
  return <span data-testid="search">{useLocation().search}</span>;
}

describe("on the Jobs page", () => {
  beforeEach(() => {
    localStorage.clear();
    const jobs = [
      makeJob({ id: "a", title: "Far Role", company: "Acme", location: "Tel Aviv" }),
      makeJob({ id: "b", title: "Somewhere Role", company: "Acme", location: "Israel" }),
      makeJob({ id: "c", title: "Near Role", company: "Globex", location: "Israel, Yokneam" }),
    ];
    vi.stubGlobal("fetch", makeJobsBackend(jobs).fetchStub);
  });
  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });
  const show = async (path = "/jobs") => {
    render(<MemoryRouter initialEntries={[path]}><Search /><JobsPage /></MemoryRouter>);
    await screen.findByRole("table");
    return userEvent.setup();
  };
  const titles = () => within(screen.getByRole("table")).getAllByRole("link").map((a) => a.textContent);

  it("gives distances, an order and a limit once the town is typed", async () => {
    const user = await show();
    expect(screen.queryByRole("button", { name: "Nearest" })).toBeNull();
    expect(screen.queryByLabelText("Distance")).toBeNull();
    await user.type(screen.getByLabelText("My town"), "חיפה{Enter}");
    expect(screen.getByLabelText("My town")).toHaveValue("Haifa");
    expect(screen.getByText("Tel Aviv · 82 km away")).toBeInTheDocument();
    expect(screen.getByText("Israel")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Nearest" }));
    await waitFor(() => expect(titles()).toEqual(["Near Role", "Far Role", "Somewhere Role"]));
    await user.selectOptions(screen.getByLabelText("Distance"), "Within 25 km");
    expect(titles()).toEqual(["Near Role"]);
    expect(screen.getByTestId("search")).toHaveTextContent("sort=near&km=25");
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(titles()).toHaveLength(3);
  });

  it("says when it does not know the town, and keeps the last one", async () => {
    setHomeTown("Haifa");
    const user = await show();
    const box = screen.getByLabelText("My town");
    await user.clear(box);
    await user.type(box, "Atlantis{Enter}");
    expect(screen.getByText(/Town not in the list/)).toBeInTheDocument();
    expect(screen.getByText("Tel Aviv · 82 km away")).toBeInTheDocument();
    await user.clear(box);
    await user.tab();
    expect(screen.queryByText(/km away/)).toBeNull();
  });

  it("ignores a distance in the address when no town is known", async () => {
    await show("/jobs?sort=near&km=10");
    expect(titles()).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Newest" })).toHaveAttribute("aria-pressed", "true");
  });
});
