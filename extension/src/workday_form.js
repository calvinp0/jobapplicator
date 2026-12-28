// Fills a Workday job application page.
//
// Pure DOM code: no extension APIs and no network. The content script
// (application_fill.js) fetches the data and passes it in, so this module can
// be tested against a saved page and run from a plain browser console.
//
// Workday builds every application form from the same parts, whatever the
// employer:
//
//   [data-automation-id="formField-<name>"]   one field: its label and widget
//   [role=group][aria-labelledby="<Section>-section"]   Work Experience, ...
//   [role=group][aria-labelledby="<Section>-<n>-panel"] one repeated box
//
// Nothing here clicks "Save and Continue" or "Submit".

export const STATUS = {
  FILLED: "filled",
  UNCHANGED: "unchanged",
  FAILED: "failed",
  NEEDS_YOU: "needs_you",
};

const PLACEHOLDER_OPTIONS = new Set(["select one", ""]);

const MARK_COLOURS = {
  resume: "#2e7d32", // copied from the resume or the profile file
  model: "#1565c0", // written by Claude
  attention: "#e65100", // left for the applicant
};

// ---------------------------------------------------------------------------
// Timing and events

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function waitFor(check, { timeout = 4000, interval = 80 } = {}) {
  const deadline = Date.now() + timeout;
  for (;;) {
    const value = check();
    if (value) return value;
    if (Date.now() > deadline) return null;
    await sleep(interval);
  }
}

// Workday's option lists ignore a bare click(): they act on the pointer and
// mouse events that come before it.
export function press(el) {
  const view = el.ownerDocument.defaultView;
  const rect = el.getBoundingClientRect();
  const init = {
    bubbles: true,
    cancelable: true,
    composed: true,
    view,
    button: 0,
    clientX: rect.x + rect.width / 2,
    clientY: rect.y + rect.height / 2,
  };
  const Pointer = view.PointerEvent || view.MouseEvent;
  for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
    const Ctor = type.startsWith("pointer") ? Pointer : view.MouseEvent;
    let event;
    try {
      event = new Ctor(type, init);
    } catch {
      // Some environments refuse a view they did not make themselves.
      const { view: _view, ...plain } = init;
      event = new Ctor(type, plain);
    }
    el.dispatchEvent(event);
  }
}

function pressKey(el, key) {
  const view = el.ownerDocument.defaultView;
  for (const type of ["keydown", "keyup"]) {
    el.dispatchEvent(new view.KeyboardEvent(type, { key, bubbles: true, cancelable: true }));
  }
}

// React keeps its own copy of an input's value. Assigning el.value directly
// is overwritten on the next render, so call the native setter and then
// announce the change the way typing would.
export function setNativeValue(el, value, { leave = true } = {}) {
  const view = el.ownerDocument.defaultView;
  const proto =
    el.tagName === "TEXTAREA" ? view.HTMLTextAreaElement.prototype : view.HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
  el.focus();
  setter.call(el, value);
  el.dispatchEvent(new view.Event("input", { bubbles: true }));
  el.dispatchEvent(new view.Event("change", { bubbles: true }));
  // Announce leaving the field ourselves: a real blur() says nothing when the
  // tab is in the background, and Workday validates on focusout.
  if (leave) el.dispatchEvent(new view.FocusEvent("focusout", { bubbles: true }));
}

// ---------------------------------------------------------------------------
// Reading the page

// For a value inside a double-quoted attribute selector.
const quoted = (value) => String(value).replace(/["\\]/g, "\\$&");

export const clean = (text) => String(text ?? "").replace(/\s+/g, " ").trim();

// --- Hidden text ------------------------------------------------------------
//
// A page can carry text a person never sees: white-on-white, zero-sized,
// pushed off screen. Such text has been used to slip instructions to
// language models. Question text goes to a model, so only what the applicant
// can see is read, and a field that hides text is not sent at all.

function hiddenByStyle(el) {
  const view = el.ownerDocument.defaultView;
  if (el.hidden) return true;
  const style = view.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") {
    return true;
  }
  if (parseFloat(style.opacity) === 0 || parseFloat(style.fontSize) === 0) return true;
  const clipped = /rect\(\s*0(px)?[\s,]+0(px)?[\s,]+0(px)?[\s,]+0(px)?\s*\)|rect\(\s*1px[\s,]+1px[\s,]+1px[\s,]+1px\s*\)/;
  if (clipped.test(style.clip || "") || /inset\(\s*(50|100)%/.test(style.clipPath || "")) return true;
  const tiny = (value) => value !== "" && value !== "auto" && parseFloat(value) <= 1;
  if (style.overflow === "hidden" && (tiny(style.width) || tiny(style.height))) return true;
  if (style.position === "absolute" || style.position === "fixed") {
    for (const side of [style.left, style.top, style.textIndent]) {
      if (parseFloat(side) <= -999) return true;
    }
  }
  return parseFloat(style.textIndent) <= -999;
}

/** The text of ``root`` a person can see, and the text they cannot. */
export function splitText(root) {
  const doc = root.ownerDocument;
  const shown = [];
  const hidden = [];
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.nodeValue.trim()) continue;
    let concealed = false;
    for (let el = node.parentElement; el; el = el.parentElement) {
      if (hiddenByStyle(el)) {
        concealed = true;
        break;
      }
      if (el === root) break;
    }
    (concealed ? hidden : shown).push(node.nodeValue);
  }
  return { shown: clean(shown.join(" ")), hidden: clean(hidden.join(" ")) };
}

