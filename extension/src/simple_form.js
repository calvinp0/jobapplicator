// Single-page application forms: Greenhouse and Lever.
//
// Both put the whole application on one page of ordinary form controls, so
// one reader serves both: it lists the page's fields, fills the ones the
// profile knows (name, email, phone, links, the resume file), and hands the
// rest to the backend as questions. It never presses Submit.
//
// A field is ``{id, type, label, hiddenText, required, step, container,
// controls}``. Types: text, textarea, dropdown (a <select>), search (a
// type-to-search list), radio, checkbox (one box), multiselect (several
// boxes), file.

import {
  STATUS,
  clean,
  mark,
  press,
  same,
  setNativeValue,
  sleep,
  splitText,
  toFile,
  waitFor,
} from "./workday_form.js";

const LEVER_HOSTS = new Set(["jobs.lever.co", "jobs.eu.lever.co"]);
const GREENHOUSE_HOSTS = new Set(["boards.greenhouse.io", "job-boards.greenhouse.io"]);
const LEVER_ID = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}";

function parsed(url) {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

/** "greenhouse" or "lever" when the address is one of their application forms. */
export function formPlatform(url) {
  const u = parsed(url);
  if (!u || u.protocol !== "https:") return null;
  if (GREENHOUSE_HOSTS.has(u.hostname)) {
    return /^\/[^/]+\/jobs\/\d+/.test(u.pathname) || u.pathname === "/embed/job_app" ? "greenhouse" : null;
  }
  if (LEVER_HOSTS.has(u.hostname)) {
    return new RegExp(`^/[^/]+/${LEVER_ID}/apply/?$`, "i").test(u.pathname) ? "lever" : null;
  }
  return null;
}

/** A Lever posting, which has its form on a second page at ``/apply``. */
export function leverPostingUrl(url) {
  const u = parsed(url);
  if (!u || !LEVER_HOSTS.has(u.hostname)) return null;
  const match = u.pathname.match(new RegExp(`^(/[^/]+/${LEVER_ID})(?:/apply)?/?$`, "i"));
  return match ? `${u.origin}${match[1]}` : null;
}

/** The employer as the address names it: the board's name, capitalised. */
export function boardName(url) {
  const u = parsed(url);
  const board = u ? decodeURIComponent(u.pathname.split("/").filter(Boolean)[0] || "") : "";
  return board.replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// ---------------------------------------------------------------------------
// Listing the fields

const CONTAINERS =
  ".application-question, .field-wrapper, .file-upload, .checkbox, .select, .text-input-wrapper, fieldset";
const SKIPPED_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "search", "password"]);
const DISCLOSURE = "Voluntary Self Identification";

export function formOf(doc) {
  return doc.querySelector("#application-form, #application_form") || doc.querySelector("form");
}

function skipped(control) {
  if (control.disabled || SKIPPED_TYPES.has(control.type)) return true;
  if (control.getAttribute("aria-hidden") === "true") return true;
  if (control.closest(".iti__dropdown-content, .h-captcha, .g-recaptcha, [class*=turnstile]")) return true;
  return /captcha/i.test(control.name || "");
}

function kindOf(control, group) {
  if (control.tagName === "TEXTAREA") return "textarea";
  if (control.tagName === "SELECT") return "dropdown";
  if (control.type === "file") return "file";
  if (control.type === "radio") return "radio";
  if (control.type === "checkbox") return group.length > 1 ? "multiselect" : "checkbox";
  if (control.getAttribute("role") === "combobox") return "search";
  return "text";
}

function labelElement(doc, control, container, grouped) {
  const own = control.id ? doc.querySelector(`label[for="${control.id.replace(/["\\]/g, "\\$&")}"]`) : null;
  const shared = container.querySelector(".application-label .text, .application-label, legend, .upload-label");
  const labelledBy = (control.getAttribute("aria-labelledby") || "").split(/\s+/)[0];
  const named = labelledBy ? doc.getElementById(labelledBy) : null;
  const order = grouped ? [shared, named, own] : [own, shared, named, control.closest("label")];
  return order.find(Boolean) || null;
}

const stripMark = (text) => clean(text).replace(/\s*[*✱]\s*$/, "").trim();

