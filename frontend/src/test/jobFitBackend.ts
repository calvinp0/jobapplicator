import { vi } from "vitest";

import type { Job } from "../api";

export interface Call {
  method: string;
  path: string;
  search: string;
  body: unknown;
}

export interface Reply {
  status: number;
  body?: unknown;
}

export type Handler = (call: Call) => Reply | Promise<Reply>;

/**
 * In-test fake backend for the jobs endpoints. Requests are routed on method
 * and pathname and recorded. Anything not routed throws, so no test can reach
 * a real host or start a real scoring call.
 */
export function makeJobsBackend(initial: Job[]) {
  const state = { jobs: initial };
  const calls: Call[] = [];
  const overrides: Array<{
    method: string;
    pattern: RegExp;
    handler: Handler;
  }> = [];

  const defaults: Array<{ method: string; pattern: RegExp; handler: Handler }> =
    [
      {
        method: "GET",
        pattern: /^\/jobs$/,
        handler: (call) => {
          const sort = new URLSearchParams(call.search).get("sort");
          const rows = [...state.jobs];
          if (sort === "fit") {
            rows.sort((a, b) => {
              const as = a.fit_score ?? -1;
              const bs = b.fit_score ?? -1;
              return bs - as;
            });
          }
          return { status: 200, body: rows };
        },
      },
      {
        method: "GET",
        pattern: /^\/jobs\/[^/]+$/,
        handler: (call) => {
          const id = call.path.split("/")[2];
          const job = state.jobs.find((j) => j.id === id);
          return job
            ? { status: 200, body: job }
            : { status: 404, body: { detail: "job not found" } };
        },
      },
    ];

  const fetchStub = vi.fn(
    async (input: RequestInfo | URL, initArg?: RequestInit) => {
      const url = new URL(String(input));
      const method = (initArg?.method ?? "GET").toUpperCase();
      const raw = typeof initArg?.body === "string" ? initArg.body : undefined;
      const call: Call = {
        method,
        path: url.pathname,
        search: url.search,
        body: raw === undefined ? undefined : JSON.parse(raw),
      };
      calls.push(call);
      const match = [...overrides, ...defaults].find(
        (r) => r.method === method && r.pattern.test(url.pathname),
      );
      if (!match) {
        throw new Error(`Unexpected request: ${method} ${url.pathname}`);
      }
      const reply = await match.handler(call);
      return new Response(
        reply.status === 204 ? null : JSON.stringify(reply.body ?? null),
        { status: reply.status },
      );
    },
  );

  return {
    state,
    calls,
    fetchStub,
    on(method: string, pattern: RegExp, handler: Handler) {
      overrides.unshift({ method, pattern, handler });
    },
    callsTo(method: string, pattern: RegExp) {
      return calls.filter((c) => c.method === method && pattern.test(c.path));
    },
  };
}

export function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

export const JOBS_LIST = /^\/jobs$/;
export const SCORE_FIT = /^\/jobs\/[^/]+\/score-fit$/;

export const scoringFailed502: Reply = {
  status: 502,
  body: {
    detail: {
      error: "fit_scoring_failed",
      error_kind: "timeout",
      message: "The model took too long to answer.",
    },
  },
};

export const candidateMissing422: Reply = {
  status: 422,
  body: {
    detail: {
      error: "candidate_context_missing",
      message: "Add profile.md to your candidate files before scoring.",
      missing: ["profile.md"],
    },
  },
};
