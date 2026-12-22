import "@testing-library/jest-dom/vitest";

// Node 22+ exposes its own `localStorage` global, which shadows jsdom's and is
// unusable without --localstorage-file. Give tests a plain in-memory Storage.
if (typeof window !== "undefined") {
  let usable = false;
  try {
    usable = typeof window.localStorage?.getItem === "function";
  } catch {
    usable = false;
  }
  if (!usable) {
    const data = new Map<string, string>();
    const storage: Storage = {
      get length() {
        return data.size;
      },
      clear: () => data.clear(),
      getItem: (key) => (data.has(key) ? data.get(key)! : null),
      key: (index) => Array.from(data.keys())[index] ?? null,
      removeItem: (key) => {
        data.delete(key);
      },
      setItem: (key, value) => {
        data.set(key, String(value));
      },
    };
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: storage,
    });
  }
}

// jsdom has no page to scroll.
if (typeof window !== "undefined") window.scrollTo = () => {};