export const visibleText = (el) => (el ? splitText(el).shown : "");

export function same(a, b) {
  return clean(a).toLowerCase() === clean(b).toLowerCase();
}

export function isWorkdayApplication(url) {
  try {
    const parsed = new URL(url);
    return /(^|\.)myworkday(jobs|site)\.com$/.test(parsed.hostname) && /\/apply(\/|$)/.test(parsed.pathname);
  } catch {
    return false;
  }
}

export function currentStep(doc) {
  const active = doc.querySelector('[data-automation-id="progressBarActiveStep"]');
  const lines = clean(active?.textContent).replace(/^current step \d+ of \d+/i, "");
  return clean(lines);
}

export function fieldName(container) {
  return (container.getAttribute("data-automation-id") || "").replace(/^formField-?/, "");
}

export function fieldLabel(container) {
  const label = container.querySelector("label, legend");
  return visibleText(label).replace(/\*$/, "").trim();
}

function isRequired(container) {
  if (container.querySelector('[aria-required="true"]')) return true;
  return /\*$/.test(clean(container.querySelector("label, legend")?.textContent));
}

export function fieldType(container) {
  if (container.querySelector('[data-automation-id="dateSectionYear-input"]')) return "date";
  if (container.querySelector('[data-automation-id="multiSelectContainer"]')) return "multiselect";
  if (container.querySelector('button[aria-haspopup="listbox"]')) return "dropdown";
  if (container.querySelector('input[type="file"], [data-automation-id="attachments-FileUpload"]')) {
    return "file";
  }
  if (container.querySelector('input[type="radio"]')) return "radio";
  if (container.querySelector('input[type="checkbox"]')) return "checkbox";
  if (container.querySelector("textarea")) return "textarea";
  if (container.querySelector('input[type="text"], input:not([type])')) return "text";
  return "unknown";
}

function radioLabel(container, radio) {
  const doc = container.ownerDocument;
  const label = radio.id ? doc.querySelector(`label[for="${quoted(radio.id)}"]`) : null;
  return clean(label?.textContent || radio.value);
}

function selectedPills(container) {
  return [...container.querySelectorAll('[data-automation-id="selectedItem"]')].map((pill) =>
    clean(pill.textContent)
  );
}

export function fieldValue(container) {
  switch (fieldType(container)) {
    case "dropdown": {
      const text = clean(container.querySelector('button[aria-haspopup="listbox"]').textContent);
      return PLACEHOLDER_OPTIONS.has(text.toLowerCase()) ? "" : text;
    }
    case "multiselect":
      return selectedPills(container).join(", ");
    case "radio": {
      const checked = container.querySelector('input[type="radio"]:checked');
      return checked ? radioLabel(container, checked) : "";
    }
    case "checkbox":
      return container.querySelector('input[type="checkbox"]').checked ? "true" : "";
    case "date": {
      const month = container.querySelector('[data-automation-id="dateSectionMonth-input"]');
      const year = container.querySelector('[data-automation-id="dateSectionYear-input"]');
      return [month?.value, year?.value].filter(Boolean).join("/");
    }
    case "text":
    case "textarea":
      return container.querySelector("textarea, input").value;
    default:
      return "";
  }
}

export function fieldIn(scope, name) {
  return scope.querySelector(`[data-automation-id="formField-${name}"]`);
}

export function section(doc, title) {
  return doc.querySelector(`[role="group"][aria-labelledby="${title}-section"]`);
}

export function panels(sectionEl) {
  return [...sectionEl.querySelectorAll('[role="group"][aria-labelledby$="-panel"]')];
}

function listbox(doc) {
  // A multiselect keeps its chosen items in a ul[role=listbox] too
  // ("selectedItemList"); that one is part of the form, not an open list.
  return doc.querySelector(
    '[data-automation-id="activeListContainer"], ul[role="listbox"]:not([data-automation-id="selectedItemList"])'
  );
}

async function closePopups(doc) {
  for (let attempt = 0; attempt < 3 && listbox(doc); attempt += 1) {
    // A dropdown closes when its own button is pressed again.
    const opener = doc.querySelector('button[aria-haspopup="listbox"][aria-expanded="true"]');
    if (opener && attempt === 0) opener.click();
    else {
      pressKey(doc.activeElement || doc.body, "Escape");
      pressKey(listbox(doc), "Escape");
      if (attempt === 2) press(doc.querySelector("main h2, main h3") || doc.body);
    }
    await waitFor(() => !listbox(doc), { timeout: 700 });
  }
}

