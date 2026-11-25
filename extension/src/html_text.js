// Pure helpers that turn untrusted markup into plain text.
//
// Markup is always parsed into an inert document created through
// `ownerDocument.implementation.createHTMLDocument`, never into the live page,
// so scripts do not run and resources do not load. Only text is returned.

export const DESCRIPTION_MAX_CHARS = 20000;
export const FIELD_MAX_CHARS = 512;

const ELEMENT_NODE = 1;
const TEXT_NODE = 3;

const DROPPED_TAGS = new Set([
  "SCRIPT",
  "STYLE",
  "NOSCRIPT",
  "TEMPLATE",
  "IFRAME",
  "OBJECT",
  "EMBED",
  "SVG",
  "HEAD",
]);

const BLOCK_TAGS = new Set([
  "ADDRESS",
  "ARTICLE",
  "ASIDE",
  "BLOCKQUOTE",
  "DIV",
  "DL",
  "DT",
  "DD",
  "FIELDSET",
  "FIGURE",
  "FOOTER",
  "FORM",
  "H1",
  "H2",
  "H3",
  "H4",
  "H5",
  "H6",
  "HEADER",
  "HR",
  "LI",
  "MAIN",
  "NAV",
  "OL",
  "P",
  "PRE",
  "SECTION",
  "TABLE",
  "TR",
  "UL",
]);

const MAX_PASSES = 2;

function collect(node, out) {
  if (node.nodeType === TEXT_NODE) {
    out.push(node.nodeValue || "");
    return;
  }
  if (node.nodeType !== ELEMENT_NODE) return;
  const tag = String(node.nodeName || "").toUpperCase();
  if (DROPPED_TAGS.has(tag)) return;
  if (tag === "BR") {
    out.push("\n");
    return;
  }
  const block = BLOCK_TAGS.has(tag);
  if (block) out.push("\n");
  if (tag === "LI") out.push("- ");
  for (let child = node.firstChild; child; child = child.nextSibling) {
    collect(child, out);
  }
  if (block) out.push("\n");
}

function normalize(raw) {
  return raw
    .replace(/[   ]/g, " ")
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.replace(/[ \t\f\v]+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function parsePass(ownerDocument, html) {
  const inert = ownerDocument.implementation.createHTMLDocument("");
  inert.body.innerHTML = html;
  const out = [];
  collect(inert.body, out);
  return { text: normalize(out.join("")), hadElements: inert.body.children.length > 0 };
}

/**
 * Plain text of a live DOM node, with block boundaries as newlines. The node
 * is only read; its text is never re-parsed as markup, so a literal "<svg>"
 * in visible text survives.
 *
 * @param {Node} node
 * @param {{ maxChars?: number }} [options]
 * @returns {string}
 */
export function nodeToText(node, { maxChars = DESCRIPTION_MAX_CHARS } = {}) {
  const out = [];
  collect(node, out);
  const text = normalize(out.join(""));
  return text.length > maxChars ? text.slice(0, maxChars).trim() : text;
}

/**
 * Clean a scalar that is already plain text (DOM textContent, attribute
 * values, document.title): collapse whitespace and cap the length. Nothing is
 * parsed as markup.
 *
 * @param {unknown} value
 * @param {number} [max]
 * @returns {string | null}
 */
export function plainText(value, max = FIELD_MAX_CHARS) {
  if (typeof value !== "string") return null;
  const text = value.replace(/\s+/g, " ").trim();
  if (!text) return null;
  return text.length > max ? text.slice(0, max).trim() : text;
}

/**
 * Convert an HTML string to plain text.
 *
 * If the first pass found no elements at all, the whole input was
 * entity-escaped HTML and is parsed once more. Input that already had markup
 * is parsed once, so an escaped tag name in its text stays literal.
 *
 * @param {Document} ownerDocument any document; used only for its DOM implementation
 * @param {unknown} html
 * @param {{ maxChars?: number }} [options]
 * @returns {string}
 */
export function htmlToText(ownerDocument, html, { maxChars = DESCRIPTION_MAX_CHARS } = {}) {
  if (typeof html !== "string" || html.length === 0) return "";
  let text = html;
  for (let pass = 0; pass < MAX_PASSES; pass++) {
    const result = parsePass(ownerDocument, text);
    text = result.text;
    if (result.hadElements || !text) break;
  }
  return text.length > maxChars ? text.slice(0, maxChars).trim() : text;
}

/**
 * Clean a short scalar field (title, company, location). Only strings and
 * numbers are accepted; anything else yields null.
 *
 * @param {Document} ownerDocument
 * @param {unknown} value
 * @param {number} [max]
 * @returns {string | null}
 */
export function cleanText(ownerDocument, value, max = FIELD_MAX_CHARS) {
  if (typeof value === "number" && Number.isFinite(value)) value = String(value);
  if (typeof value !== "string") return null;
  let text = value;
  if (/[<&]/.test(text)) {
    text = htmlToText(ownerDocument, text, { maxChars: max * 4 });
  }
  text = text.replace(/\s+/g, " ").trim();
  if (!text) return null;
  return text.length > max ? text.slice(0, max).trim() : text;
}
