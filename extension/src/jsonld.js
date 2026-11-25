// Defensive reader for schema.org JobPosting JSON-LD blocks.
//
// The page is untrusted: every block is parsed in try/catch, traversal is
// bounded, non-string values are ignored, and markup in descriptions is turned
// into text (see html_text.js). The reader never throws.

import {
  cleanText,
  htmlToText,
  DESCRIPTION_MAX_CHARS,
  FIELD_MAX_CHARS,
} from "./html_text.js";

const MAX_BLOCK_CHARS = 1_000_000;
const MAX_DEPTH = 6;
const MAX_NODES = 500;
const MAX_LOCATIONS = 10;

const JOB_POSTING_TYPE_RE = /(^|[/:#])JobPosting$/;

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isJobPosting(node) {
  const type = node["@type"];
  const types = Array.isArray(type) ? type : [type];
  return types.some((t) => typeof t === "string" && JOB_POSTING_TYPE_RE.test(t.trim()));
}

function collectPostings(value, depth, budget, found) {
  if (depth > MAX_DEPTH || budget.nodes <= 0) return;
  if (Array.isArray(value)) {
    for (const item of value) collectPostings(item, depth + 1, budget, found);
    return;
  }
  if (!isObject(value)) return;
  budget.nodes -= 1;
  if (isJobPosting(value)) found.push(value);
  if (value["@graph"] !== undefined) {
    collectPostings(value["@graph"], depth + 1, budget, found);
  }
}

function scriptTypeIsJsonLd(script) {
  const raw = script.getAttribute("type") || "";
  return raw.split(";")[0].trim().toLowerCase() === "application/ld+json";
}

function nameOf(doc, value) {
  if (isObject(value)) return cleanText(doc, value.name, FIELD_MAX_CHARS);
  return cleanText(doc, value, FIELD_MAX_CHARS);
}

function readCompany(doc, org) {
  if (Array.isArray(org)) {
    for (const item of org) {
      const name = nameOf(doc, item);
      if (name) return name;
    }
    return null;
  }
  return nameOf(doc, org);
}

function readPlace(doc, place) {
  if (typeof place === "string") return cleanText(doc, place, FIELD_MAX_CHARS);
  if (!isObject(place)) return null;
  const address = place.address;
  if (typeof address === "string") return cleanText(doc, address, FIELD_MAX_CHARS);
  if (isObject(address)) {
    const parts = [
      cleanText(doc, address.addressLocality, FIELD_MAX_CHARS),
      cleanText(doc, address.addressRegion, FIELD_MAX_CHARS),
      nameOf(doc, address.addressCountry),
    ].filter(Boolean);
    if (parts.length) return parts.join(", ");
  }
  return cleanText(doc, place.name, FIELD_MAX_CHARS);
}

function readLocation(doc, posting) {
  const raw = posting.jobLocation;
  const places = (Array.isArray(raw) ? raw : [raw]).slice(0, MAX_LOCATIONS);
  const seen = [];
  for (const place of places) {
    const text = readPlace(doc, place);
    if (text && !seen.includes(text)) seen.push(text);
  }
  if (seen.length) return cleanText(doc, seen.join("; "), FIELD_MAX_CHARS);
  const type = posting.jobLocationType;
  if (typeof type === "string" && type.trim().toUpperCase() === "TELECOMMUTE") {
    return "Remote";
  }
  return null;
}

function readIdentifier(doc, identifier) {
  if (isObject(identifier)) return cleanText(doc, identifier.value, FIELD_MAX_CHARS);
  return cleanText(doc, identifier, FIELD_MAX_CHARS);
}

function mapPosting(doc, node) {
  const title = cleanText(doc, node.title, FIELD_MAX_CHARS);
  if (!title) return null;
  const description =
    typeof node.description === "string"
      ? htmlToText(doc, node.description, { maxChars: DESCRIPTION_MAX_CHARS })
      : "";
  return {
    title,
    company: readCompany(doc, node.hiringOrganization),
    location: readLocation(doc, node),
    description: description || null,
    identifier: readIdentifier(doc, node.identifier),
    url: cleanText(doc, node.url, 2048),
    date_posted: cleanText(doc, node.datePosted, 64),
  };
}

/**
 * Find the first schema.org JobPosting with a usable title.
 *
 * @param {Document} document
 * @returns {{
 *   posting: null | {
 *     title: string, company: string | null, location: string | null,
 *     description: string | null, identifier: string | null,
 *     url: string | null, date_posted: string | null
 *   },
 *   counts: { blocks_found: number, blocks_malformed: number, job_postings_found: number }
 * }}
 */
export function readJobPostingJsonLd(document) {
  const counts = { blocks_found: 0, blocks_malformed: 0, job_postings_found: 0 };
  let posting = null;
  try {
    const scripts = Array.from(document.querySelectorAll("script[type]")).filter(
      scriptTypeIsJsonLd,
    );
    for (const script of scripts) {
      counts.blocks_found += 1;
      const text = script.textContent || "";
      if (text.length > MAX_BLOCK_CHARS) {
        counts.blocks_malformed += 1;
        continue;
      }
      let data;
      try {
        data = JSON.parse(text);
      } catch {
        counts.blocks_malformed += 1;
        continue;
      }
      const found = [];
      collectPostings(data, 0, { nodes: MAX_NODES }, found);
      counts.job_postings_found += found.length;
      if (posting) continue;
      for (const node of found) {
        const mapped = mapPosting(document, node);
        if (mapped) {
          posting = mapped;
          break;
        }
      }
    }
  } catch {
    // Untrusted input must never break the capture; report what we have.
  }
  return { posting, counts };
}
