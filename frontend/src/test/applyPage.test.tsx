import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { DashboardFinishOnPc } from "../components/dashboard";
import { ApplyPage } from "../pages/ApplyPage";
import type { ApplyKit } from "../api/applyKit";
import type { Job } from "../api";

const job = {
  id: "j1",
  title: "Engineer",
  company: "Acme",
  location: "Haifa",
  external_url: "https://boards.greenhouse.io/acme/jobs/1",
  applied_at: null,
  finish_on_pc_at: null,
  posting_state: null,
} as unknown as Job;

let kit: ApplyKit;
let calls: Array<{ method: string; path: string; body: unknown }>;
const writeText = vi.fn(async () => {});

const answer = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status });

beforeEach(() => {
  calls = [];
  writeText.mockClear();
  vi.stubGlobal("navigator", { ...window.navigator, clipboard: { writeText } });
  kit = {
    job,
    platform: "greenhouse",
    resume_files: [
      { key: "pdf", name: "Sam_Example_Resume.pdf", label: "Draft v2, approved" },
      { key: "docx", name: "Sam_Example_Resume.docx", label: "Draft v2, approved" },
    ],
    attachments: ["Transcript.pdf"],
    edited_name: null,
    sent: null,
    personal: { first_name: "Sam", last_name: "Example", phone: "0501234567", phone_country_code: "+972", source: ["x"] },
    links: { github: "https://github.com/example" },
    work_experience: [
      {
        job_title: "Consultant",
        company: "Harbour",
        location: "",
        current: false,
        from_year: 2017,
        from_month: 2,
        to_year: 2020,
        to_month: null,
        description: "- Did things",
      },
    ],
    education: [],
    languages: [],
    skills: [],
    questions: [],
    warnings: ["A month is missing."],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const path = String(url).replace(/^http:\/\/[^/]+/, "");
      const method = init.method ?? "GET";
      const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
      calls.push({ method, path, body });
      if (path.endsWith("/apply-kit")) return answer(kit);
      if (path.endsWith("/mark-applied")) {
        kit = {
          ...kit,
          job: { ...job, applied_at: "2026-12-22T10:00:00Z" },
          sent: { name: "Sam_Example_Resume.pdf", source: "Draft v2, approved", size: 1, created_at: "2026-12-22T10:00:00Z" },
        };
        return answer(kit.job);
      }
      if (path.endsWith("/questions")) {
        return answer({ id: "q1", question: body.question, answer: "Because.", status: "answered", reason: "" }, 201);
      }
      if (path.endsWith("/questions/q1")) {
        return answer({ id: "q1", question: "Why us?", answer: body.answer, status: "edited", reason: "" });
      }
      if (path.endsWith("/edited-resume")) return answer(null, 204);
      return answer({});
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

async function open() {
  render(
    <MemoryRouter initialEntries={["/jobs/j1/apply"]}>
      <Routes>
        <Route path="/jobs/:jobId/apply" element={<ApplyPage />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { name: "Engineer" });
}

const wrote = (method: string, end: string) => calls.find((c) => c.method === method && c.path.endsWith(end));

it("offers the files as links and copies a detail on a tap", async () => {
  await open();
  expect(screen.getByRole("link", { name: "Save PDF" }).getAttribute("href")).toMatch(/\/jobs\/j1\/apply-kit\/files\/pdf$/);
  expect(screen.getByRole("link", { name: "Save Transcript.pdf" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Copy Phone with country code" }));
  await screen.findByText("Copied");
  expect(writeText).toHaveBeenCalledWith("+972 501234567");
  expect(screen.queryByRole("button", { name: "Copy Source" })).toBeNull();
  expect(screen.getByText("02/2017 to 2020")).toBeTruthy();
  expect(screen.getByText("A month is missing.")).toBeTruthy();
});

it("records the picked file when marking the job as applied", async () => {
  await open();
  fireEvent.click(screen.getByRole("radio", { name: "Word: Draft v2, approved" }));
  fireEvent.click(screen.getByRole("button", { name: "I submitted it: mark as applied" }));
  await screen.findByRole("heading", { name: "What you sent" });
  expect(wrote("POST", "/mark-applied")?.body).toEqual({ sent_file: "docx" });
  expect(screen.getByRole("link", { name: "Sam_Example_Resume.pdf" })).toBeTruthy();
});

it("records no file when the sent one is not here", async () => {
  await open();
  fireEvent.click(screen.getByRole("radio", { name: "None of these, or not sure" }));
  fireEvent.click(screen.getByRole("button", { name: "I submitted it: mark as applied" }));
  await waitFor(() => expect(wrote("POST", "/mark-applied")?.body).toEqual({ sent_file: null }));
});

it("drafts an answer and saves an edit to it", async () => {
  await open();
  fireEvent.change(screen.getByLabelText("Question from the form"), { target: { value: "Why us?" } });
  fireEvent.click(screen.getByRole("button", { name: "Draft an answer" }));
  const box = await screen.findByLabelText("Why us?");
  expect((box as HTMLTextAreaElement).value).toBe("Because.");
  fireEvent.change(box, { target: { value: "Mine." } });
  fireEvent.blur(box);
  await waitFor(() => expect(wrote("PUT", "/questions/q1")?.body).toEqual({ answer: "Mine." }));
});

it("uploads an edited copy", async () => {
  await open();
  const file = new File(["%PDF-"], "mine.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Edited resume file"), { target: { files: [file] } });
  await waitFor(() => expect(wrote("POST", "/edited-resume")?.body).toBeInstanceOf(FormData));
});

it("lists what waits for the PC, and not what is done", () => {
  const at = "2026-12-22T10:00:00Z";
  render(
    <MemoryRouter>
      <DashboardFinishOnPc
        jobs={[
          { ...job, finish_on_pc_at: at },
          { ...job, id: "j2", title: "Done", finish_on_pc_at: at, applied_at: at },
        ]}
      />
    </MemoryRouter>,
  );
  expect(screen.getByRole("link", { name: "Engineer, Acme" }).getAttribute("href")).toBe("/jobs/j1/apply");
  expect(screen.queryByText(/Done/)).toBeNull();
});
