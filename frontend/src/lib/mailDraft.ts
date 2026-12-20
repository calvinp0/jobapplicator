/**
 * A mailto: link that opens the user's own mail app with a draft filled in.
 * The app never sends mail (ADR-003): the user reads the draft there, adds the
 * recipient and the attachments, and presses send themselves.
 */

/** Some mail handlers (Outlook on Windows among them) cut a mailto: link near 2000 characters. */
export const MAILTO_SAFE_LENGTH = 1900;

export function mailtoHref(subject: string, body: string): string {
  // RFC 6068: a line break in a mailto: body is a percent-encoded CRLF.
  const crlf = (text: string) => text.replace(/\r?\n/g, "\r\n");
  const params = [
    subject.trim() ? `subject=${encodeURIComponent(subject.trim())}` : "",
    body.trim() ? `body=${encodeURIComponent(crlf(body))}` : "",
  ].filter(Boolean);
  return params.length ? `mailto:?${params.join("&")}` : "mailto:";
}