/** Every field of the application form, in page order. */
export function listFields(doc) {
  const form = formOf(doc);
  if (!form) return [];
  const groups = new Map();
  for (const control of form.querySelectorAll("input, textarea, select")) {
    if (skipped(control)) continue;
    const choice = control.type === "radio" || control.type === "checkbox";
    const key = choice && control.name ? `name:${control.name}` : control.id || control.name;
    if (!key) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(control);
  }
  const fields = [];
  for (const [key, controls] of groups) {
    const first = controls[0];
    const type = kindOf(first, controls);
    const grouped = type === "radio" || type === "multiselect";
    const container = first.closest(CONTAINERS) || first.parentElement;
    const wide = grouped ? first.closest(".application-question, fieldset") || container : container;
    // A file input's own label is its button ("Attach"); the group names it.
    const labelEl = labelElement(doc, first, wide, grouped || type === "file");
    const text = labelEl ? splitText(labelEl) : { shown: first.getAttribute("aria-label") || "", hidden: "" };
    const label = stripMark(text.shown);
    if (!label) continue;
    const required =
      controls.some((c) => c.required || c.getAttribute("aria-required") === "true") ||
      /[*✱]\s*$/.test(clean(labelEl?.textContent)) ||
      Boolean(wide.querySelector(".required")) ||
      wide.getAttribute("aria-required") === "true";
    const disclosure =
      first.closest(".demographic--container, #demographic-section, .eeo-section, #eeo-section") ||
      /^eeo\[/i.test(first.name || "");
    fields.push({
      id: key.replace(/^name:/, ""),
      type,
      label,
      hiddenText: text.hidden,
      required,
      step: disclosure ? DISCLOSURE : "",
      container: wide,
      controls,
    });
  }
  return fields;
}

// ---------------------------------------------------------------------------
// Reading and writing one field

function choiceLabel(control) {
  const doc = control.ownerDocument;
  const label =
    control.closest("label") ||
    (control.id ? doc.querySelector(`label[for="${control.id.replace(/["\\]/g, "\\$&")}"]`) : null);
  return clean(label?.textContent || control.value);
}

const PLACEHOLDER = /^(select|choose|please select|click here)\b|^-+$/i;

export function valueOf(field) {
  const [first] = field.controls;
  switch (field.type) {
    case "text":
    case "textarea":
      return first.value.trim();
    case "dropdown": {
      const option = first.selectedOptions[0];
      return option && option.value !== "" ? clean(option.textContent) : "";
    }
    case "search": {
      const shell = first.closest(".select, .select-shell") || field.container;
      return [...shell.querySelectorAll(".select__single-value, .select__multi-value__label")]
        .map((el) => clean(el.textContent))
        .join(", ");
    }
    case "radio":
    case "multiselect":
      return field.controls.filter((c) => c.checked).map(choiceLabel).join(", ");
    case "checkbox":
      return first.checked ? "true" : "";
    case "file": {
      const named = field.container.querySelector(".filename, .file-upload__filename, .chosen-file");
      return first.files?.[0]?.name || clean(named?.textContent);
    }
    default:
      return "";
  }
}

const menuOptions = (doc) => [
  ...doc.querySelectorAll('.select__menu [role="option"], .select__menu .select__option'),
];

async function openSearch(field, query) {
  const [input] = field.controls;
  const doc = input.ownerDocument;
  const control = input.closest(".select__control") || input;
  input.focus();
  press(control);
  if (query !== undefined) setNativeValue(input, query, { leave: false });
  await waitFor(() => menuOptions(doc).length, { timeout: 2500 });
  return menuOptions(doc);
}

function closeSearch(field) {
  const [input] = field.controls;
  const view = input.ownerDocument.defaultView;
  input.dispatchEvent(new view.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  input.blur();
}

/** The choices of a field; a search list is opened and closed to read them. */
export async function optionsOf(field) {
  if (field.type === "dropdown") {
    return [...field.controls[0].options]
      .filter((o) => o.value !== "" && !PLACEHOLDER.test(clean(o.textContent)))
      .map((o) => clean(o.textContent));
  }
  if (field.type === "radio" || field.type === "multiselect") return field.controls.map(choiceLabel);
  if (field.type === "search") {
    const found = (await openSearch(field)).map((o) => clean(o.textContent)).filter(Boolean);
    closeSearch(field);
    return found.slice(0, 200);
  }
  return [];
}

const matches = (text, wanted) => same(text, wanted) || clean(text).toLowerCase().startsWith(clean(wanted).toLowerCase());
const pick = (items, text, wanted) => items.find((i) => same(text(i), wanted)) || items.find((i) => matches(text(i), wanted));

async function write(field, value) {
  const [first] = field.controls;
  const view = first.ownerDocument.defaultView;
  switch (field.type) {
    case "text":
    case "textarea":
      setNativeValue(first, String(value));
      return null;
    case "dropdown": {
      const option = pick([...first.options], (o) => o.textContent, value);
      if (!option) return `"${value}" is not one of the choices.`;
      Object.getOwnPropertyDescriptor(view.HTMLSelectElement.prototype, "value").set.call(first, option.value);
      first.dispatchEvent(new view.Event("input", { bubbles: true }));
      first.dispatchEvent(new view.Event("change", { bubbles: true }));
      return null;
    }
    case "radio": {
      const radio = pick(field.controls, choiceLabel, value);
      if (!radio) return `"${value}" is not one of the choices.`;
      if (!radio.checked) radio.click();
      return null;
    }
    case "multiselect": {
      for (const wanted of [].concat(value)) {
        const box = pick(field.controls, choiceLabel, wanted);
        if (!box) return `"${wanted}" is not one of the choices.`;
        if (!box.checked) box.click();
      }
      return null;
    }
    case "checkbox": {
      const wanted = value === true || /^(true|yes|on|checked)$/i.test(String(value));
      if (first.checked !== wanted) first.click();
      return first.checked === wanted ? null : "The box did not change.";
    }
    case "search": {
      let option = pick(await openSearch(field), (o) => o.textContent, value);
      // Long lists (cities, schools) only show matches for what is typed.
      if (!option) option = pick(await openSearch(field, String(value)), (o) => o.textContent, value);
      if (!option) {
        closeSearch(field);
        return `"${value}" is not one of the choices.`;
      }
      press(option);
      const taken = await waitFor(() => valueOf(field), { timeout: 2500 });
      closeSearch(field);
      return taken ? null : "The choice did not take.";
    }
    default:
      return "This kind of field is not supported.";
  }
}

/** Set one field and say what happened. ``source`` is "resume" or "model". */
export async function setValue(field, value, { source = "resume" } = {}) {
  const result = { field: field.label, source };
  const shown = Array.isArray(value) ? value.join(", ") : String(value);
  const current = valueOf(field);
  const wantedBox = field.type === "checkbox" ? (/^(true|yes|on|checked)$/i.test(shown) ? "true" : "") : null;
  if (wantedBox !== null ? current === wantedBox : current && matches(current, shown)) {
    return { ...result, status: STATUS.UNCHANGED };
  }
  let problem;
  try {
    problem = await write(field, value);
  } catch (err) {
    problem = err && err.message ? err.message : String(err);
  }
  if (problem) {
    mark(field.container, "attention", problem);
    return { ...result, status: STATUS.NEEDS_YOU, note: problem };
  }
  mark(field.container, source === "model" ? "model" : "resume");
  return { ...result, status: STATUS.FILLED };
}

// ---------------------------------------------------------------------------
// What the profile knows

/** A phone number with its country code, from the profile's two parts. */
export function internationalPhone(personal = {}) {
  const local = String(personal.phone || "").trim();
  if (!local) return "";
  if (local.startsWith("+")) return local;
  const code = (String(personal.phone_country_code || "").match(/\+\s*(\d+)/) || [])[1];
  const digits = local.replace(/\D/g, "");
  return code ? `+${code}${digits.replace(/^0/, "")}` : local;
}

/**
 * The profile's value for a field, or undefined when the profile has none.
 * A file field answers ``{file: "resume"}``.
 */
export function knownValue(field, data) {
  const personal = data.personal || {};
  const links = data.links || {};
  const [first] = field.controls;
  const label = field.label.toLowerCase();
  const name = (first.name || first.id || "").toLowerCase();
  const sites = [].concat(links.websites || []);
  if (field.type === "file") return /resume|\bcv\b/.test(`${label} ${name}`) ? { file: "resume" } : undefined;
  if (field.step) return undefined;
  if (first.closest(".phone-input__country") || (/^country$/.test(label) && first.closest(".phone-input"))) {
    return personal.country;
  }
  if (first.type === "email" || /^e-?mail\b/.test(label)) return personal.email;
  if (first.type === "tel" || /^(phone|mobile)\b/.test(label)) return internationalPhone(personal);
  if (/^(legal )?first name|^given name/.test(label)) return personal.first_name;
  if (/^(legal )?last name|^family name|^surname/.test(label)) return personal.last_name;
  if (/^(full |legal )?name$/.test(label) || name === "name") {
    return clean(`${personal.first_name || ""} ${personal.last_name || ""}`) || undefined;
  }
  if (/linkedin/.test(label)) return links.linkedin;
  if (/github/.test(label)) return links.github || sites.find((s) => /github\.com/i.test(s));
  if (/^(website|portfolio|personal (web)?site)/.test(label)) return sites.find((s) => !/github\.com/i.test(s));
  if (/^(current )?location\b|^city\b/.test(label)) {
    if (field.type === "search") return personal.city;
    return [personal.city, personal.country].filter(Boolean).join(", ") || undefined;
  }
  if (/^current (company|employer)/.test(label) || name === "org") return (data.work_experience || [])[0]?.company;
  return undefined;
}

function attach(field, file) {
  const [input] = field.controls;
  const doc = input.ownerDocument;
  const transfer = new doc.defaultView.DataTransfer();
  transfer.items.add(toFile(doc, file));
  input.files = transfer.files;
  input.dispatchEvent(new doc.defaultView.Event("input", { bubbles: true }));
  input.dispatchEvent(new doc.defaultView.Event("change", { bubbles: true }));
}

/**
 * Fill what the profile knows. ``resume`` is ``{name, type, base64}`` or null.
 * Returns the report and the ids of the fields it dealt with.
 */
export async function fillKnown(doc, data, resume) {
  const report = [];
  const handled = new Set();
  for (const field of listFields(doc)) {
    const value = knownValue(field, data);
    if (value === undefined || value === null || value === "") continue;
    handled.add(field.id);
    if (!value.file) {
      report.push(await setValue(field, value));
      continue;
    }
    const current = valueOf(field);
    if (!resume) {
      if (!current) {
        mark(field.container, "attention");
        report.push({ field: field.label, status: STATUS.NEEDS_YOU, note: "There is no resume for this job to attach." });
      }
    } else if (current === resume.name) {
      report.push({ field: field.label, status: STATUS.UNCHANGED, source: "resume" });
    } else {
      attach(field, resume);
      await sleep(300);
      mark(field.container, "resume");
      report.push({ field: `${field.label}: ${resume.name}`, status: STATUS.FILLED, source: "resume" });
    }
  }
  return { report, handled };
}

/**
 * The required fields still empty, as questions for the backend, in two lots:
 * the form's own questions, and those of its voluntary disclosures section
 * (which the backend never shows to a model).
 */
export async function openQuestions(doc, handled = new Set()) {
  const lots = new Map();
  for (const field of listFields(doc)) {
    if (handled.has(field.id) || field.type === "file") continue;
    if (!field.required || valueOf(field)) continue;
    const options = await optionsOf(field);
    if (!lots.has(field.step)) lots.set(field.step, []);
    lots.get(field.step).push({
      id: field.id,
      label: field.label,
      type: field.type === "search" ? "dropdown" : field.type,
      options,
      hidden_text: field.hiddenText,
    });
  }
  return [...lots].map(([step, questions]) => ({ step, questions }));
}

/** Put the backend's answers into the page; unanswered ones are left for the applicant. */
export async function applyAnswers(doc, questions, answers) {
  const fields = new Map(listFields(doc).map((f) => [f.id, f]));
  const byId = new Map((answers || []).map((a) => [a.id, a]));
  const report = [];
  for (const question of questions) {
    const field = fields.get(question.id);
    const answer = byId.get(question.id);
    if (!field) continue;
    if (!answer || answer.value === null || answer.value === undefined) {
      mark(field.container, "attention", answer?.reason);
      report.push({ field: question.label, status: STATUS.NEEDS_YOU, note: answer?.reason || "No answer." });
      continue;
    }
    const source = answer.source === "model" ? "model" : "resume";
    const result = await setValue(field, answer.value, { source });
    report.push({ ...result, field: question.label, value: answer.value, note: result.note || answer.reason });
  }
  return report;
}
