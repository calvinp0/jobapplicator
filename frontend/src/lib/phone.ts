import { useSyncExternalStore } from "react";

/** The one phone breakpoint; phone.css uses the same width. */
export const PHONE_QUERY = "(max-width: 640px)";

function phoneMedia(): MediaQueryList | null {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(PHONE_QUERY)
    : null;
}

function subscribe(onChange: () => void): () => void {
  const media = phoneMedia();
  media?.addEventListener?.("change", onChange);
  return () => media?.removeEventListener?.("change", onChange);
}

/**
 * Whether the page is phone-sized. Only for screens that need different
 * controls on a phone (one panel at a time); plain layout belongs in
 * phone.css.
 */
export function usePhone(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => phoneMedia()?.matches ?? false,
    () => false,
  );
}