async function dropdownOptions(container) {
  const doc = container.ownerDocument;
  const button = container.querySelector('button[aria-haspopup="listbox"]');
  await closePopups(doc);
  button.click();
  // The list is drawn outside the form and named by aria-controls once open.
  const list = await waitFor(() => {
    const id = button.getAttribute("aria-controls");
    return (id && doc.getElementById(id)) || listbox(doc);
  });
  if (!list) return { list: null, options: [] };
  const options = [...list.querySelectorAll('[role="option"]')].filter(
    (option) => !PLACEHOLDER_OPTIONS.has(clean(option.textContent).toLowerCase())
  );
  return { list, options };
}

async function multiselectOptions(container) {
  const doc = container.ownerDocument;
  const input = container.querySelector('[data-automation-id="multiSelectContainer"] input');
  await closePopups(doc);
  input.click();
  const list = await waitFor(() => doc.querySelector('[data-automation-id="activeListContainer"]'));
  if (!list) return [];
  return [...list.querySelectorAll('[data-automation-id="promptOption"]')];
}

/** The choices a field offers, read by opening it. Empty for free text. */
export async function fieldOptions(container) {
  const doc = container.ownerDocument;
  const type = fieldType(container);
  let options = [];
  if (type === "radio") {
    return [...container.querySelectorAll('input[type="radio"]')].map((r) => radioLabel(container, r));
  }
  if (type === "dropdown") options = (await dropdownOptions(container)).options;
  if (type === "multiselect") options = await multiselectOptions(container);
  const texts = options.map((option) => visibleText(option));
  const concealed = options.map((option) => splitText(option).hidden).filter(Boolean);
  await closePopups(doc);
  if (concealed.length) texts.hiddenText = concealed.join(" ");
  return texts;
}

// ---------------------------------------------------------------------------
// Writing one field

