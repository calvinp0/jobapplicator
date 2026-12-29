import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";

import { chatSummary, jobsInMessage, linkKind, readChat, sendChatJobs, workdayApi } from "../src/chat_jobs.js";

const KLA = "https://kla.wd1.myworkdayjobs.com/Search/job/Yavne-Israel/Algorithm-Engineer_2643245";
const GONG = "https://job-boards.greenhouse.io/gongio/jobs/4699279006";
const POST = `משרות פתוחות ב-Gong, KLA ו-Nebius:

🔹 Senior Data Scientist - AI Research & Reliability ${GONG}
🔹 Algorithm Engineer ${KLA}
🔹 Senior Business Analyst https://kla.wd1.myworkd…`;

const message = (html) => `<div class="copyable-text" data-pre-plain-text="[11:49, 22/12/2026] +972 50-000-0000: "><span>${html}</span></div>`;
const linked = (text) => text.replace(/https:\/\/[^\s…]+/g, (url) => `<a href="${url}">${url}</a>`);
const page = (...messages) =>
  new JSDOM(`<div id="side">${message("Side job https://jobs.example.com/job/1")}</div><div id="main">${messages.map(message).join("")}</div>`).window.document;

describe("reading a message", () => {
  it("takes the title, link and company of each job, and not the link cut short", () => {
    expect(jobsInMessage(POST)).toEqual({
      jobs: [
        { title: "Senior Data Scientist - AI Research & Reliability", url: GONG, company: "Gong" },
        { title: "Algorithm Engineer", url: KLA, company: "KLA" },
      ],
      open: [],
      cut: true,
    });
  });

  it("takes the title from the line above a link on its own", () => {
    const url = "https://govextra.gov.il/national-digital-agency/jobs/home/general-jobs/85-2026/";
    expect(jobsInMessage(`מנהל/ת מרכז המצוינות (COE)\n${url}`).jobs).toEqual([{ title: "מנהל/ת מרכז המצוינות (COE)", url, company: "" }]);
  });

  it("takes the title a link's preview shows, not the time or the site", () => {
    const url = "https://www.comeet.com/jobs/cyera/17.008/senior-ai-researcher/2B.D67";
    expect(jobsInMessage(`Senior AI Researcher\nJoin a growing team\nwww.comeet.com\n22:07\n${url}`).jobs).toEqual([{ title: "Senior AI Researcher", url, company: "" }]);
    expect(jobsInMessage("15:08\nhttps://jobs.example.com/job/1").jobs[0].title).toBe("");
    expect(jobsInMessage("Data Engineer 09:28\nhttps://jobs.example.com/job/1").jobs[0].title).toBe("Data Engineer");
  });

  it("never passes on a phone number as a title", () => {
    expect(jobsInMessage("Call Dana +972 50-000-0000\nhttps://jobs.example.com/job/1").jobs[0].title).toBe("");
  });

  it("knows a job from a post, a careers page and other links", () => {
    expect(["https://lnkd.in/p/abc", "https://www.linkedin.com/posts/x", "https://www.linkedin.com/jobs/view/12"].map(linkKind)).toEqual(["open", "open", "job"]);
    expect(["https://example.com/careers", "https://youtube.com/watch?v=1", "https://jobs.intuit.com/job/petah-tikva/x/1/2", "nonsense"].map(linkKind)).toEqual(["", "", "job", ""]);
  });
});

describe("reading the page", () => {
  it("reads only the open chat, once per link", () => {
    const chat = readChat(page(linked(POST), linked(POST), "Good morning", linked("https://lnkd.in/p/abc")));
    expect(chat.messages).toBe(4);
    expect(chat.jobs.map((j) => j.url)).toEqual([GONG, KLA]);
    expect(chat.open).toEqual(["https://lnkd.in/p/abc"]);
    expect(chat.cut).toBe(2);
    expect(JSON.stringify(chat)).not.toContain("972");
  });

  it("finds nothing when no chat is open", () => {
    expect(readChat(new JSDOM("<div id='side'></div>").window.document).messages).toBe(0);
  });
});

