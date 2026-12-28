/** What the recruiter review still asks for, read from its Markdown. */
export interface ReviewRemarks {
  verdict: string | null;
  groups: { title: string; items: string[] }[];
}

// The parts someone can act on before sending. Strengths, scores and gaps in
// fit stay in the full review. Older reviews used the second names.
const PARTS: [title: string, names: string[]][] = [
  ["Before you send it", ["final recommendation"]],
  ["Lines that could be better", ["lines or bullets to improve", "suggested rewrites"]],
  ["Be ready to back this up", ["claims that need stronger evidence"]],
];

const plain = (text: string) => text.replace(/\*\*|`/g, "").trim();
const cells = (line: string) =>
  line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((cell) => plain(cell.replace(/\\\|/g, "|")));

/** The list items, table rows and paragraphs of one part, as sentences. */
function itemsOf(lines: string[]): string[] {
  const items: string[] = [];
  let open = false;
  let rows = 0;
  for (const line of lines) {
    const text = line.trim();
    if (!text) {
      open = false;
    } else if (text.startsWith("|")) {
      open = false;
      if (/^[|\s:-]+$/.test(text)) continue;
      rows += 1;
      if (rows === 1) continue; // the column names
      const [current, issue, rewrite] = cells(text);
      if (!current) continue;
      items.push([`“${current.replace(/^["“]|["”]$/g, "")}”`, issue, rewrite && `Suggested: ${rewrite}`].filter(Boolean).join(" – "));
    } else {
      const bullet = /^(?:[-*]|\d+[.)])\s+(.*)$/.exec(text);
      if (bullet) items.push(plain(bullet[1]));
      else if (open) items[items.length - 1] += ` ${plain(text)}`;
      else items.push(plain(text));
      open = true;
    }
  }
  return items.filter((item) => item && !/^(none|n\/a|nothing)\b[^a-z]*$/i.test(item));
}

export function reviewRemarks(markdown: string | null | undefined): ReviewRemarks {
  const parts = new Map<string, string[]>();
  let current: string[] | null = null;
  for (const line of (markdown ?? "").split(/\r?\n/)) {
    const heading = /^##\s+(.*)$/.exec(line);
    if (heading) parts.set(plain(heading[1]).toLowerCase(), (current = []));
    else current?.push(line);
  }
  const verdict = (parts.get("overall recommendation") ?? []).map(plain).find(Boolean) ?? null;
  const groups = PARTS.map(([title, names]) => ({
    title,
    items: names.flatMap((name) => itemsOf(parts.get(name) ?? [])),
  })).filter((group) => group.items.length > 0);
  return { verdict, groups };
}