// Words for each level of degree. Employers name them differently: "Masters",
// "Master's Degree", "MSc".
const DEGREE_LEVELS = [
  /\b(doctorate|doctoral|doctor|ph\.?\s?d)\b\.?/gi,
  /\b(master['’]s|masters?)\b/gi,
  /\b(bachelor['’]s|bachelors?)\b/gi,
  /\b(post-?\s?diploma studies|(post-?\s?)?graduate certificate)\b/gi,
];

/**
 * The choice that names the same level of degree as ``value`` and nothing
 * more. One that says more ("Master of Business Administration", "Bachelor of
 * Science") may not be true of the applicant, so it is never picked.
 */
export function sameDegree(choices, value) {
  const level = DEGREE_LEVELS.find((words) => clean(value).search(words) >= 0);
  if (!level) return undefined;
  return choices.find((choice) => {
    if (clean(choice).search(level) < 0) return false;
    const rest = clean(choice).replace(level, " ").replace(/\b(degree|level|or|equivalent)\b/gi, " ");
    return !/[a-z0-9]/i.test(rest);
  });
}

const MAX_CHOICES_SHOWN = 15;

/** ``match`` may find the choice to use when none reads exactly as ``value``. */
async function setDropdown(container, value, match) {
  const doc = container.ownerDocument;
  const { options } = await dropdownOptions(container);
  const texts = options.map((o) => clean(o.textContent));
  const chosen = texts.find((text) => same(text, value)) ?? (match && match(texts, value));
  if (chosen === undefined) {
    await closePopups(doc);
    if (!texts.length) return `The choices could not be read, so "${value}" was not set.`;
    const shown = texts.slice(0, MAX_CHOICES_SHOWN).join(", ");
    return `"${value}" is not one of the choices. Pick from: ${shown}${texts.length > MAX_CHOICES_SHOWN ? ", …" : "."}`;
  }
  press(options[texts.indexOf(chosen)]);
  const button = container.querySelector('button[aria-haspopup="listbox"]');
  const ok = await waitFor(() => same(button.textContent, chosen));
  await closePopups(doc);
  return ok ? null : "The choice did not take.";
}

// A multiselect is a searchable list that may nest: "Website" opens a second
// list with "NVIDIA.COM". ``path`` names one option per level.
async function setMultiselect(container, path) {
  const doc = container.ownerDocument;
  const input = container.querySelector('[data-automation-id="multiSelectContainer"] input');
  const target = path[path.length - 1];
  await closePopups(doc);
  input.click();
  for (const [depth, step] of path.entries()) {
    let option = await waitFor(() =>
      [...doc.querySelectorAll('[data-automation-id="activeListContainer"] [data-automation-id="promptOption"]')].find(
        (o) => same(o.textContent, step)
      )
    );
    if (!option && depth === 0) {
      // Long lists (skills, fields of study) only show matches for a search.
      setNativeValue(input, step);
      input.focus();
      pressKey(input, "Enter");
      option = await waitFor(
        () =>
          selectedPills(container).some((pill) => same(pill, target))
            ? null
            : [
                ...doc.querySelectorAll('[data-automation-id="activeListContainer"] [data-automation-id="promptOption"]'),
              ].find((o) => same(o.textContent, step)),
        { timeout: 4000 }
      );
    }
    // A search with a single match is chosen by Workday itself on Enter.
    if (!option && selectedPills(container).some((pill) => same(pill, target))) break;
    if (!option) {
      await closePopups(doc);
      return `"${step}" is not one of the choices.`;
    }
    press(option);
    await sleep(250);
  }
  const ok = await waitFor(() => selectedPills(container).some((pill) => same(pill, target)), {
    timeout: 2500,
  });
  await closePopups(doc);
  return ok ? null : `"${target}" opens further choices; pick one yourself.`;
}

function setRadio(container, value) {
  const radio = [...container.querySelectorAll('input[type="radio"]')].find((r) =>
    same(radioLabel(container, r), value)
  );
  if (!radio) return `"${value}" is not one of the choices.`;
  if (!radio.checked) radio.click();
  return radio.checked ? null : "The choice did not take.";
}

function setCheckbox(container, value) {
  const box = container.querySelector('input[type="checkbox"]');
  const wanted = value === true || /^(true|yes|on|checked)$/i.test(String(value));
  if (box.checked !== wanted) box.click();
  return box.checked === wanted ? null : "The checkbox did not change.";
}

// A date is one widget with a box for the month and one for the year. Each
// part is given time to register before the next: written back to back,
// Workday in Firefox keeps the month and loses the year ("Invalid Date: 01/").
// The widget is only left once, after the year, as it is when typed.
async function setDate(container, { month, year }) {
  const monthInput = container.querySelector('[data-automation-id="dateSectionMonth-input"]');
  const yearInput = container.querySelector('[data-automation-id="dateSectionYear-input"]');
  if (monthInput && !month) return "The month is unknown.";
  if (!year) return "The year is unknown.";
  if (monthInput) {
    setNativeValue(monthInput, String(month).padStart(2, "0"), { leave: false });
    await sleep(200);
  }
  setNativeValue(yearInput, String(year), { leave: false });
  await sleep(200);
  yearInput.dispatchEvent(new container.ownerDocument.defaultView.FocusEvent("focusout", { bubbles: true }));
  await sleep(100);
  return null;
}

function dateText({ month, year }, withMonth) {
  return [withMonth ? month : null, year].filter(Boolean).join("/");
}

export function mark(container, kind, note) {
  container.style.outline = `2px solid ${MARK_COLOURS[kind]}`;
  container.style.outlineOffset = "4px";
  container.dataset.jobapplyFill = kind;
  if (note) container.title = note;
}

/**
 * Set one field and say what happened.
 *
 * ``value`` is a string, except: a date takes ``{month, year}``, a
 * multiselect takes a string or a path of strings, a checkbox takes a
 * boolean. ``source`` is "resume" or "model" and only picks the highlight.
 * ``match`` lets a dropdown take a choice worded differently, and
 * ``alternatives`` are tried in turn when a multiselect does not offer ``value``.
 */
export async function setField(container, value, { source = "resume", name, match, alternatives = [] } = {}) {
  const type = fieldType(container);
  const label = name || fieldLabel(container) || fieldName(container);
  const result = { field: label, source };
  const hasMonth = Boolean(container.querySelector('[data-automation-id="dateSectionMonth-input"]'));
  const wanted =
    type === "date"
      ? dateText(value, hasMonth)
      : type === "checkbox"
        ? value === true || /^(true|yes|on|checked)$/i.test(String(value))
          ? "true"
          : ""
        : Array.isArray(value)
          ? value[value.length - 1]
          : String(value ?? "");
  const current = type === "date" ? fieldValue(container).replace(/^0/, "") : fieldValue(container);
  const equal =
    type === "text" || type === "textarea"
      ? current.replace(/\r\n/g, "\n") === wanted
      : type === "multiselect"
        ? selectedPills(container).some((pill) => [wanted, ...alternatives].some((text) => same(pill, text)))
        : same(current, wanted);
  if (equal) return { ...result, status: STATUS.UNCHANGED };

  let problem = null;
  try {
    if (type === "text" || type === "textarea") {
      setNativeValue(container.querySelector("textarea, input"), wanted);
    } else if (type === "dropdown") problem = await setDropdown(container, wanted, match);
    else if (type === "multiselect") {
      problem = await setMultiselect(container, [].concat(value));
      for (const other of alternatives) {
        if (!problem) break;
        if (!(await setMultiselect(container, [other]))) problem = null;
      }
    }
    else if (type === "radio") problem = setRadio(container, wanted);
    else if (type === "checkbox") problem = setCheckbox(container, value);
    else if (type === "date") problem = await setDate(container, value);
    else problem = "This kind of field is not supported.";
  } catch (err) {
    problem = err && err.message ? err.message : String(err);
  }
  if (problem) {
    mark(container, "attention", problem);
    return { ...result, status: STATUS.FAILED, note: current ? `${problem} (The form has "${current}" now.)` : problem };
  }
  mark(container, source === "model" ? "model" : "resume");
  return { ...result, status: STATUS.FILLED };
}

// ---------------------------------------------------------------------------
// My Information

const PERSONAL_FIELDS = {
  first_name: "legalName--firstName",
  last_name: "legalName--lastName",
  first_name_local: "legalName--firstNameLocal",
  last_name_local: "legalName--lastNameLocal",
  address_line1: "addressLine1",
  city: "city",
  postal_code: "postalCode",
  country: "country",
  phone_type: "phoneType",
  phone_country_code: "countryPhoneCode",
  phone: "phoneNumber",
  previous_worker: "candidateIsPreviousWorker",
  source: "source",
};

export async function fillMyInformation(doc, data) {
  const report = [];
  const handled = new Set();
  for (const [key, name] of Object.entries(PERSONAL_FIELDS)) {
    const value = (data.personal || {})[key];
    const container = fieldIn(doc, name);
    if (!container || value === undefined || value === null || value === "") continue;
    handled.add(container);
    report.push(await setField(container, value));
  }
  return { report, handled };
}

// ---------------------------------------------------------------------------
// My Experience

async function resizePanels(sectionEl, count) {
  const add = () => sectionEl.querySelector('[data-automation-id="add-button"]');
  for (let guard = 0; panels(sectionEl).length < count && guard < 20; guard += 1) {
    const before = panels(sectionEl).length;
    add().click();
    await waitFor(() => panels(sectionEl).length > before);
  }
  for (let guard = 0; panels(sectionEl).length > count && guard < 20; guard += 1) {
    const all = panels(sectionEl);
    const remove = [...all[all.length - 1].querySelectorAll("button")].find((b) =>
      same(b.textContent, "Delete")
    );
    if (!remove) break;
    remove.click();
    await waitFor(() => panels(sectionEl).length < all.length);
  }
  return panels(sectionEl).length === count;
}

async function fillPanels(doc, title, rows, fillRow) {
  const report = [];
  const handled = new Set();
  const sectionEl = section(doc, title);
  if (!sectionEl || !rows.length) return { report, handled };
  if (!(await resizePanels(sectionEl, rows.length))) {
    report.push({
      field: title.replace(/-/g, " "),
      status: STATUS.FAILED,
      note: `Could not make ${rows.length} boxes.`,
    });
    return { report, handled };
  }
  for (const [index, row] of rows.entries()) {
    // Re-read the panel each time: ticking "I currently work here" redraws it.
    const panel = () => panels(sectionEl)[index];
    const prefix = `${title.replace(/-/g, " ")} ${index + 1}`;
    // ``optional``: not every employer asks for it, so its absence is no error.
    const set = async (name, value, { optional = false, ...options } = {}) => {
      const container = optional
        ? fieldIn(panel(), name)
        : await waitFor(() => fieldIn(panel(), name), { timeout: 1500 });
      if (!container && optional) return;
      if (!container) {
        report.push({ field: `${prefix}: ${name}`, status: STATUS.FAILED, note: "Field not found." });
        return;
      }
      const result = await setField(container, value, options);
      report.push({ ...result, field: `${prefix}: ${result.field}` });
    };
    await fillRow(row, set);
    for (const container of panel().querySelectorAll('[data-automation-id^="formField"]')) {
      handled.add(container);
    }
  }
  return { report, handled };
}

function fillWorkExperience(doc, boxes) {
  return fillPanels(doc, "Work-Experience", boxes, async (box, set) => {
    await set("jobTitle", box.job_title);
    await set("companyName", box.company);
    if (box.location) await set("location", box.location, { optional: true });
    await set("currentlyWorkHere", Boolean(box.current));
    await set("startDate", { month: box.from_month, year: box.from_year });
    if (!box.current) await set("endDate", { month: box.to_month, year: box.to_year });
    await set("roleDescription", box.description);
  });
}

function fillEducation(doc, rows) {
  return fillPanels(doc, "Education", rows, async (row, set) => {
    await set("schoolName", row.school);
    if (row.degree) await set("degree", row.degree, { match: sameDegree });
    if (row.field_of_study) {
      await set("fieldOfStudy", row.field_of_study, {
        optional: true,
        alternatives: row.field_of_study_alternatives || [],
      });
    }
    if (row.gpa !== undefined && row.gpa !== null && row.gpa !== "") {
      await set("gradeAverage", String(row.gpa), { optional: true });
    }
    if (row.from_year) await set("firstYearAttended", { year: row.from_year }, { optional: true });
    if (row.to_year) await set("lastYearAttended", { year: row.to_year }, { optional: true });
  });
}

function fillWebsites(doc, urls) {
  return fillPanels(doc, "Websites", urls, async (url, set) => {
    await set("url", url);
  });
}

async function fillSkills(doc, skills) {
  const report = [];
  const handled = new Set();
  const container = fieldIn(doc, "skills");
  if (!container || !skills.length) return { report, handled };
  handled.add(container);
  for (const skill of skills) {
    const result = await setField(container, skill, { name: `Skill: ${skill}` });
    report.push(result);
  }
  return { report, handled };
}

const JOB_ID_RE = /(?<![A-Za-z0-9])((?:JR|REQ|R)[-_]?\d{3,})(?!\d)/i;

function uploadedFiles(doc) {
  return [...doc.querySelectorAll('[data-automation-id="file-upload-item"]')].map((item) => ({
    item,
    name: clean(item.querySelector('[data-automation-id="file-upload-item-name"]')?.textContent),
    remove: item.querySelector('[data-automation-id="delete-file"]'),
  }));
}

export function toFile(doc, file) {
  const view = doc.defaultView;
  const bytes = Uint8Array.from(view.atob(file.base64), (c) => c.charCodeAt(0));
  return new view.File([bytes], file.name, { type: file.type });
}

/**
 * Attach this job's resume and the standing attachments (transcripts).
 *
 * "Use My Last Application" carries over the files of the previous
 * application. Two kinds are removed first: a resume named for a different
 * job, and an upload an attachment says it replaces (the same transcript
 * under an unclear name). Anything else already there is left alone.
 *
 * ``files`` holds ``{name, type, base64}`` for each file to attach.
 */
export async function attachFiles(doc, files, data) {
  const report = [];
  const area = doc.querySelector('[data-automation-id="attachments-FileUpload"]');
  if (!area) return report;
  const container = area.closest('[data-automation-id^="formField"]');
  if (!data.resume_file) {
    report.push({
      field: "Resume file",
      status: STATUS.NEEDS_YOU,
      note: "No exported resume was found for this job.",
    });
  }
  // Remove an upload only when its replacement is in hand, so a failed
  // download never leaves the form with fewer files than it had.
  const coming = new Set(files.map((file) => file.name));
  const replaced = new Set(
    (data.attachments || []).filter((a) => coming.has(a.name)).flatMap((a) => a.replaces || [])
  );
  const haveResume = Boolean(data.resume_file && coming.has(data.resume_file.name));
  const isStale = (name) => {
    const otherJob = name.match(JOB_ID_RE);
    return (
      replaced.has(name) || Boolean(haveResume && otherJob && !same(otherJob[1], data.external_job_id))
    );
  };
  for (let guard = 0; guard < 20; guard += 1) {
    // Each removal redraws the list, so find the next one afresh.
    const uploaded = uploadedFiles(doc).find((item) => isStale(item.name) && item.remove);
    if (!uploaded) break;
    const before = uploadedFiles(doc).length;
    uploaded.remove.click();
    const gone = await waitFor(() => uploadedFiles(doc).length < before);
    if (!gone) {
      report.push({ field: `Remove ${uploaded.name}`, status: STATUS.NEEDS_YOU, note: "Remove it yourself." });
      break;
    }
    report.push({ field: `Removed ${uploaded.name}`, status: STATUS.FILLED, source: "resume" });
  }
  let failed = false;
  for (const file of files) {
    const field = `File: ${file.name}`;
    if (uploadedFiles(doc).some((uploaded) => uploaded.name === file.name)) {
      report.push({ field, status: STATUS.UNCHANGED });
      continue;
    }
    // Workday redraws the input after each upload, so look it up every time.
    const input = area.querySelector('input[type="file"]') || doc.querySelector('main input[type="file"]');
    let ok = false;
    if (input) {
      const transfer = new doc.defaultView.DataTransfer();
      transfer.items.add(toFile(doc, file));
      input.files = transfer.files;
      input.dispatchEvent(new doc.defaultView.Event("change", { bubbles: true }));
      ok = await waitFor(
        () =>
          uploadedFiles(doc).some(
            (uploaded) =>
              uploaded.name === file.name &&
              uploaded.item.querySelector('[data-automation-id="file-upload-successful"]')
          ),
        { timeout: 20000 }
      );
    }
    failed = failed || !ok;
    report.push(
      ok
        ? { field, status: STATUS.FILLED, source: "resume" }
        : { field, status: STATUS.NEEDS_YOU, note: "Upload this file yourself." }
    );
  }
  if (container && report.length) mark(container, failed ? "attention" : "resume");
  return report;
}

export async function fillMyExperience(doc, data, files = []) {
  const report = [];
  const handled = new Set();
  const links = data.links || {};
  const parts = [
    await fillWorkExperience(doc, data.work_experience || []),
    await fillEducation(doc, data.education || []),
    await fillSkills(doc, data.skills || []),
    await fillWebsites(doc, links.websites || []),
  ];
  for (const part of parts) {
    report.push(...part.report);
    part.handled.forEach((container) => handled.add(container));
  }
  const linkedIn = fieldIn(doc, "linkedInAccount");
  if (linkedIn && links.linkedin) {
    handled.add(linkedIn);
    report.push(await setField(linkedIn, links.linkedin));
  }
  report.push(...(await attachFiles(doc, files, data)));
  for (const title of ["Work-Experience", "Education", "Skills", "Websites", "CV/Gradesheet", "Resume/CV"]) {
    const sectionEl = section(doc, title);
    if (!sectionEl) continue;
    for (const container of sectionEl.querySelectorAll('[data-automation-id^="formField"]')) {
      handled.add(container);
    }
  }
  return { report, handled };
}

// ---------------------------------------------------------------------------
// Whole page

/** Fill what the resume and the profile file settle. */
export async function fillKnownFields(doc, data, files = []) {
  const step = currentStep(doc);
  let result = { report: [], handled: new Set() };
  if (/my information/i.test(step)) result = await fillMyInformation(doc, data);
  else if (/my experience/i.test(step)) result = await fillMyExperience(doc, data, files);
  return { step, ...result };
}

/**
 * The required fields that are still empty, as questions for the backend.
 *
 * Each has ``id`` (the field's automation id), ``label``, ``type`` and
 * ``options``. Dropdowns are opened and closed to read their choices.
 */
export async function openQuestions(doc, handled = new Set()) {
  const questions = [];
  for (const container of doc.querySelectorAll('main [data-automation-id^="formField"]')) {
    if (handled.has(container)) continue;
    const type = fieldType(container);
    if (type === "unknown" || type === "file" || type === "date") continue;
    if (!isRequired(container) || fieldValue(container)) continue;
    const label = fieldLabel(container);
    if (!label) continue;
    const options = await fieldOptions(container);
    // Text in the question that is not shown on screen. The backend will not
    // pass such a question to a model.
    // Only the label and the choices are checked, because only they are
    // sent. Elsewhere Workday itself keeps off-screen text for screen
    // readers ("1 item selected", "current value is 1/2023").
    const labelEl = container.querySelector("label, legend");
    const hiddenText = clean(
      [labelEl ? splitText(labelEl).hidden : "", options.hiddenText].filter(Boolean).join(" ")
    );
    questions.push({
      id: container.getAttribute("data-automation-id"),
      label,
      type,
      options: [...options],
      hidden_text: hiddenText,
    });
  }
  return questions;
}

/** Write the backend's answers into the page. */
export async function applyAnswers(doc, questions, answers) {
  const report = [];
  const byId = new Map(answers.map((answer) => [answer.id, answer]));
  for (const question of questions) {
    const container = doc.querySelector(`main [data-automation-id="${quoted(question.id)}"]`);
    const answer = byId.get(question.id);
    if (!container) continue;
    if (!answer || answer.value === null || answer.value === undefined) {
      const note = answer?.reason || "No answer.";
      mark(container, "attention", note);
      report.push({ field: question.label, status: STATUS.NEEDS_YOU, note });
      continue;
    }
    const source = answer.source === "model" ? "model" : "resume";
    const result = await setField(container, answer.value, { source });
    if (result.status === STATUS.FILLED && answer.reason) container.title = answer.reason;
    report.push({ ...result, field: question.label, value: answer.value, note: result.note || answer.reason });
  }
  return report;
}

// --- Moving to the next page --------------------------------------------------

/**
 * The page's "Save and Continue" button, or null.
 *
 * Matched on its wording, not its position: on the last page the same footer
 * button reads "Submit", and that one is never returned.
 */
export function continueButton(doc) {
  const button = doc.querySelector('[data-automation-id="pageFooterNextButton"]');
  if (!button || button.disabled) return null;
  return /^save and continue$/i.test(clean(button.textContent)) ? button : null;
}

/** What Workday says is wrong with the page, after it refused to save it. */
export function pageErrors(doc) {
  const found = doc.querySelectorAll(
    '[data-automation-id="errorMessage"], [data-automation-id="errorBanner"], [role="alert"], [id$="-error"]'
  );
  return [...new Set([...found].map((el) => visibleText(el)).filter(Boolean))].slice(0, 6);
}

// --- The job posting ------------------------------------------------------------

/** Where Workday serves the posting behind an application page, or null. */
function postingSite(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  const match = parsed.pathname.match(/^\/(?:[a-z]{2}-[A-Z]{2}\/)?([^/]+)(\/job\/.+?)(?:\/apply(?:\/.*)?)?$/);
  if (!match || !parsed.hostname.endsWith(".myworkdayjobs.com")) return null;
  return { base: `/wday/cxs/${parsed.hostname.split(".")[0]}/${match[1]}`, job: match[2] };
}

/** Where the site serves a posting as data, for a posting or application address. */
export function postingApiPath(url) {
  const site = postingSite(url);
  return site ? site.base + site.job : null;
}

/** Where the site's job search is served, for looking a posting up by its id. */
export function postingSearchPath(url) {
  const site = postingSite(url);
  return site ? `${site.base}/jobs` : null;
}

/** A job posting on a Workday site, before "Apply" has been pressed. */
export function isWorkdayPosting(url) {
  return Boolean(postingSite(url)) && !isWorkdayApplication(url);
}

/**
 * Where a careers site that hands its applications to Workday (jobs.nvidia.com)
 * serves one job as data: the job is named by ``pid=`` or ``/careers/job/<id>``.
 */
export function careersJobApiPath(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || !/^\/careers(\/|$)/.test(parsed.pathname)) return null;
  const id = (parsed.pathname.match(/^\/careers\/job\/(\d+)/) || [])[1] || parsed.searchParams.get("pid") || "";
  if (!/^\d+$/.test(id)) return null;
  const domain = parsed.searchParams.get("domain") || parsed.hostname.split(".").slice(-2).join(".");
  return `/api/apply/v2/jobs/${id}?domain=${encodeURIComponent(domain)}`;
}

const byText = (doc, pattern) =>
  [...doc.querySelectorAll("a, button")].find((el) => pattern.test(clean(el.textContent)) && el.offsetParent !== null);

/** The posting's own "Apply" button, which reads "Continue Application" once a draft exists. */
export function applyButton(doc) {
  return (
    doc.querySelector('[data-automation-id="adventureButton"], [data-automation-id="continueButton"]') ||
    byText(doc, /^(apply|apply now|continue application)$/i) ||
    null
  );
}

/** The "Use My Last Application" choice offered after "Apply". */
export function lastApplicationButton(doc) {
  return (
    doc.querySelector('[data-automation-id="useMyLastApplication"]') || byText(doc, /^use my last application$/i) || null
  );
}

const CONCEALING_STYLE = /display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?![.\d])|-\d{4,}px/i;

/** A posting's HTML as the text a reader sees, one line per paragraph or bullet. */
export function postingText(doc, html) {
  const parsed = new doc.defaultView.DOMParser().parseFromString(String(html || ""), "text/html");
  for (const el of parsed.querySelectorAll("script, style, template, noscript, [hidden], [style]")) {
    if (el.tagName !== "P" && el.tagName !== "DIV" && el.tagName !== "SPAN" && el.tagName !== "LI") {
      el.remove();
    } else if (el.hidden || CONCEALING_STYLE.test(el.getAttribute("style") || "")) {
      el.remove();
    }
  }
  for (const el of parsed.querySelectorAll("li")) el.prepend("- ");
  for (const el of parsed.querySelectorAll("p, li, br, div, h1, h2, h3, h4")) el.after("\n");
  return parsed.body.textContent
    .split("\n")
    .map((text) => clean(text))
    .filter(Boolean)
    .join("\n");
}

/**
 * The employer's name for a Workday site, from its address.
 *
 * The posting itself names the hiring legal entity ("IL00 Mellanox
 * Technologies, Ltd."), which is not what the applicant calls the company.
 */
export function employerName(url) {
  let host;
  try {
    host = new URL(url).hostname;
  } catch {
    return "";
  }
  const tenant = host.split(".")[0].replace(/[-_]+/g, " ").trim();
  if (!tenant) return "";
  return tenant.length <= 6 ? tenant.toUpperCase() : tenant.replace(/\b[a-z]/g, (c) => c.toUpperCase());
}

/**
 * Wait for a form page to be drawn. The footer button appears first, switched
 * off, and the fields a moment later; the last page has no fields, only Submit.
 */
export function formReady(doc, { timeout = 45000 } = {}) {
  const footer = () => doc.querySelector('[data-automation-id="pageFooterNextButton"]');
  return waitFor(
    () => {
      const button = footer();
      if (!button || button.disabled || button.getAttribute("aria-disabled") === "true") return null;
      return doc.querySelector('[data-automation-id^="formField-"]') || submitButton(doc);
    },
    { timeout, interval: 200 }
  );
}

/** The footer's button of the last page, which reads "Submit". */
export function submitButton(doc) {
  const button = doc.querySelector('[data-automation-id="pageFooterNextButton"]');
  return button && /^submit$/i.test(clean(button.textContent)) ? button : null;
}

/**
 * Wait until the page has stopped changing.
 *
 * After a step loads, Workday fills in saved values and dropdown choices a
 * moment later. Reading the form before then sees empty fields.
 */
export function settled(doc, { quiet = 1500, timeout = 20000 } = {}) {
  const view = doc.defaultView;
  // The body, not <main>: Workday replaces <main> when it opens the form.
  const root = doc.body;
  return new Promise((resolve) => {
    let timer;
    const finish = () => {
      observer.disconnect();
      view.clearTimeout(timer);
      view.clearTimeout(limit);
      resolve();
    };
    const observer = new view.MutationObserver(() => {
      view.clearTimeout(timer);
      timer = view.setTimeout(finish, quiet);
    });
    observer.observe(root, { childList: true, subtree: true, attributes: true, characterData: true });
    timer = view.setTimeout(finish, quiet);
    const limit = view.setTimeout(finish, timeout);
  });
}
