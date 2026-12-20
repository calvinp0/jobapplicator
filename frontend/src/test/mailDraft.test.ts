import { describe, expect, it } from "vitest";
import { mailtoHref } from "../lib/mailDraft";

describe("mailtoHref", () => {
  it("encodes the subject and turns line breaks into CRLF", () => {
    const href = mailtoHref("ML Engineer & co", "Hello,\n\nMy resume is attached.");
    expect(href).toBe(
      "mailto:?subject=ML%20Engineer%20%26%20co&body=Hello%2C%0D%0A%0D%0AMy%20resume%20is%20attached.",
    );
    const url = new URL(href);
    expect(url.searchParams.get("subject")).toBe("ML Engineer & co");
  });

  it("leaves out empty parts", () => {
    expect(mailtoHref("  ", "Body")).toBe("mailto:?body=Body");
    expect(mailtoHref("", "")).toBe("mailto:");
  });
});
