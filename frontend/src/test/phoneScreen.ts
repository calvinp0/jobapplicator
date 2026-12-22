import { PHONE_QUERY } from "../lib/phone";

/** Make the page phone-sized for a test; returns the way back. */
export function onPhone(): () => void {
  const before = window.matchMedia;
  window.matchMedia = ((query: string) => ({
    matches: query === PHONE_QUERY,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
  return () => {
    window.matchMedia = before;
  };
}
