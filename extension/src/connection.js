// Where the app is, and the key that opens it. `scripts/build.mjs` fills these
// in from `local.json`, a file git ignores. Without that file the app is on
// this computer and needs no key.
//
// The names are replaced one by one, so a script that runs in a web page
// carries only what it imports: never the key (the build checks).

/* global __APP_ORIGIN__, __ACCESS_CLIENT_ID__, __ACCESS_CLIENT_SECRET__ */
const LOCAL_SITE = "http://localhost:5173";
const LOCAL_BACKEND = "http://localhost:8000";

/** The app's public address (`https://jobs.example.com`), or "". */
export const APP_ORIGIN = typeof __APP_ORIGIN__ === "string" ? __APP_ORIGIN__ : "";
export const ACCESS_CLIENT_ID = typeof __ACCESS_CLIENT_ID__ === "string" ? __ACCESS_CLIENT_ID__ : "";
export const ACCESS_CLIENT_SECRET = typeof __ACCESS_CLIENT_SECRET__ === "string" ? __ACCESS_CLIENT_SECRET__ : "";

/** Pages of the app. */
export const DEFAULT_FRONTEND_BASE = APP_ORIGIN || LOCAL_SITE;
/** Its API: under /api at a public address, on its own port locally. */
export const DEFAULT_BACKEND_BASE_URL = APP_ORIGIN ? `${APP_ORIGIN}/api` : LOCAL_BACKEND;
