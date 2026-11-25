import { describe, it, expect } from "vitest";
import { JSDOM } from "jsdom";
import { readJobPostingJsonLd } from "../src/jsonld.js";
import { htmlToText } from "../src/html_text.js";

function docWith(...blocks) {
  const scripts = blocks
    .map((b) => {
      const text = typeof b === "string" ? b : JSON.stringify(b);
      // "</" would end the host <script> element; JSON allows "<\/".
      return `<script type="application/ld+json">${text.replaceAll("</", "<\\/")}</script>`;
    })
    .join("");
  return new JSDOM(`<!doctype html><html><head>${scripts}</head><body><p id="x">hi</p></body></html>`).window.document;
}

const posting = (extra = {}) => ({
  "@context": "https://schema.org",
  "@type": "JobPosting",
  title: "Data Engineer",
  hiringOrganization: { "@type": "Organization", name: "Example Corp" },
  description: "<p>Build pipelines.</p>",
  ...extra,
});

describe("readJobPostingJsonLd", () => {
  it("reads a single object", () => {
    const r = readJobPostingJsonLd(docWith(posting()));
    expect(r.posting.title).toBe("Data Engineer");
    expect(r.posting.company).toBe("Example Corp");
    expect(r.posting.description).toBe("Build pipelines.");
    expect(r.counts).toEqual({ blocks_found: 1, blocks_malformed: 0, job_postings_found: 1 });
  });

  it("finds a posting in a top-level array", () => {
    const r = readJobPostingJsonLd(docWith([{ "@type": "Organization", name: "X" }, posting()]));
    expect(r.posting.title).toBe("Data Engineer");
  });

  it("finds a posting in @graph", () => {
    const r = readJobPostingJsonLd(docWith({ "@graph": [{ "@type": "WebSite" }, posting()] }));
    expect(r.posting.title).toBe("Data Engineer");
  });

  it("accepts @type as an array and prefixed or URL forms", () => {
    expect(readJobPostingJsonLd(docWith(posting({ "@type": ["Thing", "JobPosting"] }))).posting).not.toBeNull();
    expect(readJobPostingJsonLd(docWith(posting({ "@type": "schema:JobPosting" }))).posting).not.toBeNull();
    expect(readJobPostingJsonLd(docWith(posting({ "@type": "https://schema.org/JobPosting" }))).posting).not.toBeNull();
  });

  it("skips a malformed block and still reads a later valid one", () => {
    const r = readJobPostingJsonLd(docWith('{"@type": "JobPosting", "title": ', posting()));
    expect(r.posting.title).toBe("Data Engineer");
    expect(r.counts.blocks_malformed).toBe(1);
    expect(r.counts.blocks_found).toBe(2);
  });

  it("returns no posting for an Organization-only page", () => {
    const r = readJobPostingJsonLd(docWith({ "@type": "Organization", name: "Example Corp" }));
    expect(r.posting).toBeNull();
    expect(r.counts.job_postings_found).toBe(0);
  });

  it("returns no posting when there are no blocks or the JSON is a scalar", () => {
    expect(readJobPostingJsonLd(docWith()).posting).toBeNull();
    expect(readJobPostingJsonLd(docWith("42", "null", '"x"')).posting).toBeNull();
  });

  it("accepts hiringOrganization as a plain string", () => {
    const r = readJobPostingJsonLd(docWith(posting({ hiringOrganization: "Example Corp" })));
    expect(r.posting.company).toBe("Example Corp");
  });

  it("joins and de-duplicates a jobLocation array", () => {
    const place = (city) => ({ address: { addressLocality: city, addressRegion: "ON", addressCountry: "CA" } });
    const r = readJobPostingJsonLd(docWith(posting({ jobLocation: [place("Ottawa"), place("Toronto"), place("Ottawa")] })));
    expect(r.posting.location).toBe("Ottawa, ON, CA; Toronto, ON, CA");
  });

  it("reads country given as an object and an address given as a string", () => {
    const a = readJobPostingJsonLd(docWith(posting({ jobLocation: { address: { addressLocality: "Halifax", addressCountry: { name: "CA" } } } })));
    expect(a.posting.location).toBe("Halifax, CA");
    const b = readJobPostingJsonLd(docWith(posting({ jobLocation: { address: "Calgary, AB" } })));
    expect(b.posting.location).toBe("Calgary, AB");
  });

  it("maps TELECOMMUTE without an address to Remote", () => {
    const r = readJobPostingJsonLd(docWith(posting({ jobLocationType: "TELECOMMUTE" })));
    expect(r.posting.location).toBe("Remote");
  });

  it("reads identifier as PropertyValue, string or number", () => {
    expect(readJobPostingJsonLd(docWith(posting({ identifier: { "@type": "PropertyValue", value: "A-1" } }))).posting.identifier).toBe("A-1");
    expect(readJobPostingJsonLd(docWith(posting({ identifier: "B-2" }))).posting.identifier).toBe("B-2");
    expect(readJobPostingJsonLd(docWith(posting({ identifier: 33 }))).posting.identifier).toBe("33");
  });

  it("ignores non-string titles and falls to the next posting", () => {
    const r = readJobPostingJsonLd(docWith(posting({ title: { evil: true } }), posting({ title: "Second" })));
    expect(r.posting.title).toBe("Second");
    expect(r.counts.job_postings_found).toBe(2);
  });

  it("caps title at 512 characters", () => {
    const r = readJobPostingJsonLd(docWith(posting({ title: "T".repeat(2000) })));
    expect(r.posting.title.length).toBe(512);
  });

  it("caps description at 20000 characters", () => {
    const r = readJobPostingJsonLd(docWith(posting({ description: "word ".repeat(10000) })));
    expect(r.posting.description.length).toBeLessThanOrEqual(20000);
    expect(r.posting.description.length).toBeGreaterThan(1000);
  });

  it("converts HTML descriptions to text without scripts or markup", () => {
    const html =
      "<p>First para</p><ul><li>One</li><li>Two</li></ul><script>alert(1)</script><style>p{}</style><img src=x onerror=alert(2)>";
    const doc = docWith(posting({ description: html }));
    const before = doc.body.innerHTML;
    const r = readJobPostingJsonLd(doc);
    expect(r.posting.description).not.toContain("<");
    expect(r.posting.description).not.toContain("alert");
    expect(r.posting.description).toMatch(/First para\n+.*One\n.*Two/s);
    expect(doc.body.innerHTML).toBe(before);
  });

  it("decodes entity-escaped HTML", () => {
    const r = readJobPostingJsonLd(docWith(posting({ description: "&lt;p&gt;Hello&lt;/p&gt;&lt;p&gt;World &amp;amp; co&lt;/p&gt;" })));
    expect(r.posting.description).not.toContain("<");
    expect(r.posting.description).toContain("Hello");
    expect(r.posting.description).toContain("World");
  });

  it("finds a posting nested as the mainEntity of a WebPage", () => {
    const r = readJobPostingJsonLd(
      docWith({ "@type": "WebPage", mainEntity: posting({ title: "Nested Role" }) }),
    );
    expect(r.posting.title).toBe("Nested Role");
    expect(r.counts.job_postings_found).toBe(1);
  });

  it("finds a posting in a mainEntity array", () => {
    const r = readJobPostingJsonLd(
      docWith({
        "@type": "ItemPage",
        mainEntity: [{ "@type": "Organization", name: "X" }, posting({ title: "Array Role" })],
      }),
    );
    expect(r.posting.title).toBe("Array Role");
  });

  it("keeps text after an escaped literal tag name in a description", () => {
    const r = readJobPostingJsonLd(
      docWith(posting({ description: "<p>Use the &lt;template&gt; tag daily.</p><p>Then ship.</p>" })),
    );
    expect(r.posting.description).toBe("Use the <template> tag daily.\n\nThen ship.");
  });

  it("keeps text after an escaped tag name in a markup-free description", () => {
    const r = readJobPostingJsonLd(
      docWith(posting({ description: "Experience with &lt;svg&gt; required. More text." })),
    );
    expect(r.posting.description).toBe("Experience with <svg> required. More text.");
    const r2 = readJobPostingJsonLd(
      docWith(posting({ description: "You know the &lt;svg&gt; element well. Then ship." })),
    );
    expect(r2.posting.description).toBe("You know the <svg> element well. Then ship.");
  });

  it("keeps an escaped or raw tag name in a title whole", () => {
    expect(readJobPostingJsonLd(docWith(posting({ title: "Web Engineer (&lt;svg&gt; / D3)" }))).posting.title).toBe(
      "Web Engineer (<svg> / D3)",
    );
    expect(readJobPostingJsonLd(docWith(posting({ title: "Frontend Engineer (<svg> / WebGL)" }))).posting.title).toBe(
      "Frontend Engineer (<svg> / WebGL)",
    );
    expect(readJobPostingJsonLd(docWith(posting({ title: "Frontend (&lt;script&gt; / Canvas)" }))).posting.title).toBe(
      "Frontend (<script> / Canvas)",
    );
  });

  it("decodes entities in short fields", () => {
    const r = readJobPostingJsonLd(
      docWith(posting({ hiringOrganization: { "@type": "Organization", name: "R&amp;D Example Corp" } })),
    );
    expect(r.posting.company).toBe("R&D Example Corp");
  });

  it("does not throw on deeply nested @graph", () => {
    let node = posting();
    for (let i = 0; i < 50; i++) node = { "@graph": [node] };
    expect(() => readJobPostingJsonLd(docWith(node))).not.toThrow();
  });
});

describe("htmlToText", () => {
  it("never touches the live document", () => {
    const doc = new JSDOM("<body><b>x</b></body>").window.document;
    const before = doc.documentElement.outerHTML;
    htmlToText(doc, "<p>a</p><script>1</script><br>b");
    expect(doc.documentElement.outerHTML).toBe(before);
  });

  it("keeps line breaks for blocks and br, collapses NBSP", () => {
    const doc = new JSDOM("<body></body>").window.document;
    expect(htmlToText(doc, "<p>a&nbsp;&nbsp;b</p><p>c<br>d</p>")).toBe("a b\n\nc\nd");
  });
});
