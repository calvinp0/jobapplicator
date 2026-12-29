import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { countriesOf } from "./countries";
import { kmBetween, useHomeTown } from "./distance";
import { levelOf, workTypesOf } from "./workTypes";

export type ListSort = "newest" | "fit" | "fit-asc" | "near";

const LIST_SORTS: { id: ListSort; label: string }[] = [
  { id: "newest", label: "Newest" },
  { id: "fit", label: "Best fit" },
  { id: "fit-asc", label: "Lowest fit" },
];
const WITH_NEAREST: typeof LIST_SORTS = [...LIST_SORTS, { id: "near", label: "Nearest" }];

/**
 * Rows by score, or by km for "near"; the ones without either come last
 * whichever way the list runs.
 */
export function sortByScore<T>(
  rows: T[],
  scoreOf: (row: T) => number | null | undefined,
  sort: ListSort,
): T[] {
  if (sort === "newest") return rows;
  const way = sort === "fit" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = scoreOf(a) ?? null;
    const y = scoreOf(b) ?? null;
    if (x === null || y === null) return Number(x === null) - Number(y === null);
    return way * (x - y);
  });
}

interface Placed {
  title?: string | null;
  company?: string | null;
  location?: string | null;
}

export type FilterKey = "type" | "level" | "company" | "country";
const KEYS: FilterKey[] = ["type", "level", "company", "country"];

export interface FilterOption {
  /** What the address holds: a company is compared without its capitals. */
  value: string;
  label: string;
  count: number;
}

const NO_COMPANY = "Company not given";
const companyOf = (row: Placed) => row.company?.trim() || NO_COMPANY;
const valueOf = (label: string) => label.toLowerCase();

// From a job's title, or its place, to what it is filed under. The same few
// texts come back at every keystroke, so each is worked out once.
function remembered(work: (text: string) => string[]) {
  const known = new Map<string, string[]>();
  return (text: string | null | undefined): string[] => {
    const key = text ?? "";
    let labels = known.get(key);
    if (!labels) known.set(key, (labels = work(key)));
    return labels;
  };
}
const typesOf = remembered(workTypesOf);
const levelsOf = remembered((title) => [levelOf(title)]);
const placesOf = remembered(countriesOf);

const LABELS: Record<FilterKey, (row: Placed) => string[]> = {
  type: (row) => typesOf(row.title),
  level: (row) => levelsOf(row.title),
  company: (row) => [companyOf(row)],
  country: (row) => placesOf(row.location),
};

/** The choices for one filter, counted among the rows the others keep. */
function optionsFor(rows: Placed[], key: FilterKey, chosen: string[]): FilterOption[] {
  const found = new Map<string, FilterOption>();
  for (const row of rows) {
    for (const label of LABELS[key](row)) {
      const value = valueOf(label);
      const option = found.get(value) ?? { value, label, count: 0 };
      option.count += 1;
      found.set(value, option);
    }
  }
  // A choice with no rows left stays, so that it can be taken off.
  for (const value of chosen) if (!found.has(value)) found.set(value, { value, label: value, count: 0 });
  return [...found.values()].sort((a, b) =>
    key === "company" ? a.label.localeCompare(b.label) : b.count - a.count || a.label.localeCompare(b.label),
  );
}

export interface ListFilters {
  sort: ListSort;
  setSort: (next: ListSort) => void;
  /** "Nearest" is offered once the user has given their town. */
  sorts: typeof LIST_SORTS;
  /** Only postings this near; null for any distance. */
  maxKm: number | null;
  setMaxKm: (next: number | null) => void;
  chosen: Record<FilterKey, string[]>;
  options: Record<FilterKey, FilterOption[]>;
  active: boolean;
  keep: (row: Placed) => boolean;
  add: (key: FilterKey, value: string) => void;
  remove: (key: FilterKey, value: string) => void;
  clear: () => void;
}

/**
 * Order and filters for a list of postings, kept in the address so that Back
 * and a reload keep them. Several choices in one filter widen the list, and
 * each further filter narrows it.
 */
export function useListFilters(rows: Placed[]): ListFilters {
  const [params, setParams] = useSearchParams();
  const asked = params.get("sort");
  const home = useHomeTown();
  const sort: ListSort = asked === "fit" || asked === "fit-asc" || (asked === "near" && home) ? asked : "newest";
  const maxKm = (home && Number(params.get("km"))) || null;
  const picked = JSON.stringify(KEYS.map((key) => params.getAll(key)));
  const chosen = useMemo(() => {
    const lists = JSON.parse(picked) as string[][];
    return Object.fromEntries(KEYS.map((key, i) => [key, lists[i]])) as Record<FilterKey, string[]>;
  }, [picked]);

  const change = useCallback(
    (edit: (out: URLSearchParams) => void) =>
      setParams(
        (prev) => {
          const out = new URLSearchParams(prev);
          edit(out);
          return out;
        },
        { replace: true },
      ),
    [setParams],
  );

  const passes = useCallback(
    (row: Placed, key: FilterKey) =>
      chosen[key].length === 0 || LABELS[key](row).some((label) => chosen[key].includes(valueOf(label))),
    [chosen],
  );
  const near = useCallback(
    (row: Placed) => maxKm === null || (kmBetween(home, row.location) ?? Infinity) <= maxKm,
    [home, maxKm],
  );
  const keep = useCallback(
    (row: Placed) => KEYS.every((key) => passes(row, key)) && near(row),
    [passes, near],
  );

  const options = useMemo(() => {
    const within = rows.filter(near);
    return Object.fromEntries(
      KEYS.map((key) => {
        const others = KEYS.filter((other) => other !== key);
        const left = within.filter((row) => others.every((other) => passes(row, other)));
        return [key, optionsFor(left, key, chosen[key])];
      }),
    ) as Record<FilterKey, FilterOption[]>;
  }, [rows, near, passes, chosen]);

  return {
    sort,
    setSort: (next) => change((out) => (next === "newest" ? out.delete("sort") : out.set("sort", next))),
    sorts: home ? WITH_NEAREST : LIST_SORTS,
    maxKm,
    setMaxKm: (next) => change((out) => (next ? out.set("km", String(next)) : out.delete("km"))),
    chosen,
    options,
    active: KEYS.some((key) => chosen[key].length > 0) || maxKm !== null,
    keep,
    add: (key, value) => change((out) => (out.getAll(key).includes(value) ? undefined : out.append(key, value))),
    remove: (key, value) => 
      change((out) => {
        const rest = out.getAll(key).filter((other) => other !== value);
        out.delete(key);
        for (const other of rest) out.append(key, other);
      }),
    clear: () =>
      change((out) => {
        for (const key of KEYS) out.delete(key);
        out.delete("km");
      }),
  };
}
