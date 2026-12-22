import type { ApplyKit, WorkBox } from "../../api/applyKit";

export interface CopyItem {
  label: string;
  value: string;
  long?: boolean;
}

export interface CopyGroup {
  title: string;
  items: CopyItem[];
}

const text = (value: unknown): string =>
  typeof value === "string" || typeof value === "number"
    ? String(value).trim()
    : Array.isArray(value)
      ? value.map(text).filter(Boolean).join(", ")
      : "";

const words = (key: string) => {
  const plain = key.replace(/_/g, " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
};

const keep = (items: CopyItem[]) => items.filter((item) => item.value);

/** Contact details in the order forms ask for them, then anything else the profile holds. */
export function contactItems(kit: ApplyKit): CopyItem[] {
  const p = kit.personal;
  const first = text(p.first_name);
  const last = text(p.last_name);
  const phone = text(p.phone);
  const known = ["first_name", "last_name", "email", "phone", "phone_country_code"];
  // Answers the extension picks from a form's own lists; nobody pastes these.
  const skipped = ["phone_type", "previous_worker", "source"];
  const links = Object.entries(kit.links).flatMap(([key, value]) =>
    (Array.isArray(value) ? value : [value]).map((v) => ({
      label: key === "linkedin" ? "LinkedIn" : key === "github" ? "GitHub" : words(key).replace(/s$/, ""),
      value: text(v),
    })),
  );
  return keep([
    { label: "First name", value: first },
    { label: "Last name", value: last },
    { label: "Full name", value: first && last ? `${first} ${last}` : "" },
    { label: "Email", value: text(p.email) },
    { label: "Phone", value: phone },
    {
      label: "Phone with country code",
      value: phone && text(p.phone_country_code) ? `${text(p.phone_country_code)} ${phone.replace(/^0/, "")}` : "",
    },
    ...Object.entries(p)
      .filter(([key]) => !known.includes(key) && !skipped.includes(key))
      .map(([key, value]) => ({ label: words(key), value: text(value) })),
    ...links,
  ]);
}

const month = (year: number | null, m: number | null) =>
  year === null ? "" : m === null ? String(year) : `${String(m).padStart(2, "0")}/${year}`;

export const workDates = (box: WorkBox) =>
  [month(box.from_year, box.from_month), box.current ? "now" : month(box.to_year, box.to_month)]
    .filter(Boolean)
    .join(" to ");

export function historyGroups(kit: ApplyKit): CopyGroup[] {
  const work = kit.work_experience.map((box) => ({
    title: `${box.job_title}, ${box.company}`,
    items: keep([
      { label: "Job title", value: box.job_title },
      { label: "Company", value: box.company },
      { label: "Location", value: box.location },
      { label: "Dates", value: workDates(box) },
      { label: "Description", value: box.description, long: true },
    ]),
  }));
  const education = kit.education.map((row) => ({
    title: [text(row.degree), text(row.field_of_study)].filter(Boolean).join(", ") || text(row.school),
    items: keep(Object.entries(row).map(([key, value]) => ({ label: words(key), value: text(value) }))),
  }));
  const skills = text(kit.skills);
  return [
    ...work,
    ...education,
    ...(skills ? [{ title: "Skills", items: [{ label: "Skills", value: skills, long: true }] }] : []),
  ].filter((group) => group.items.length > 0);
}
