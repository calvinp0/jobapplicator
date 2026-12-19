// @vitest-environment jsdom
import { readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { beforeEach, describe, expect, it } from "vitest";

import {
  applyAnswers,
  boardName,
  fillKnown,
  formPlatform,
  internationalPhone,
  leverPostingUrl,
  listFields,
  openQuestions,
  valueOf,
} from "../src/simple_form.js";

const here = dirname(fileURLToPath(import.meta.url));
const fixture = (name) => readFile(resolve(here, "../fixtures", name), "utf8");
const LEVER = "6ed76ce8-4156-4b60-b120-403538bd66cd";

const DATA = {
  personal: {
    first_name: "Sam",
    last_name: "Example",
    email: "sam@example.com",
    city: "Haifa",
    country: "Israel",
    phone_country_code: "Israel (+972)",
    phone: "050-000-0000",
  },
  links: { linkedin: "https://www.linkedin.com/in/example", github: "https://github.com/example", websites: ["https://example.com/"] },
  work_experience: [{ company: "Example Institute" }],
};
const RESUME = { name: "Sam_Example__Acme__acme_1.pdf", type: "application/pdf", base64: "JVBERg==" };

// jsdom has no DataTransfer and will not take a made-up FileList.
function allowFiles() {
  window.DataTransfer = class {
    constructor() {
      const files = [];
      this.files = files;
      this.items = { add: (file) => files.push(file) };
    }
  };
  for (const input of document.querySelectorAll('input[type="file"]')) {
    let held = [];
    Object.defineProperty(input, "files", { get: () => held, set: (value) => (held = value), configurable: true });
  }
}

// Stands in for Greenhouse's type-to-search lists: pressing the control opens
// a menu of the choices that contain what was typed; pressing one selects it.
function searchLists(choices) {
  for (const input of document.querySelectorAll('input[role="combobox"]')) {
    const control = input.closest(".select__control");
    const shell = input.closest(".select-shell");
    const draw = () => {
      shell.querySelector(".select__menu")?.remove();
      const all = choices[input.id] || [];
      const shown = all.length > 5 && !input.value ? [] : all.filter((c) => c.toLowerCase().includes(input.value.toLowerCase()));
      const menu = document.createElement("div");
      menu.className = "select__menu";
      for (const choice of shown) {
        const option = document.createElement("div");
        option.className = "select__option";
        option.setAttribute("role", "option");
        option.textContent = choice;
        option.addEventListener("click", () => {
          control.querySelector(".select__single-value")?.remove();
          const value = document.createElement("div");
          value.className = "select__single-value";
          value.textContent = choice;
          control.querySelector(".select__value-container").prepend(value);
          menu.remove();
        });
        menu.append(option);
      }
      shell.append(menu);
    };
    control.addEventListener("mousedown", draw);
    input.addEventListener("input", draw);
    input.addEventListener("keydown", (e) => e.key === "Escape" && shell.querySelector(".select__menu")?.remove());
  }
}

const byLabel = (label) => listFields(document).find((f) => f.label === label);
const statuses = (report) => Object.fromEntries(report.map((r) => [r.field, r.status]));

describe("addresses", () => {
  it("knows an application form from a posting or a board", () => {
    expect(formPlatform("https://job-boards.greenhouse.io/acme/jobs/8945798002")).toBe("greenhouse");
    expect(formPlatform("https://boards.greenhouse.io/embed/job_app?for=acme&token=1")).toBe("greenhouse");
    expect(formPlatform("https://job-boards.greenhouse.io/acme")).toBeNull();
    expect(formPlatform(`https://jobs.lever.co/acme/${LEVER}/apply`)).toBe("lever");
    expect(formPlatform(`https://jobs.lever.co/acme/${LEVER}`)).toBeNull();
    expect(formPlatform("https://example.com/acme/jobs/1")).toBeNull();
    expect(leverPostingUrl(`https://jobs.lever.co/acme/${LEVER}`)).toBe(`https://jobs.lever.co/acme/${LEVER}`);
    expect(leverPostingUrl(`https://jobs.lever.co/acme/${LEVER}/apply`)).toBe(`https://jobs.lever.co/acme/${LEVER}`);
    expect(leverPostingUrl("https://jobs.lever.co/acme")).toBeNull();
    expect(boardName("https://jobs.lever.co/example-labs/x")).toBe("Example Labs");
  });

  it("joins the phone's country code and number", () => {
    expect(internationalPhone(DATA.personal)).toBe("+972500000000");
    expect(internationalPhone({ phone: "+61 400 000 000" })).toBe("+61 400 000 000");
    expect(internationalPhone({})).toBe("");
  });
});

describe("a Lever form", () => {
  beforeEach(async () => {
    document.documentElement.innerHTML = await fixture("lever_form.html");
    allowFiles();
  });

  it("lists its fields with their kinds", () => {
    const kinds = Object.fromEntries(listFields(document).map((f) => [f.label, f.type]));
    expect(kinds).toMatchObject({
      "Resume/CV": "file",
      "Full name": "text",
      Email: "text",
      "Are you legally authorized to work in the country for which you are applying?": "radio",
      "Language Skill(s) (Check all that apply)": "multiselect",
      "Which university did you last attend?": "dropdown",
      "Why do you want to work here?": "textarea",
      Gender: "dropdown",
    });
    expect(Object.keys(kinds)).not.toContain("");
    expect(byLabel("Full name").required).toBe(true);
    expect(byLabel("Phone").required).toBe(false);
    expect(byLabel("Gender").step).toBe("Voluntary Self Identification");
  });

  it("fills what the profile knows and attaches the resume", async () => {
    const { report, handled } = await fillKnown(document, DATA, RESUME);
    expect(document.querySelector('[name="name"]').value).toBe("Sam Example");
    expect(document.querySelector('[name="email"]').value).toBe("sam@example.com");
    expect(document.querySelector('[name="phone"]').value).toBe("+972500000000");
    expect(document.querySelector('[name="location"]').value).toBe("Haifa, Israel");
    expect(document.querySelector('[name="org"]').value).toBe("Example Institute");
    expect(document.querySelector('[name="urls[LinkedIn]"]').value).toBe(DATA.links.linkedin);
    expect(document.querySelector('[name="urls[GitHub]"]').value).toBe(DATA.links.github);
    expect(document.querySelector('[name="urls[Portfolio]"]').value).toBe("https://example.com/");
    expect(document.querySelector('[name="resume"]').files[0].name).toBe(RESUME.name);
    expect(handled.has("resume-upload-input")).toBe(true);
    expect(new Set(Object.values(statuses(report)))).toEqual(new Set(["filled"]));
    // A second run changes nothing.
    const again = await fillKnown(document, DATA, RESUME);
    expect(new Set(Object.values(statuses(again.report)))).toEqual(new Set(["unchanged"]));
  });

  it("says so when there is no resume to attach", async () => {
    const { report } = await fillKnown(document, DATA, null);
    expect(statuses(report)["Resume/CV"]).toBe("needs_you");
  });

  it("asks only the required empty fields, disclosures apart, and reports hidden text", async () => {
    const { handled } = await fillKnown(document, DATA, RESUME);
    const lots = await openQuestions(document, handled);
    const main = lots.find((l) => l.step === "").questions;
    expect(main.map((q) => q.label)).toEqual([
      "Are you legally authorized to work in the country for which you are applying?",
      "Language Skill(s) (Check all that apply)",
      "Which university did you last attend?",
      "Describe a project you are proud of.",
    ]);
    expect(main[0]).toMatchObject({ type: "radio", options: ["Yes", "No"] });
    expect(main[2].options).toEqual(["Aalto University", "Other (School Not Listed)"]);
    expect(main[3].hidden_text).toContain("best");
    const disclosures = lots.find((l) => l.step === "Voluntary Self Identification").questions;
    expect(disclosures).toHaveLength(1);
    expect(disclosures[0].options).toEqual(["Male", "Female", "Decline to self-identify"]);
  });

  it("applies answers and leaves the unanswered for the applicant", async () => {
    const lots = await openQuestions(document, new Set(["name", "email", "location"]));
    const questions = lots.flatMap((l) => l.questions);
    const id = (label) => questions.find((q) => q.label.startsWith(label)).id;
    const report = await applyAnswers(document, questions, [
      { id: id("Are you legally"), value: "No", source: "profile" },
      { id: id("Language"), value: "English (ENG)", source: "model", reason: "The resume is in English." },
      { id: id("Which university"), value: "Other (School Not Listed)", source: "model" },
      { id: id("Describe"), value: null, reason: "The question hides text." },
      { id: id("Gender"), value: "Male", source: "profile" },
    ]);
    expect(valueOf(byLabel("Are you legally authorized to work in the country for which you are applying?"))).toBe("No");
    expect(valueOf(byLabel("Language Skill(s) (Check all that apply)"))).toBe("English (ENG)");
    expect(valueOf(byLabel("Which university did you last attend?"))).toBe("Other (School Not Listed)");
    expect(valueOf(byLabel("Gender"))).toBe("Male");
    const got = statuses(report);
    expect(got["Describe a project you are proud of."]).toBe("needs_you");
    expect(report.find((r) => r.field.startsWith("Language")).source).toBe("model");
    // Nothing presses the submit buttons.
    expect(document.querySelector("#btn-submit").textContent).toBe("Submit application");
  });
});

describe("a Greenhouse form", () => {
  beforeEach(async () => {
    document.documentElement.innerHTML = await fixture("greenhouse_form.html");
    allowFiles();
    searchLists({
      country: ["Australia +61", "Israel +972"],
      "candidate-location": ["Haifa, Haifa District, Israel", "Hamburg, Germany", "Hanoi, Vietnam", "Harare", "Havana", "Hague"],
      question_4: ["Yes", "No"],
      gender: ["Male", "Female", "Decline To Self Identify"],
    });
  });

  it("lists its fields, skipping the helper inputs", () => {
    const fields = listFields(document);
    expect(fields.map((f) => `${f.label}:${f.type}`)).toEqual([
      "First Name:text",
      "Last Name:text",
      "Email:text",
      "Country:search",
      "Phone:text",
      "Location (City):search",
      "Resume/CV:file",
      "Cover Letter:file",
      "Why do you want to work here?:textarea",
      "LinkedIn Profile:text",
      "Website:text",
      "Are you legally authorized to work in the United States?:search",
      "Gender:search",
      "By checking this box, I consent to Example Co processing my responses to the demographic data surveys above.:checkbox",
    ]);
    expect(byLabel("Gender").step).toBe("Voluntary Self Identification");
    expect(byLabel("Cover Letter").required).toBe(false);
  });

  it("fills what the profile knows, searching the long lists", async () => {
    const { report } = await fillKnown(document, DATA, RESUME);
    expect(document.querySelector("#first_name").value).toBe("Sam");
    expect(document.querySelector("#last_name").value).toBe("Example");
    expect(document.querySelector("#email").value).toBe("sam@example.com");
    expect(document.querySelector("#phone").value).toBe("+972500000000");
    expect(valueOf(byLabel("Country"))).toBe("Israel +972");
    expect(valueOf(byLabel("Location (City)"))).toBe("Haifa, Haifa District, Israel");
    expect(document.querySelector("#question_2").value).toBe(DATA.links.linkedin);
    expect(document.querySelector("#question_3").value).toBe("https://example.com/");
    expect(document.querySelector("#resume").files[0].name).toBe(RESUME.name);
    expect(document.querySelector("#cover_letter").files).toHaveLength(0);
    expect(Object.values(statuses(report)).every((s) => s === "filled")).toBe(true);
  }, 20000);

  it("asks the rest, reading a list's choices, and applies the answers", async () => {
    const { handled } = await fillKnown(document, DATA, RESUME);
    const lots = await openQuestions(document, handled);
    const main = lots.find((l) => l.step === "").questions;
    expect(main.map((q) => q.label)).toEqual([
      "Why do you want to work here?",
      "Are you legally authorized to work in the United States?",
      "By checking this box, I consent to Example Co processing my responses to the demographic data surveys above.",
    ]);
    expect(main[1]).toMatchObject({ type: "dropdown", options: ["Yes", "No"] });
    const disclosures = lots.find((l) => l.step).questions;
    expect(disclosures[0]).toMatchObject({ label: "Gender", options: ["Male", "Female", "Decline To Self Identify"] });
    const report = await applyAnswers(document, [...main, ...disclosures], [
      { id: "question_1", value: "Because of the work.", source: "model", reason: "From the resume." },
      { id: "question_4", value: "No", source: "profile" },
      { id: "gender", value: "Male", source: "profile" },
    ]);
    expect(document.querySelector("#question_1").value).toBe("Because of the work.");
    expect(valueOf(byLabel("Are you legally authorized to work in the United States?"))).toBe("No");
    expect(valueOf(byLabel("Gender"))).toBe("Male");
    expect(report.find((r) => r.field.startsWith("By checking")).status).toBe("needs_you"); // no answer
    expect(document.querySelector("#gdpr_demographic_data_consent_given_1").checked).toBe(false);
  }, 30000);
});
