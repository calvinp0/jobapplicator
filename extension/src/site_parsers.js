// DOM fallbacks for hosted Greenhouse, Lever and Ashby job pages.
//
// Used only for fields that JSON-LD leaves empty. Selectors are best effort;
// every lookup is read-only and the live DOM is never modified.

import { nodeToText, plainText } from "./html_text.js";

function metaContent(document, selector) {
  const node = document.querySelector(selector);
  const value = node ? node.getAttribute("content") : null;
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function firstText(document, selectors, transform) {
  for (const selector of selectors) {
    const node = document.querySelector(selector);
    if (!node) continue;
    let text = plainText(node.textContent || "");
    if (text && transform) text = plainText(transform(text));
    if (text) return { text, selector };
  }
  return null;
}

function firstDescription(document, selectors) {
  for (const selector of selectors) {
    const node = document.querySelector(selector);
    if (!node) continue;
    const text = nodeToText(node);
    if (text) return { text, selector };
  }
  return null;
}

function metaHit(document, selector) {
  const value = plainText(metaContent(document, selector));
  return value ? { text: value, selector } : null;
}

function titleTagHit(document, pattern, group) {
  const raw = document.title || "";
  const match = raw.match(pattern);
  const value = match ? plainText(match[group]) : null;
  return value ? { text: value, selector: "title" } : null;
}

function result(title, company, location, description) {
  return {
    title: title ? title.text : null,
    company: company ? company.text : null,
    location: location ? location.text : null,
    description: description ? description.text : null,
    matched_selectors: {
      title: title ? title.selector : null,
      company: company ? company.selector : null,
      location: location ? location.selector : null,
      description: description ? description.selector : null,
    },
  };
}

function parseGreenhouse(document) {
  const title = firstText(document, [
    "#header .app-title",
    ".job__title h1",
    ".job-post h1",
    "h1.section-header",
  ]);
  const company =
    firstText(document, ["#header .company-name", ".company-name"], (t) =>
      t.replace(/^at\s+/i, ""),
    ) ||
    metaHit(document, 'meta[property="og:site_name"]') ||
    titleTagHit(document, /^Job Application for .+? at (.+)$/i, 1);
  const location = firstText(document, [
    "#header .location",
    ".job__location",
    ".location",
  ]);
  const description = firstDescription(document, [
    "#content",
    ".job__description",
    ".job-post-content",
  ]);
  return result(title, company, location, description);
}

function parseLever(document) {
  const title = firstText(document, [".posting-headline h2"]);
  const company =
    metaHit(document, 'meta[property="og:site_name"]') ||
    titleTagHit(document, /^(.+?) - .+$/, 1);
  const location = firstText(document, [
    ".posting-categories .location",
    ".posting-headline .location",
  ]);
  const description = firstDescription(document, [
    ".posting-page .content",
    '[data-qa="job-description"]',
    ".section-wrapper",
  ]);
  return result(title, company, location, description);
}

function parseAshby(document) {
  // Ashby titles read "<role> @ <company>". The role part goes through the
  // generic og:title / title fallback labels so the caller treats it as one.
  const split = (value) => {
    const idx = value.lastIndexOf(" @ ");
    return idx > 0
      ? { role: value.slice(0, idx).trim(), company: value.slice(idx + 3).trim() }
      : { role: value, company: null };
  };
  const sources = [];
  const og = metaHit(document, 'meta[property="og:title"]');
  if (og) sources.push({ ...split(og.text), selector: "og:title" });
  const tag = plainText(document.title);
  if (tag) sources.push({ ...split(tag), selector: "title" });

  let title = firstText(document, ["h1"]);
  let company = metaHit(document, 'meta[property="og:site_name"]');
  for (const source of sources) {
    if (!title && source.role) title = { text: source.role, selector: source.selector };
    if (!company && source.company) {
      company = { text: source.company, selector: source.selector };
    }
  }
  const desc = metaHit(document, 'meta[property="og:description"]');
  return result(title, company, null, desc);
}

const SITE_PARSERS = {
  greenhouse: parseGreenhouse,
  lever: parseLever,
  ashby: parseAshby,
};

/**
 * @param {"greenhouse" | "lever" | "ashby" | string} platform
 * @param {Document} document
 * @returns {null | {
 *   title: string | null, company: string | null, location: string | null,
 *   description: string | null, matched_selectors: object
 * }}
 */
export function parseSitePage(platform, document) {
  const parser = SITE_PARSERS[platform];
  return parser ? parser(document) : null;
}
