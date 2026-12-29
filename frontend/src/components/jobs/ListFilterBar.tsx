import type { FilterKey, ListFilters } from "../../lib/listFilters";
import { Button } from "../ui";
import { HomeTown } from "./HomeTown";

const FILTERS: { key: FilterKey; label: string; none: string; more: string }[] = [
  { key: "type", label: "Work", none: "All kinds of work", more: "Add a kind…" },
  { key: "level", label: "Level", none: "All levels", more: "Add a level…" },
  { key: "company", label: "Company", none: "All companies", more: "Add a company…" },
  { key: "country", label: "Country", none: "All countries", more: "Add a country…" },
];

/** Work, level, company, country and distance pickers; what is chosen shows as buttons that remove it. */
export function ListFilterBar({ filters, shown, total }: { filters: ListFilters; shown: number; total: number }) {
  return (
    <div className="list-filters" role="group" aria-label="Filter the list">
      {FILTERS.map(({ key, label, none, more }) => {
        const chosen = filters.chosen[key];
        return (
          <label key={key} className="list-filter">
            <span>{label}</span>
            <select value="" onChange={(event) => filters.add(key, event.target.value)}>
              <option value="">{chosen.length ? more : none}</option>
              {filters.options[key]
                .filter((option) => !chosen.includes(option.value))
                .map((option) => (
                  <option key={option.value} value={option.value}>
                    {`${option.label} (${option.count})`}
                  </option>
                ))}
            </select>
          </label>
        );
      })}
      <HomeTown filters={filters} />
      {filters.active ? (
        <div className="list-filter-chosen">
          {FILTERS.flatMap(({ key }) =>
            filters.chosen[key].map((value) => {
              const label = filters.options[key].find((option) => option.value === value)?.label ?? value;
              return (
                <button
                  key={`${key}:${value}`}
                  type="button"
                  className="ui-filter-chip ui-filter-chip-active"
                  aria-label={`Remove filter ${label}`}
                  onClick={() => filters.remove(key, value)}
                >
                  <span>{label}</span>
                  <span aria-hidden="true">×</span>
                </button>
              );
            }),
          )}
          <Button size="sm" variant="ghost" onClick={filters.clear}>
            Clear filters
          </Button>
          <span className="muted">{`${shown} of ${total}`}</span>
        </div>
      ) : null}
    </div>
  );
}
