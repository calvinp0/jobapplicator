/**
 * `<input type="datetime-local">` speaks local wall-clock time with no zone;
 * the server stores UTC. These convert at the boundary so a 10:00 interview
 * typed in Haifa is stored as 08:00Z (or 07:00Z in summer) and shows as 10:00
 * again.
 */

const pad = (n: number) => String(n).padStart(2, "0");

/** A stored UTC instant as the value a datetime-local input shows. */
export function toLocalInputValue(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}`
  );
}

/** A datetime-local value (local time) as a UTC ISO string, or null. */
export function fromLocalInputValue(value: string): string | null {
  if (!value.trim()) return null;
  const d = new Date(value); // no zone in the string: parsed as local time
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

/** "Tue 23 Dec, 10:00" in the reader's locale and zone. */
export function formatWhen(iso: string | null): string {
  if (!iso) return "No date yet";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "No date yet";
  return d.toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** A date-only value ("2030-01-10") shown without shifting a day. */
export function formatDay(day: string | null): string {
  if (!day) return "";
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}
