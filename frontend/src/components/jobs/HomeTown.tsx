import { useEffect, useId, useState } from "react";
import { TOWN_NAMES, setHomeTown, townNamed, useHomeTown } from "../../lib/distance";
import type { ListFilters } from "../../lib/listFilters";

const LIMITS = [10, 25, 50, 100];

/** The user's town, and how far from it to look once that is known. */
export function HomeTown({ filters }: { filters: ListFilters }) {
  const id = useId();
  const home = useHomeTown();
  const [text, setText] = useState(home ?? "");
  useEffect(() => setText(home ?? ""), [home]);
  const unknown = text.trim() !== "" && townNamed(text) === null;
  const [left, setLeft] = useState(false);

  function change(next: string) {
    setText(next);
    setLeft(false);
    // A full name counts at once, so choosing from the list needs no button.
    if (TOWN_NAMES.includes(next)) setHomeTown(next);
  }

  function finish() {
    setLeft(true);
    const town = townNamed(text);
    if (town || !text.trim()) {
      setHomeTown(town);
      setText(town ?? "");
    }
  }

  return (
    <>
      <label className="list-filter">
        <span>My town</span>
        <input
          type="text"
          list={`${id}-towns`}
          value={text}
          placeholder="For distances"
          autoComplete="off"
          aria-invalid={left && unknown ? "true" : undefined}
          aria-describedby={left && unknown ? `${id}-unknown` : undefined}
          onChange={(event) => change(event.target.value)}
          onBlur={finish}
          onKeyDown={(event) => {
            if (event.key === "Enter") finish();
          }}
        />
        <datalist id={`${id}-towns`}>
          {TOWN_NAMES.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
      </label>
      {left && unknown ? (
        <span id={`${id}-unknown`} role="status" className="muted">
          Town not in the list. Choose a larger one nearby.
        </span>
      ) : null}
      {home ? (
        <label className="list-filter" title="In a straight line. Jobs that name no town are left out.">
          <span>Distance</span>
          <select value={filters.maxKm ?? ""} onChange={(event) => filters.setMaxKm(Number(event.target.value) || null)}>
            <option value="">Any distance</option>
            {LIMITS.map((km) => (
              <option key={km} value={km}>{`Within ${km} km`}</option>
            ))}
          </select>
        </label>
      ) : null}
    </>
  );
}