describe("handing the jobs over", () => {
  const jobs = [{ title: "Algorithm Engineer", url: KLA, company: "KLA" }, { title: "Data Scientist", url: GONG, company: "Gong" }];
  const filed = { status: "completed", created: 2 };
  const answer = (status, body) => ({ status, ok: status < 400, json: async () => body });
  const sleep = async () => {};

  it("reads the Workday address the site's own page asks", () => {
    expect(workdayApi(KLA)).toBe("https://kla.wd1.myworkdayjobs.com/wday/cxs/kla/Search/job/Yavne-Israel/Algorithm-Engineer_2643245");
    expect(workdayApi(KLA.replace("/Search", "/en-US/Search"))).toBe(workdayApi(KLA));
    expect(workdayApi(GONG)).toBe("");
  });

  it("adds the Workday description, and sends each job once", async () => {
    const info = { title: "Algorithm Engineer", jobReqId: "2643245", location: "Yavne", country: { descriptor: "Israel" }, jobDescription: "<p>Python</p>" };
    const fetchImpl = vi.fn(async () => answer(200, { jobPostingInfo: info }));
    const report = vi.fn(async () => filed);
    const first = await sendChatJobs(jobs, { report, fetchImpl, sleep });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(report.mock.calls[0][0][0]).toEqual({ ...jobs[0], external_job_id: "2643245", location: "Yavne, Israel", description: "<p>Python</p>" });
    expect(report.mock.calls[0][0][1]).toEqual(jobs[1]);
    const again = await sendChatJobs(jobs, { seen: first.seen, report, fetchImpl, sleep });
    expect(again).toMatchObject({ created: 0, already: 2 });
    expect(report).toHaveBeenCalledTimes(1);
  });

  it("leaves a site that refuses, and drops a posting that is gone", async () => {
    const two = [jobs[0], { ...jobs[0], url: `${KLA}-1` }];
    const refused = vi.fn(async () => answer(429, {}));
    const report = vi.fn(async () => filed);
    const result = await sendChatJobs(two, { report, fetchImpl: refused, sleep });
    expect(refused).toHaveBeenCalledTimes(1);
    expect(result.turnedAway).toEqual(["kla.wd1.myworkdayjobs.com"]);
    expect(report.mock.calls[0][0]).toEqual(two);
    const gone = await sendChatJobs([jobs[0]], { report, fetchImpl: async () => answer(404, {}), sleep });
    expect(gone).toMatchObject({ closed: 1, created: 0 });
  });

  it("offers the jobs again when the app could not save them or its limit left some out", async () => {
    await expect(sendChatJobs([jobs[1]], { report: async () => ({ status: "failed" }), sleep })).rejects.toThrow("could not save");
    const full = await sendChatJobs([jobs[1]], { report: async () => ({ status: "completed", over_limit: 1 }), sleep });
    expect(full.seen).toEqual([]);
  });

  it("takes the newest first when there are very many", async () => {
    const many = Array.from({ length: 130 }, (_, i) => ({ title: "Engineer", url: `https://jobs.example.com/job/${i}`, company: "" }));
    const report = vi.fn(async () => filed);
    const result = await sendChatJobs(many, { report, sleep });
    expect(report.mock.calls[0][0]).toEqual(many.slice(30));
    expect(result.left).toBe(30);
  });

  it("says what happened and what to do about messages cut short", () => {
    const text = chatSummary({ created: 1, duplicate: 1, already: 2, filtered_out: 3, closed: 0, over_limit: 0, unreadable: 0, turnedAway: [] }, 1);
    expect(text).toBe('1 new job is in the app\'s Discover page. 3 you already had. 3 do not match your filters. WhatsApp cut 1 long message short: click "Read more" on it, then press the button again.');
  });
});
