import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetRunState } from "../components/discover/runStore";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import type { DiscoveryFilters, DiscoverySource } from "../api";
import { DiscoverPage } from "../pages/DiscoverPage";

// ---------------------------------------------------------------------------
// In-test fake backend. Every request is routed on method + pathname and
// recorded. Anything that is not routed throws, so no test can reach a real
// host (and in particular can never start a real discovery run).
// ---------------------------------------------------------------------------

interface Call {
  method: string;
  path: string;
  body: unknown;
}

interface Reply {
  status: number;
  body?: unknown;
}

type Handler = (call: Call) => Reply | Promise<Reply>;

function source(over: Partial<DiscoverySource> = {}): DiscoverySource {
  return {
    id: "src-1",
    provider: "greenhouse",
    board_token: "example-co",
    company_name: "Example Corp",
    enabled: true,
    last_polled_at: null,
    last_error: null,
    created_at: "2025-01-01T00:00:00Z",
    updated_at: "2025-01-01T00:00:00Z",
    api_token_masked: null,
    ...over,
  };
}

function capture(over: Record<string, unknown> = {}) {
  return {
    id: "cap-1",
    source_platform: "greenhouse",
    capture_method: "ats_board_poll",
    external_url: "https://example.com/jobs/1",
    source_url: "https://example.com/jobs/1",
    canonical_url: "https://example.com/jobs/1",
    external_job_id: "1",
    company: "Example Corp",
    title: "Senior Engineer",
    location: "Boston, MA",
    description_text: "Build things.",
    application_method: "external",
    raw_text: null,
    captured_at: "2025-03-01T10:00:00Z",
    user_confirmed: false,
    dismissed_at: null as string | null,
    created_at: "2025-03-01T10:00:00Z",
    job_id: null,
    ...over,
  };
}

// An invented token.
const COMEET_TOKEN = "ABCDEF0123456789ABCDEF0123456789ABCDE";

const DEFAULT_FILTERS: DiscoveryFilters = {
  include_keywords: [],
  exclude_keywords: [],
  locations: [],
  remote_ok: true,
  max_new_per_run: 50,
};

function emptyRun(over: Record<string, unknown> = {}) {
  return {
    id: "run-1",
    trigger: "manual",
    status: "completed",
    started_at: "2025-03-01T10:00:00Z",
    finished_at: "2025-03-01T10:00:05Z",
    source_results: [],
    totals: {
      fetched: 0,
      filtered_out: 0,
      duplicate: 0,
      created: 0,
      over_limit: 0,
      sources: 0,
      errors: 0,
    },
    ...over,
  };
}

function makeBackend(
  init: {
    sources?: DiscoverySource[];
    filters?: DiscoveryFilters;
    captures?: ReturnType<typeof capture>[];
    runs?: ReturnType<typeof emptyRun>[];
  } = {},
) {
  const state = {
    sources: init.sources ?? [],
    filters: init.filters ?? { ...DEFAULT_FILTERS },
    captures: init.captures ?? [],
    runs: init.runs ?? [],
  };
  const calls: Call[] = [];
  const overrides: Array<{ method: string; pattern: RegExp; handler: Handler }> =
    [];

  const defaults: Array<{ method: string; pattern: RegExp; handler: Handler }> = [
    { method: "GET", pattern: /^\/discovery\/unwatched-companies$/, handler: () => ({ status: 200, body: [] }) },
    // Gmail was never set up, unless a test says otherwise.
    {
      method: "POST",
      pattern: /^\/discovery\/alerts\/check$/,
      handler: () => ({ status: 409, body: { detail: { message: "Not configured", missing: ["x"] } } }),
    },
    {
      method: "GET",
      pattern: /^\/discovery\/sources$/,
      handler: () => ({ status: 200, body: state.sources }),
    },
    {
      method: "POST",
      pattern: /^\/discovery\/sources$/,
      handler: (call) => {
        const body = call.body as {
          board_url?: string;
          provider?: DiscoverySource["provider"];
          board_token?: string;
          api_token?: string;
          company_name?: string;
        };
        const token =
          body.board_token ??
          body.board_url?.split("/").filter(Boolean).pop() ??
          "x";
        const created = source({
          id: `src-${state.sources.length + 1}`,
          provider: body.provider ?? "greenhouse",
          board_token: token,
          company_name: body.company_name ?? token,
          api_token_masked: body.api_token ? `…${body.api_token.slice(-4)}` : null,
        });
        state.sources = [...state.sources, created];
        return { status: 201, body: created };
      },
    },
    {
      method: "PATCH",
      pattern: /^\/discovery\/sources\/[^/]+$/,
      handler: (call) => {
        const id = call.path.split("/").pop();
        const patch = call.body as Partial<DiscoverySource>;
        state.sources = state.sources.map((s) =>
          s.id === id ? { ...s, ...patch } : s,
        );
        return { status: 200, body: state.sources.find((s) => s.id === id) };
      },
    },
    {
      method: "DELETE",
      pattern: /^\/discovery\/sources\/[^/]+$/,
      handler: (call) => {
        const id = call.path.split("/").pop();
        state.sources = state.sources.filter((s) => s.id !== id);
        return { status: 204 };
      },
    },
    {
      method: "GET",
      pattern: /^\/discovery\/filters$/,
      handler: () => ({ status: 200, body: state.filters }),
    },
    {
      method: "PUT",
      pattern: /^\/discovery\/filters$/,
      handler: (call) => {
        state.filters = call.body as DiscoveryFilters;
        return { status: 200, body: state.filters };
      },
    },
    {
      method: "POST",
      pattern: /^\/discovery\/run$/,
      handler: () => ({ status: 201, body: emptyRun() }),
    },
    {
      method: "POST",
      pattern: /^\/discovery\/alerts\/check$/,
      handler: () => ({
        status: 201,
        body: emptyRun({ trigger: "alert_check" }),
      }),
    },
    {
      method: "GET",
      pattern: /^\/discovery\/runs$/,
      handler: () => ({ status: 200, body: state.runs }),
    },
    {
      method: "GET",
      pattern: /^\/captures$/,
      handler: () => ({ status: 200, body: state.captures }),
    },
    {
      method: "POST",
      pattern: /^\/captures\/[^/]+\/confirm$/,
      handler: (call) => {
        const id = call.path.split("/")[2];
        state.captures = state.captures.map((c) =>
          c.id === id ? { ...c, user_confirmed: true } : c,
        );
        return { status: 201, body: { id: `job-for-${id}`, title: "Job" } };
      },
    },
    {
      method: "POST",
      pattern: /^\/captures\/[^/]+\/dismiss$/,
      handler: (call) => {
        const id = call.path.split("/")[2];
        state.captures = state.captures.map((c) =>
          c.id === id ? { ...c, dismissed_at: "2025-03-02T00:00:00Z" } : c,
        );
        return { status: 200, body: state.captures.find((c) => c.id === id) };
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

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

// The tab a test's page opens on; a describe block sets it for its tests.
let startPath = "/discover";

function setup(
  init?: Parameters<typeof makeBackend>[0],
  configure?: (backend: ReturnType<typeof makeBackend>) => void,
) {
  const backend = makeBackend(init);
  configure?.(backend);
  vi.stubGlobal("fetch", backend.fetchStub);
  const user = userEvent.setup();
  const view = render(
    <MemoryRouter initialEntries={[startPath]}>
      <Routes>
        <Route path="/discover" element={<DiscoverPage />} />
        <Route
          path="/captures/:captureId"
          element={<div data-testid="capture-detail">capture detail</div>}
        />
        <Route
          path="/jobs/:jobId"
          element={<div data-testid="job-landing">job page</div>}
        />
      </Routes>
    </MemoryRouter>,
  );
  return { backend, user, ...view };
}

async function ready() {
  await screen.findByRole("heading", { level: 2, name: "Discover" });
  // Wait for the three initial loads to settle.
  await waitFor(() =>
    expect(screen.queryAllByText(/loading/i)).toHaveLength(0),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  resetRunState();
  startPath = "/discover";
});

/** Opens the page on one tab for every test in the describe block. */
function onTab(tab: "boards" | "filters" | "history") {
  beforeEach(() => {
    startPath = `/discover?tab=${tab}`;
  });
}

async function openTab(user: ReturnType<typeof userEvent.setup>, name: RegExp) {
  await user.click(screen.getByRole("tab", { name }));
}

beforeEach(() => {
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------

describe("DiscoverPage structure", () => {
  it("has a page heading, the run bar on top and one tab per view", async () => {
    const { user } = setup({ sources: [source()] });
    await ready();

    const run = screen.getByRole("region", { name: "Find new jobs" });
    expect(within(run).getByRole("heading", { level: 3, name: "Find new jobs" })).toBeInTheDocument();
    expect(within(run).getByText(/reads all 1 board you have switched on/i)).toBeInTheDocument();

    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["To review0", "Boards1", "Referrals", "Introductions", "Filters", "Run history"]);
    expect(screen.getByRole("tab", { name: /to review/i })).toHaveAttribute("aria-selected", "true");

    for (const [tab, region] of [
      [/to review/i, "Jobs to review"],
      [/boards/i, "Watched boards"],
      [/filters/i, "Filters"],
    ] as const) {
      await openTab(user, tab);
      const panel = screen.getByRole("tabpanel");
      expect(within(panel).getByRole("region", { name: region })).toBeInTheDocument();
      expect(within(panel).getByRole("heading", { level: 3, name: region })).toBeInTheDocument();
      for (const el of [
        ...within(panel).queryAllByRole("textbox"),
        ...within(panel).queryAllByRole("checkbox"),
      ]) {
        expect(el).toHaveAccessibleName();
      }
    }
    expect(screen.getByLabelText("Include keywords")).toBeInTheDocument();
    expect(screen.getByLabelText("Exclude keywords")).toBeInTheDocument();
    expect(screen.getByLabelText("Locations")).toBeInTheDocument();
    await openTab(user, /boards/i);
    expect(screen.getByLabelText("Board URL")).toBeInTheDocument();
    expect(screen.getByLabelText(/company name/i)).toBeInTheDocument();
  });

  it("moves between tabs with the arrow keys", async () => {
    const { user } = setup({ sources: [source()] });
    await ready();
    screen.getByRole("tab", { name: /to review/i }).focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /boards/i })).toHaveFocus();
    expect(screen.getByRole("tab", { name: /boards/i })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", { name: /run history/i })).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /to review/i })).toHaveFocus();
  });
});

describe("empty states", () => {
  it("tells the user to add a company board first in every view", async () => {
    const { user } = setup();
    await ready();

    const run = screen.getByRole("region", { name: "Find new jobs" });
    const button = within(run).getByRole("button", { name: /find new jobs/i });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(within(run).getByText(/add a company board first/i)).toBeInTheDocument();

    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(within(inbox).getByText(/nothing to review yet/i)).toBeInTheDocument();
    expect(within(inbox).getByText(/add a company board/i)).toBeInTheDocument();

    await openTab(user, /boards/i);
    const watch = screen.getByRole("region", { name: "Watched boards" });
    expect(within(watch).getByText(/no company boards yet/i)).toBeInTheDocument();
    expect(within(watch).getByText(/add a company board/i)).toBeInTheDocument();
  });

  it("does not post a run from the unavailable button", async () => {
    const { backend, user } = setup();
    await ready();
    await user.click(screen.getByRole("button", { name: /find new jobs/i }));
    expect(backend.callsTo("POST", /\/discovery\/run$/)).toHaveLength(0);
  });

  it("explains when every board is paused", async () => {
    setup({ sources: [source({ enabled: false })] });
    await ready();
    const run = screen.getByRole("region", { name: "Find new jobs" });
    expect(within(run).getByText(/all boards are paused/i)).toBeInTheDocument();
    expect(
      within(run).getByRole("button", { name: /find new jobs/i }),
    ).toHaveAttribute("aria-disabled", "true");
  });

  it("shows the checked-for-jobs copy in the inbox once boards exist", async () => {
    setup({ sources: [source()] });
    await ready();
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(within(inbox).getByText(/no new jobs to review/i)).toBeInTheDocument();
  });
});

describe("watchlist", () => {
  onTab("boards");

  it("shows each board with its last check, error and paused state as text", async () => {
    setup({
      sources: [
        source({ last_polled_at: "2025-03-01T10:00:00Z" }),
        source({
          id: "src-2",
          board_token: "example-labs",
          company_name: "Example Labs",
          provider: "lever",
          enabled: false,
          last_error: "Board not found",
        }),
      ],
    });
    await ready();
    const watch = screen.getByRole("region", { name: "Watched boards" });
    expect(within(watch).getByText(/last checked/i)).toBeInTheDocument();
    expect(within(watch).getByText(/not checked yet/i)).toBeInTheDocument();
    expect(within(watch).getByText("Board not found")).toBeInTheDocument();
    expect(within(watch).getByText("Paused")).toBeInTheDocument();
    expect(within(watch).getByText(/lever · example-labs/i)).toBeInTheDocument();
  });

  it("adds a board from a pasted URL and announces it", async () => {
    const { backend, user } = setup();
    await ready();

    await user.type(
      screen.getByLabelText("Board URL"),
      "https://boards.greenhouse.io/example-co",
    );
    await user.click(screen.getByRole("button", { name: "Add board" }));

    await screen.findByRole("checkbox", { name: /include example-co in runs/i });
    const posts = backend.callsTo("POST", /\/discovery\/sources$/);
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({
      board_url: "https://boards.greenhouse.io/example-co",
    });
    expect(screen.getByLabelText("Board URL")).toHaveValue("");
    expect(screen.getByText("Added example-co.")).toBeInTheDocument();
  });

  it("sends the company name only when one is typed", async () => {
    const { backend, user } = setup();
    await ready();
    await user.type(
      screen.getByLabelText("Board URL"),
      "https://boards.greenhouse.io/example-co",
    );
    await user.type(screen.getByLabelText(/company name/i), "Example Corp");
    await user.click(screen.getByRole("button", { name: "Add board" }));
    await screen.findByRole("checkbox", { name: /include example corp in runs/i });
    expect(backend.callsTo("POST", /\/discovery\/sources$/)[0].body).toEqual({
      board_url: "https://boards.greenhouse.io/example-co",
      company_name: "Example Corp",
    });
  });

  it("shows a Comeet board with its masked token and never the full one", async () => {
    setup({
      sources: [
        source({
          provider: "comeet",
          board_token: "ZZ.001",
          api_token_masked: "…BCDE",
        }),
      ],
    });
    await ready();
    const watch = screen.getByRole("region", { name: "Watched boards" });
    expect(within(watch).getByText("Comeet · ZZ.001 · token …BCDE")).toBeInTheDocument();
    expect(watch).not.toHaveTextContent(COMEET_TOKEN);
  });

  it("explains where to find a Comeet link", async () => {
    setup();
    await ready();
    const watch = screen.getByRole("region", { name: "Watched boards" });
    expect(within(watch).getByText(/comeet/i, { selector: "p.discover-hint" })).toHaveTextContent(
      /open any job on the company's careers page.*comeet\.com\/jobs/i,
    );
  });

  it("adds a Comeet board from a pasted comeet.com URL", async () => {
    const { backend, user } = setup();
    await ready();
    await user.type(
      screen.getByLabelText("Board URL"),
      "https://www.comeet.com/jobs/example-corp/ZZ.001",
    );
    await user.click(screen.getByRole("button", { name: "Add board" }));
    await screen.findByRole("checkbox", { name: /include zz\.001 in runs/i });
    expect(backend.callsTo("POST", /\/discovery\/sources$/)[0].body).toEqual({
      board_url: "https://www.comeet.com/jobs/example-corp/ZZ.001",
    });
  });

  it("adds a Comeet board by uid and token and clears the token", async () => {
    const { backend, user } = setup();
    await ready();
    const toggle = screen.getByRole("button", { name: "Enter Comeet uid and token" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Comeet token")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByLabelText("Board URL")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Comeet company uid"), " ZZ.001 ");
    await user.type(screen.getByLabelText("Comeet token"), COMEET_TOKEN);
    await user.type(screen.getByLabelText(/company name/i), "Example Corp");
    await user.click(screen.getByRole("button", { name: "Add board" }));

    await screen.findByRole("checkbox", { name: /include example corp in runs/i });
    const posts = backend.callsTo("POST", /\/discovery\/sources$/);
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toEqual({
      provider: "comeet",
      board_token: "ZZ.001",
      api_token: COMEET_TOKEN,
      company_name: "Example Corp",
    });
    expect(screen.getByLabelText("Comeet token")).toHaveValue("");
    expect(screen.getByText("Comeet · ZZ.001 · token …BCDE")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Watched boards" })).not.toHaveTextContent(
      COMEET_TOKEN,
    );
  });

  it("adds a JSearch search by query and country", async () => {
    const { backend, user } = setup();
    await ready();
    const toggle = screen.getByRole("button", { name: "Add a JSearch search" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByLabelText("Board URL")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Country")).toHaveValue("il");

    await user.type(screen.getByLabelText("Search for"), "  python   developer ");
    await user.click(screen.getByRole("button", { name: "Add search" }));

    // The new search is listed under its own heading, apart from the boards.
    const searches = await screen.findByRole("list", { name: "JSearch searches" });
    expect(within(searches).getByText(/JSearch search · “python developer” in IL/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "JSearch searches (1)" })).toBeInTheDocument();
    expect(screen.queryByText(/No JSearch searches yet/)).not.toBeInTheDocument();
    expect(backend.callsTo("POST", /\/discovery\/sources$/)[0].body).toEqual({
      provider: "jsearch",
      board_token: "il:python developer",
    });
    expect(screen.getByLabelText("Search for")).toHaveValue("");
  });

  it("says when there are boards but no JSearch searches", async () => {
    setup({ sources: [source()] });
    await ready();
    expect(await screen.findByRole("heading", { name: "JSearch searches (0)" })).toBeInTheDocument();
    expect(screen.getByText(/No JSearch searches yet/)).toBeInTheDocument();
    const boards = screen.getByRole("list", { name: "Company boards" });
    expect(within(boards).getByText("Example Corp")).toBeInTheDocument();
  });

  it("does not send a JSearch search without a query or with a bad country", async () => {
    const { backend, user } = setup();
    await ready();
    await user.click(screen.getByRole("button", { name: "Add a JSearch search" }));
    await user.click(screen.getByRole("button", { name: "Add search" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/two-letter country code/i);
    expect(screen.getByLabelText("Search for")).toHaveFocus();

    await user.type(screen.getByLabelText("Search for"), "data engineer");
    await user.clear(screen.getByLabelText("Country"));
    await user.type(screen.getByLabelText("Country"), "1");
    await user.click(screen.getByRole("button", { name: "Add search" }));
    expect(backend.callsTo("POST", /\/discovery\/sources$/)).toHaveLength(0);
  });

  it("does not send a Comeet request with an empty uid, token or name", async () => {
    const { backend, user } = setup();
    await ready();
    await user.click(screen.getByRole("button", { name: "Enter Comeet uid and token" }));
    await user.type(screen.getByLabelText("Comeet company uid"), "ZZ.001");
    await user.type(screen.getByLabelText(/company name/i), "Example Corp");
    await user.click(screen.getByRole("button", { name: "Add board" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/uid, token and company name/i);
    expect(screen.getByLabelText("Comeet token")).toHaveFocus();
    expect(backend.callsTo("POST", /\/discovery\/sources$/)).toHaveLength(0);
  });

  it("shows the backend message when a Comeet page has no token", async () => {
    const { backend, user } = setup();
    backend.on("POST", /^\/discovery\/sources$/, () => ({
      status: 422,
      body: {
        detail: {
          message:
            "The Comeet page does not show a token. Enter the company uid and token by hand.",
        },
      },
    }));
    await ready();
    await user.type(
      screen.getByLabelText("Board URL"),
      "https://www.comeet.com/jobs/example-corp/ZZ.001",
    );
    await user.click(screen.getByRole("button", { name: "Add board" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/by hand/i);
    expect(screen.getByLabelText("Board URL")).toHaveValue(
      "https://www.comeet.com/jobs/example-corp/ZZ.001",
    );
  });

  it("shows the backend message for a 422 and keeps the typed value", async () => {
    const { backend, user } = setup();
    backend.on("POST", /^\/discovery\/sources$/, () => ({
      status: 422,
      body: {
        detail: {
          message:
            "Unsupported board URL; supported providers: greenhouse, lever, ashby",
        },
      },
    }));
    await ready();
    const input = screen.getByLabelText("Board URL");
    await user.type(input, "https://example.com/careers");
    await user.click(screen.getByRole("button", { name: "Add board" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Unsupported board URL; supported providers: greenhouse, lever, ashby",
    );
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveValue("https://example.com/careers");
    expect(input).toHaveFocus();
  });

  it("shows the backend message for a duplicate board (409)", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/sources$/, () => ({
      status: 409,
      body: {
        detail: {
          message: "Source already exists for this provider and board_token",
          provider: "greenhouse",
          board_token: "example-co",
        },
      },
    }));
    await ready();
    await user.type(
      screen.getByLabelText("Board URL"),
      "https://boards.greenhouse.io/example-co",
    );
    await user.click(screen.getByRole("button", { name: "Add board" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Source already exists for this provider and board_token",
    );
    expect(screen.getByLabelText("Board URL")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("does not send a request for an empty URL", async () => {
    const { backend, user } = setup();
    await ready();
    await user.click(screen.getByRole("button", { name: "Add board" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/board url/i);
    expect(backend.callsTo("POST", /\/discovery\/sources$/)).toHaveLength(0);
  });

  it("toggles a board with exactly {enabled} and shows Paused", async () => {
    const { backend, user } = setup({ sources: [source()] });
    await ready();
    await user.click(
      screen.getByRole("checkbox", { name: "Include Example Corp in runs" }),
    );
    await screen.findByText("Paused");
    const patches = backend.callsTo("PATCH", /\/discovery\/sources\/src-1$/);
    expect(patches).toHaveLength(1);
    expect(patches[0].body).toEqual({ enabled: false });
    expect(
      screen.getByRole("checkbox", { name: "Include Example Corp in runs" }),
    ).not.toBeChecked();
  });

  it("keeps the checkbox state and shows the message when a toggle fails", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("PATCH", /^\/discovery\/sources\/[^/]+$/, () => ({
      status: 404,
      body: { detail: { message: "Discovery source not found" } },
    }));
    await ready();
    await user.click(
      screen.getByRole("checkbox", { name: "Include Example Corp in runs" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Discovery source not found",
    );
    expect(
      screen.getByRole("checkbox", { name: "Include Example Corp in runs" }),
    ).toBeChecked();
    expect(screen.queryByText("Paused")).not.toBeInTheDocument();
  });

  it("removes a board, announces it and moves focus to the next row", async () => {
    const { backend, user } = setup({
      sources: [
        source(),
        source({
          id: "src-2",
          board_token: "example-labs",
          company_name: "Example Labs",
        }),
      ],
    });
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Remove Example Corp from watchlist" }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("checkbox", { name: /include example corp in runs/i }),
      ).not.toBeInTheDocument(),
    );
    expect(backend.callsTo("DELETE", /\/discovery\/sources\/src-1$/)).toHaveLength(
      1,
    );
    expect(
      screen.getByText("Removed Example Corp. Jobs it already found are kept."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("checkbox", { name: "Include Example Labs in runs" }),
    ).toHaveFocus();
  });

  it("moves focus to the previous row, then the URL input, as the list empties", async () => {
    const { user } = setup({
      sources: [
        source(),
        source({
          id: "src-2",
          board_token: "example-labs",
          company_name: "Example Labs",
        }),
      ],
    });
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Remove Example Labs from watchlist" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: "Include Example Corp in runs" }),
      ).toHaveFocus(),
    );
    await user.click(
      screen.getByRole("button", { name: "Remove Example Corp from watchlist" }),
    );
    await waitFor(() =>
      expect(screen.getByLabelText("Board URL")).toHaveFocus(),
    );
    expect(screen.getByText(/no company boards yet/i)).toBeInTheDocument();
  });
});

describe("filters", () => {
  onTab("filters");

  it("loads the stored filters into labelled fields", async () => {
    setup({
      filters: {
        include_keywords: ["python", "backend"],
        exclude_keywords: ["intern"],
        locations: ["Boston, MA"],
        remote_ok: false,
        max_new_per_run: 7,
      },
    });
    await ready();
    expect(screen.getByLabelText("Include keywords")).toHaveValue(
      "python\nbackend",
    );
    expect(screen.getByLabelText("Exclude keywords")).toHaveValue("intern");
    expect(screen.getByLabelText("Locations")).toHaveValue("Boston, MA");
    expect(screen.getByLabelText(/include remote jobs/i)).not.toBeChecked();
    expect(screen.getByLabelText("Most new jobs to add per search")).toHaveValue(7);
  });

  it("changes how many new jobs a search may add, and refuses a number that is not one", async () => {
    const { user } = setup({});
    await ready();
    await openTab(user, /filters/i);
    const box = await screen.findByLabelText("Most new jobs to add per search");
    await user.clear(box);
    await user.click(screen.getByRole("button", { name: /save filters/i }));
    expect(screen.getByText(/must be a whole number/)).toBeInTheDocument();
    await user.type(box, "1000");
    await user.click(screen.getByRole("button", { name: /save filters/i }));
    expect(await screen.findByText("Filters saved.")).toBeInTheDocument();
    expect(box).toHaveValue(1000);
  });

  it("saves the whole record, trimming lines and keeping max_new_per_run", async () => {
    const { backend, user } = setup({
      filters: {
        include_keywords: ["python"],
        exclude_keywords: [],
        locations: [],
        remote_ok: true,
        max_new_per_run: 7,
      },
    });
    await ready();

    const include = screen.getByLabelText("Include keywords");
    await user.clear(include);
    await user.type(include, "engineer{Enter}  {Enter} senior ");
    const locations = screen.getByLabelText("Locations");
    await user.type(locations, "Boston, MA");
    await user.click(screen.getByLabelText(/include remote jobs/i));
    await user.click(screen.getByRole("button", { name: "Save filters" }));

    await screen.findByText("Filters saved.");
    const puts = backend.callsTo("PUT", /\/discovery\/filters$/);
    expect(puts).toHaveLength(1);
    expect(puts[0].body).toEqual({
      include_keywords: ["engineer", "senior"],
      exclude_keywords: [],
      locations: ["Boston, MA"],
      remote_ok: false,
      max_new_per_run: 7,
    });
  });

  it("shows a validation message when saving is rejected", async () => {
    const { backend, user } = setup();
    backend.on("PUT", /^\/discovery\/filters$/, () => ({
      status: 422,
      body: { detail: [{ msg: "Input should be greater than or equal to 1" }] },
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: "Save filters" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Input should be greater than or equal to 1",
    );
  });

  it("cannot overwrite the stored filters when they failed to load", async () => {
    const { backend, user } = setup(undefined, (b) =>
      b.on("GET", /^\/discovery\/filters$/, () => ({
        status: 500,
        body: { detail: "boom" },
      })),
    );
    await ready();
    const region = screen.getByRole("region", { name: "Filters" });
    expect(await within(region).findByRole("alert")).toHaveTextContent("boom");
    const save = within(region).getByRole("button", { name: "Save filters" });
    expect(save).toHaveAttribute("aria-disabled", "true");
    await user.click(save);
    expect(backend.callsTo("PUT", /\/discovery\/filters$/)).toHaveLength(0);
  });
});

describe("run discovery", () => {
  const twoSources = [
    source({ last_polled_at: null }),
    source({
      id: "src-2",
      board_token: "example-labs",
      company_name: "Example Labs",
    }),
  ];

  it("shows a busy state, sends one request, then the per-board summary", async () => {
    const { backend, user } = setup({ sources: twoSources });
    const gate = deferred<Reply>();
    backend.on("POST", /^\/discovery\/run$/, () => gate.promise);
    await ready();

    const run = screen.getByRole("region", { name: "Find new jobs" });
    await user.click(within(run).getByRole("button", { name: "Find new jobs" }));

    const busy = await within(run).findByRole("button", {
      name: /finding new jobs/i,
    });
    expect(busy).toHaveAttribute("aria-disabled", "true");
    expect(busy).toHaveFocus();
    expect(run.querySelector('[aria-busy="true"]')).not.toBeNull();
    // The wait message and any error are announced from outside the busy
    // subtree, so assistive technology does not hold them back.
    expect(run.querySelector('[aria-busy="true"] [role="status"]')).toBeNull();
    expect(run.querySelector('[aria-busy="true"] [role="alert"]')).toBeNull();
    expect(
      within(run).getByText(/checking 2 company boards\. this can take a few minutes/i),
    ).toBeInTheDocument();

    await user.click(busy);
    expect(backend.callsTo("POST", /\/discovery\/run$/)).toHaveLength(1);

    // The backend files a new posting while the run is in flight.
    backend.state.captures = [
      capture({ id: "cap-new", title: "Platform Engineer" }),
    ];
    backend.state.sources = twoSources.map((s) => ({
      ...s,
      last_polled_at: "2025-03-01T10:00:05Z",
    }));
    const sourcesBefore = backend.callsTo("GET", /\/discovery\/sources$/).length;
    const capturesBefore = backend.callsTo("GET", /^\/captures$/).length;

    gate.resolve({
      status: 201,
      body: emptyRun({
        source_results: [
          {
            source_id: "src-1",
            provider: "greenhouse",
            board_token: "example-co",
            company_name: "Example Corp",
            fetched: 5,
            filtered_out: 2,
            duplicate: 1,
            created: 2,
            over_limit: 0,
            error_kind: null,
            error: null,
          },
          {
            source_id: "src-2",
            provider: "greenhouse",
            board_token: "example-labs",
            company_name: "Example Labs",
            fetched: 0,
            filtered_out: 0,
            duplicate: 0,
            created: 0,
            over_limit: 0,
            error_kind: "not_found",
            error: "Board example-labs returned HTTP 404",
          },
        ],
        totals: {
          fetched: 5,
          filtered_out: 2,
          duplicate: 1,
          created: 2,
          over_limit: 0,
          sources: 2,
          errors: 1,
        },
      }),
    });

    // The run bar sums it up; the table is on the run history tab.
    await user.click(await within(run).findByRole("button", { name: "See results by board" }));
    expect(screen.getByRole("tab", { name: /run history/i })).toHaveAttribute("aria-selected", "true");
    const panel = screen.getByRole("tabpanel");
    const table = within(panel).getByRole("table");
    expect(
      within(table).getAllByRole("columnheader").map((h) => h.textContent),
    ).toEqual([
      "Board",
      "Found",
      "Filtered out",
      "Already seen",
      "New",
      "Over limit",
      "Result",
    ]);

    // The table scrolls sideways on narrow screens, so its wrapper is a named,
    // focusable region.
    const tableRegion = within(panel).getByRole("region", { name: "Results by board" });
    expect(tableRegion).toHaveAttribute("tabindex", "0");
    expect(tableRegion).toContainElement(table);

    const okRow = within(table).getByRole("row", { name: /example corp/i });
    expect(
      within(okRow).getAllByRole("cell").map((c) => c.textContent),
    ).toEqual(expect.arrayContaining(["5", "2", "1"]));

    const errRow = within(table).getByRole("row", { name: /example labs/i });
    expect(errRow).toHaveTextContent(/board not found/i);
    expect(errRow).toHaveTextContent("Board example-labs returned HTTP 404");

    const totals = within(table).getByRole("row", { name: /total/i });
    expect(totals).toHaveTextContent("5");

    expect(
      within(run).getByText(
        "Found 2 new jobs from 2 boards; 1 board had an error.",
      ),
    ).toBeInTheDocument();

    // Sources and captures were fetched again, and the posting is in the inbox.
    await waitFor(() => {
      expect(backend.callsTo("GET", /\/discovery\/sources$/).length).toBe(
        sourcesBefore + 1,
      );
      expect(backend.callsTo("GET", /^\/captures$/).length).toBe(
        capturesBefore + 1,
      );
    });
    await openTab(user, /to review/i);
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(await within(inbox).findByText("Platform Engineer")).toBeInTheDocument();

    // The button is usable again.
    expect(
      within(run).getByRole("button", { name: "Find new jobs" }),
    ).not.toHaveAttribute("aria-disabled", "true");
  });

  it("shows the backend message when a run is already in progress (409)", async () => {
    const { backend, user } = setup({ sources: twoSources });
    backend.on("POST", /^\/discovery\/run$/, () => ({
      status: 409,
      body: {
        detail: {
          message: "A discovery run is already in progress",
          run_id: "run-1",
        },
      },
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    const run = screen.getByRole("region", { name: "Find new jobs" });
    expect(await within(run).findByRole("alert")).toHaveTextContent(
      "A discovery run is already in progress",
    );
    expect(
      within(run).getByRole("button", { name: "Find new jobs" }),
    ).not.toHaveAttribute("aria-disabled", "true");
  });

  it("shows a stopped-early alert for a failed run (HTTP 201)", async () => {
    const { backend, user } = setup({ sources: twoSources });
    backend.on("POST", /^\/discovery\/run$/, () => ({
      status: 201,
      body: emptyRun({ status: "failed" }),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    const run = screen.getByRole("region", { name: "Find new jobs" });
    expect(await within(run).findByRole("alert")).toHaveTextContent(
      /run stopped early/i,
    );
  });

  it("ignores the result when the page is left mid-run", async () => {
    const { backend, user, unmount } = setup({ sources: twoSources });
    const gate = deferred<Reply>();
    backend.on("POST", /^\/discovery\/run$/, () => gate.promise);
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    await ready();
    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    await screen.findByRole("button", { name: /finding new jobs/i });
    unmount();
    const before = backend.calls.length;
    gate.resolve({ status: 201, body: emptyRun() });
    await new Promise((r) => setTimeout(r, 20));
    expect(backend.calls.length).toBe(before);
    expect(errors).not.toHaveBeenCalled();
  });
});

describe("inbox", () => {
  it("lists only unconfirmed, undismissed discovered captures, newest first", async () => {
    setup({
      sources: [source()],
      captures: [
        capture({
          id: "ext",
          title: "Extension Role",
          capture_method: "browser_extension_current_page",
        }),
        capture({ id: "done", title: "Confirmed Role", user_confirmed: true }),
        capture({
          id: "gone",
          title: "Dismissed Role",
          dismissed_at: "2025-03-02T00:00:00Z",
        }),
        // Naive SQLite-style timestamp (no zone) is older.
        capture({
          id: "old",
          title: "Older Role",
          captured_at: "2025-03-01 08:00:00",
        }),
        capture({
          id: "new",
          title: "Newer Role",
          captured_at: "2025-03-01T12:00:00Z",
        }),
      ],
    });
    await ready();
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    const items = within(inbox).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Newer Role");
    expect(items[1]).toHaveTextContent("Older Role");
    expect(within(inbox).queryByText("Extension Role")).not.toBeInTheDocument();
    expect(within(inbox).queryByText("Confirmed Role")).not.toBeInTheDocument();
    expect(within(inbox).queryByText("Dismissed Role")).not.toBeInTheDocument();
  });

  it("shows title, company, location and a posting link that opens a new tab", async () => {
    setup({ sources: [source()], captures: [capture()] });
    await ready();
    const row = within(screen.getByRole("region", { name: "Jobs to review" }))
      .getAllByRole("listitem")[0];
    expect(row).toHaveTextContent("Senior Engineer");
    expect(row).toHaveTextContent("Example Corp");
    expect(row).toHaveTextContent("Boston, MA");
    const link = within(row).getByRole("link", { name: /view posting/i });
    expect(link).toHaveAccessibleName(
      /senior engineer at example corp.*opens in a new tab/i,
    );
    expect(link).toHaveAttribute("href", "https://example.com/jobs/1");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toMatch(/noopener/);
  });

  it("says when a posting has no location", async () => {
    setup({ sources: [source()], captures: [capture({ location: null })] });
    await ready();
    expect(screen.getByText(/location not given/i)).toBeInTheDocument();
  });

  it("confirms with no payload, removes the row and links to the job", async () => {
    const { backend, user } = setup({
      sources: [source()],
      captures: [
        capture({ id: "cap-1", captured_at: "2025-03-02T10:00:00Z" }),
        capture({
          id: "cap-2",
          title: "Staff Engineer",
          captured_at: "2025-03-01T10:00:00Z",
        }),
      ],
    });
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Confirm Senior Engineer at Example Corp" }),
    );

    await waitFor(() =>
      expect(
        screen.queryByRole("button", {
          name: "Confirm Senior Engineer at Example Corp",
        }),
      ).not.toBeInTheDocument(),
    );
    const posts = backend.callsTo("POST", /\/captures\/cap-1\/confirm$/);
    expect(posts).toHaveLength(1);
    expect(posts[0].body).toBeUndefined();

    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(
      within(inbox).getByText("Added Senior Engineer at Example Corp to Jobs."),
    ).toBeInTheDocument();
    expect(within(inbox).getByRole("link", { name: /open job/i })).toHaveAttribute(
      "href",
      "/jobs/job-for-cap-1",
    );
    expect(
      screen.getByRole("button", { name: "Confirm Staff Engineer at Example Corp" }),
    ).toHaveFocus();
  });

  it("sends a posting with no description to the capture flow instead of confirming", async () => {
    const { backend, user } = setup({
      sources: [source()],
      captures: [capture({ id: "cap-2", description_text: "   " })],
    });
    await ready();
    expect(screen.queryByRole("button", { name: /^confirm /i })).toBeNull();
    const link = screen.getByRole("link", {
      name: /add a description and confirm senior engineer at example corp/i,
    });
    expect(link).toHaveAttribute("href", "/captures/cap-2");
    expect(screen.getByText(/needs a description/i)).toBeInTheDocument();
    await user.click(link);
    expect(await screen.findByTestId("capture-detail")).toBeInTheDocument();
    expect(backend.callsTo("POST", /confirm$/)).toHaveLength(0);
  });

  it("keeps the row and shows the backend message when confirm is rejected", async () => {
    const { backend, user } = setup({
      sources: [source()],
      captures: [capture()],
    });
    backend.on("POST", /\/captures\/[^/]+\/confirm$/, () => ({
      status: 422,
      body: {
        detail: {
          message: "Missing required fields",
          missing_fields: ["company"],
        },
      },
    }));
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Confirm Senior Engineer at Example Corp" }),
    );
    const row = within(
      screen.getByRole("region", { name: "Jobs to review" }),
    ).getAllByRole("listitem")[0];
    expect(await within(row).findByRole("alert")).toHaveTextContent(
      "Missing required fields",
    );
    expect(
      within(row).getByRole("link", { name: /review senior engineer at example corp/i }),
    ).toHaveAttribute("href", "/captures/cap-1");
    expect(row).toHaveTextContent("Senior Engineer");
  });

  it("dismisses without creating a job, then focuses the inbox heading", async () => {
    const { backend, user } = setup({
      sources: [source()],
      captures: [capture()],
    });
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Dismiss Senior Engineer at Example Corp" }),
    );
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    await within(inbox).findByText(/no new jobs to review/i);
    expect(backend.callsTo("POST", /\/captures\/cap-1\/dismiss$/)).toHaveLength(1);
    expect(backend.callsTo("POST", /confirm$/)).toHaveLength(0);
    expect(
      within(inbox).getByText("Dismissed Senior Engineer at Example Corp."),
    ).toBeInTheDocument();
    expect(
      within(inbox).getByRole("heading", { level: 3, name: "Jobs to review" }),
    ).toHaveFocus();
  });

  it("moves focus to the next row's Dismiss button after a dismissal", async () => {
    const { user } = setup({
      sources: [source()],
      captures: [
        capture({ id: "cap-1", captured_at: "2025-03-02T10:00:00Z" }),
        capture({
          id: "cap-2",
          title: "Staff Engineer",
          captured_at: "2025-03-01T10:00:00Z",
        }),
      ],
    });
    await ready();
    await user.click(
      screen.getByRole("button", { name: "Dismiss Senior Engineer at Example Corp" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Dismiss Staff Engineer at Example Corp" }),
      ).toHaveFocus(),
    );
  });
});

describe("load failures and retries", () => {
  it("names each retry button after what it reloads and moves focus to the heading", async () => {
    startPath = "/discover?tab=boards";
    let failing = true;
    const { backend, user } = setup({ sources: [source()] }, (b) => {
      b.on("GET", /^\/discovery\/sources$/, () =>
        failing
          ? { status: 500, body: { detail: "boom" } }
          : { status: 200, body: [source()] },
      );
    });
    await screen.findByRole("heading", { level: 2, name: "Discover" });
    const watch = screen.getByRole("region", { name: "Watched boards" });
    expect(await within(watch).findByRole("alert")).toHaveTextContent("boom");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();

    failing = false;
    await user.click(within(watch).getByRole("button", { name: "Reload boards" }));
    expect(
      within(watch).getByRole("heading", { level: 3, name: "Watched boards" }),
    ).toHaveFocus();
    expect(await within(watch).findByText("Example Corp")).toBeInTheDocument();
    expect(backend.callsTo("GET", /\/discovery\/sources$/)).toHaveLength(2);
  });

  it("uses distinct reload names for filters and jobs", async () => {
    const { user } = setup(undefined, (b) => {
      b.on("GET", /^\/discovery\/filters$/, () => ({ status: 500, body: { detail: "no filters" } }));
      b.on("GET", /^\/captures$/, () => ({ status: 500, body: { detail: "no captures" } }));
    });
    await screen.findByRole("heading", { level: 2, name: "Discover" });
    expect(await screen.findByRole("button", { name: "Reload jobs to review" })).toBeInTheDocument();
    await openTab(user, /filters/i);
    expect(await screen.findByRole("button", { name: "Reload filters" })).toBeInTheDocument();
  });

  it("does not tell the user to run discovery when the boards could not be loaded", async () => {
    const { backend } = setup({ captures: [] }, (b) =>
      b.on("GET", /^\/discovery\/sources$/, () => ({
        status: 500,
        body: { detail: "boom" },
      })),
    );
    const run = await screen.findByRole("region", { name: "Find new jobs" });
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    await within(inbox).findByText("No new jobs to review.");
    expect(within(run).getByText(/could not load your boards/i)).toBeInTheDocument();
    expect(within(run).queryByText("Loading boards…")).toBeNull();
    expect(within(inbox).queryByText(/choose find new jobs/i)).toBeNull();
    expect(backend.callsTo("POST", /\/discovery\/run$/)).toHaveLength(0);
  });
});

describe("pending labels and reasons", () => {
  it("changes the label of Add board while the request is pending", async () => {
    startPath = "/discover?tab=boards";
    const gate = deferred<Reply>();
    const { user } = setup(undefined, (b) =>
      b.on("POST", /^\/discovery\/sources$/, () => gate.promise),
    );
    await ready();
    await user.type(screen.getByLabelText("Board URL"), "https://boards.greenhouse.io/example-co");
    await user.click(screen.getByRole("button", { name: "Add board" }));
    const pending = await screen.findByRole("button", { name: "Adding board…" });
    expect(pending).toHaveAttribute("aria-disabled", "true");
    gate.resolve({ status: 201, body: source() });
    expect(await screen.findByRole("button", { name: "Add board" })).toBeInTheDocument();
  });

  it("changes the label of Save filters while saving", async () => {
    startPath = "/discover?tab=filters";
    const gate = deferred<Reply>();
    const { user } = setup(undefined, (b) =>
      b.on("PUT", /^\/discovery\/filters$/, () => gate.promise),
    );
    await ready();
    await user.click(screen.getByRole("button", { name: "Save filters" }));
    expect(await screen.findByRole("button", { name: "Saving filters…" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    gate.resolve({ status: 200, body: { ...DEFAULT_FILTERS } });
    expect(await screen.findByRole("button", { name: "Save filters" })).toBeInTheDocument();
  });

  it("explains why Save filters is unavailable when the filters did not load", async () => {
    startPath = "/discover?tab=filters";
    setup(undefined, (b) =>
      b.on("GET", /^\/discovery\/filters$/, () => ({
        status: 500,
        body: { detail: "boom" },
      })),
    );
    await ready();
    const region = screen.getByRole("region", { name: "Filters" });
    await within(region).findByRole("alert");
    expect(
      within(region).getByRole("button", { name: "Save filters" }),
    ).toHaveAccessibleDescription("boom");
  });
});

describe("overlapping requests", () => {
  it("keeps focus on a row that still exists when another row finishes first", async () => {
    const gateA = deferred<Reply>();
    const { backend, user } = setup({
      sources: [source()],
      captures: [
        capture({ id: "cap-a", title: "Alpha Role", captured_at: "2025-03-03T10:00:00Z" }),
        capture({ id: "cap-b", title: "Beta Role", captured_at: "2025-03-02T10:00:00Z" }),
        capture({ id: "cap-c", title: "Gamma Role", captured_at: "2025-03-01T10:00:00Z" }),
      ],
    });
    backend.on("POST", /\/captures\/cap-a\/dismiss$/, () => gateA.promise);
    await ready();

    await user.click(screen.getByRole("button", { name: "Dismiss Alpha Role at Example Corp" }));
    await user.click(screen.getByRole("button", { name: "Dismiss Beta Role at Example Corp" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Dismiss Beta Role at Example Corp" })).toBeNull(),
    );

    gateA.resolve({ status: 200, body: capture({ id: "cap-a", dismissed_at: "2025-03-04T00:00:00Z" }) });
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Dismiss Alpha Role at Example Corp" })).toBeNull(),
    );
    expect(
      screen.getByRole("button", { name: "Dismiss Gamma Role at Example Corp" }),
    ).toHaveFocus();
  });

  it("leaves focus where the user moved it while a dismissal was pending", async () => {
    const gateA = deferred<Reply>();
    const { backend, user } = setup({
      sources: [source()],
      captures: [
        capture({ id: "cap-a", title: "Alpha Role", captured_at: "2025-03-03T10:00:00Z" }),
        capture({ id: "cap-b", title: "Beta Role", captured_at: "2025-03-02T10:00:00Z" }),
      ],
    });
    backend.on("POST", /\/captures\/cap-a\/dismiss$/, () => gateA.promise);
    await ready();

    await user.click(screen.getByRole("button", { name: "Dismiss Alpha Role at Example Corp" }));
    const elsewhere = screen.getByRole("button", { name: "Confirm Beta Role at Example Corp" });
    elsewhere.focus();
    gateA.resolve({ status: 200, body: capture({ id: "cap-a", dismissed_at: "2025-03-04T00:00:00Z" }) });
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Dismiss Alpha Role at Example Corp" })).toBeNull(),
    );
    expect(elsewhere).toHaveFocus();
  });

  it("does not bring back a posting dismissed while the post-run reload was in flight", async () => {
    const staleGate = deferred<Reply>();
    let captureGets = 0;
    const { backend, user } = setup(
      { sources: [source()], captures: [capture()] },
      (b) => {
        const before = [capture()];
        b.on("GET", /^\/captures$/, () => {
          captureGets += 1;
          // The second request is the reload after the run; it answers late
          // with a snapshot taken before the dismissal.
          if (captureGets === 2) return staleGate.promise.then(() => ({ status: 200, body: before }));
          return { status: 200, body: b.state.captures };
        });
      },
    );
    await ready();

    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    await waitFor(() => expect(captureGets).toBe(2));

    await user.click(
      screen.getByRole("button", { name: "Dismiss Senior Engineer at Example Corp" }),
    );
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    await within(inbox).findByText(/no new jobs to review/i);

    staleGate.resolve({ status: 200 });
    await waitFor(() => expect(captureGets).toBe(3));
    await waitFor(() => expect(backend.callsTo("GET", /^\/captures$/)).toHaveLength(3));
    expect(
      within(inbox).queryByRole("button", { name: "Dismiss Senior Engineer at Example Corp" }),
    ).toBeNull();
    expect(backend.callsTo("POST", /\/captures\/cap-1\/dismiss$/)).toHaveLength(1);
  });
});

// ---------------------------------------------------------------------------
// Job-alert emails, source labels and run labels
// ---------------------------------------------------------------------------

function alertResult(over: Record<string, unknown> = {}) {
  return {
    source_id: null,
    provider: "gmail_job_alert",
    board_token: null,
    company_name: "LinkedIn job alerts",
    fetched: 3,
    filtered_out: 0,
    duplicate: 0,
    created: 2,
    over_limit: 0,
    error_kind: null,
    error: null,
    skipped: 1,
    ...over,
  };
}

function alertRun(over: Record<string, unknown> = {}) {
  return emptyRun({
    id: "run-alert",
    trigger: "alert_check",
    source_results: [alertResult()],
    totals: {
      fetched: 3,
      filtered_out: 0,
      duplicate: 0,
      created: 2,
      over_limit: 0,
      sources: 1,
      errors: 0,
    },
    ...over,
  });
}

function alertCapture(over: Record<string, unknown> = {}) {
  return capture({
    id: "cap-alert",
    source_platform: "linkedin",
    capture_method: "gmail_job_alert",
    external_url: "https://www.linkedin.com/jobs/view/1234567890",
    source_url: "https://www.linkedin.com/jobs/view/1234567890",
    canonical_url: "https://www.linkedin.com/jobs/view/1234567890",
    external_job_id: "1234567890",
    company: null,
    title: "Data Engineer",
    location: null,
    description_text: "",
    ...over,
  });
}

const CHECK = "Check job-alert emails";

function runRegion() {
  return screen.getByRole("region", { name: "Find new jobs" });
}

/** Opens the run's results from the run bar and returns the history panel. */
async function resultsPanel(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await within(runRegion()).findByRole("button", { name: /^See results by/ }));
  return screen.getByRole("tabpanel");
}

describe("check job-alert emails", () => {
  it("shows a busy state, sends one request, then the summary and the new rows", async () => {
    const { backend, user } = setup({ sources: [source()] });
    const gate = deferred<Reply>();
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => gate.promise);
    await ready();

    const run = runRegion();
    await user.click(within(run).getByRole("button", { name: CHECK }));

    const busy = await within(run).findByRole("button", {
      name: "Checking job-alert emails…",
    });
    expect(busy).toHaveAttribute("aria-disabled", "true");
    expect(busy).toHaveFocus();
    expect(run.querySelector('[aria-busy="true"]')).not.toBeNull();
    expect(run.querySelector('[aria-busy="true"] [role="status"]')).toBeNull();
    expect(
      within(run).getByText(/reading job-alert emails in gmail/i),
    ).toBeInTheDocument();
    // Both actions are unavailable, and neither sends a request.
    expect(
      within(run).getByRole("button", { name: "Find new jobs" }),
    ).toHaveAttribute("aria-disabled", "true");
    await user.click(busy);
    await user.click(within(run).getByRole("button", { name: "Find new jobs" }));
    expect(backend.callsTo("POST", /\/discovery\/run$/)).toHaveLength(0);
    expect(backend.callsTo("POST", /\/discovery\/alerts\/check$/)).toHaveLength(1);
    expect(backend.callsTo("POST", /\/discovery\/alerts\/check$/)[0].body).toBeUndefined();

    backend.state.captures = [alertCapture()];
    const capturesBefore = backend.callsTo("GET", /^\/captures$/).length;
    const runsBefore = backend.callsTo("GET", /\/discovery\/runs$/).length;
    gate.resolve({ status: 201, body: alertRun() });

    expect(
      await within(run).findByText(
        "Found 2 new jobs in job-alert emails; 1 job link had no title and was skipped.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(backend.callsTo("GET", /^\/captures$/)).toHaveLength(capturesBefore + 1);
      expect(backend.callsTo("GET", /\/discovery\/runs$/)).toHaveLength(runsBefore + 1);
    });
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(await within(inbox).findByText("Data Engineer")).toBeInTheDocument();
    expect(within(inbox).getByText("Job alert email")).toBeInTheDocument();
    expect(within(run).getByRole("button", { name: CHECK })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(within(run).getByRole("button", { name: "Find new jobs" })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("leaves the skipped count out of the summary when nothing was skipped", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 201,
      body: alertRun({
        source_results: [alertResult({ skipped: 0, created: 1 })],
        totals: { ...alertRun().totals, created: 1 },
      }),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    expect(
      await within(runRegion()).findByText("Found 1 new job in job-alert emails."),
    ).toBeInTheDocument();
  });

  it("is unavailable while a board run is in flight", async () => {
    const { backend, user } = setup({ sources: [source()] });
    const gate = deferred<Reply>();
    backend.on("POST", /^\/discovery\/run$/, () => gate.promise);
    await ready();
    const run = runRegion();
    await user.click(within(run).getByRole("button", { name: "Find new jobs" }));
    await within(run).findByRole("button", { name: /finding new jobs/i });
    const check = within(run).getByRole("button", { name: CHECK });
    expect(check).toHaveAttribute("aria-disabled", "true");
    await user.click(check);
    expect(backend.callsTo("POST", /\/discovery\/alerts\/check$/)).toHaveLength(0);
    gate.resolve({ status: 201, body: emptyRun() });
    await waitFor(() =>
      expect(within(run).getByRole("button", { name: CHECK })).not.toHaveAttribute(
        "aria-disabled",
        "true",
      ),
    );
  });

  it("works with no boards on the watchlist", async () => {
    const { backend, user } = setup();
    await ready();
    const run = runRegion();
    expect(within(run).getByRole("button", { name: CHECK })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(within(run).getByRole("button", { name: "Find new jobs" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await user.click(within(run).getByRole("button", { name: CHECK }));
    await waitFor(() =>
      expect(backend.callsTo("POST", /\/discovery\/alerts\/check$/)).toHaveLength(1),
    );
  });

  it("links to Settings when Gmail is not connected", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 409,
      body: {
        detail: {
          message: "Gmail is not connected. Connect Gmail in Settings before checking job alerts.",
        },
      },
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    const alert = await within(runRegion()).findByRole("alert");
    expect(alert).toHaveTextContent(/gmail is not connected/i);
    expect(within(alert).getByRole("link", { name: /connect gmail in settings/i })).toHaveAttribute(
      "href",
      "/settings",
    );
    expect(within(runRegion()).getByRole("button", { name: CHECK })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("tells a not-configured Gmail from a not-connected one by its fields", async () => {
    const { backend, user } = setup({ sources: [source()] });
    // The message is deliberately neutral: only the `missing` field tells.
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 409,
      body: { detail: { message: "Not ready.", missing: ["EXAMPLE_CLIENT_ID"] } },
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    const alert = await within(runRegion()).findByRole("alert");
    expect(alert).toHaveTextContent(/gmail is not set up/i);
    expect(alert).not.toHaveTextContent(/not connected/i);
    expect(within(alert).getByRole("link", { name: /set up gmail in settings/i })).toHaveAttribute(
      "href",
      "/settings",
    );
  });

  it("shows the in-progress message without a Settings link", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 409,
      body: {
        detail: { message: "A discovery run is already in progress", run_id: "run-9" },
      },
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    const alert = await within(runRegion()).findByRole("alert");
    expect(alert).toHaveTextContent("A discovery run is already in progress");
    expect(within(alert).queryByRole("link")).toBeNull();
  });

  it.each([
    ["Find new jobs", /^\/discovery\/run$/],
    [CHECK, /^\/discovery\/alerts\/check$/],
  ])("shows a plain sentence when the server cannot be reached (%s)", async (name, pattern) => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", pattern, () => {
      throw new TypeError("Failed to fetch");
    });
    await ready();
    await user.click(screen.getByRole("button", { name }));
    const alert = await within(runRegion()).findByRole("alert");
    expect(alert).toHaveTextContent(/could not reach/i);
    expect(screen.queryByText(/failed to fetch/i)).toBeNull();
    expect(within(runRegion()).getByRole("button", { name })).not.toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("shows a stopped-early alert for a failed check and never prints null", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 201,
      body: alertRun({ status: "failed", source_results: [] }),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    const alert = await within(runRegion()).findByRole("alert");
    expect(alert).toHaveTextContent(/check stopped early/i);
    expect(document.body).not.toHaveTextContent(/null/);
  });

  it("labels an alert result by its source, with no board token and the skipped count", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/alerts\/check$/, () => ({
      status: 201,
      body: alertRun(),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: CHECK }));
    const run = await resultsPanel(user);
    const table = within(run).getByRole("table");
    expect(within(run).getByRole("region", { name: "Results by source" })).toContainElement(table);
    expect(
      within(table).getAllByRole("columnheader").map((h) => h.textContent)[0],
    ).toBe("Source");
    const row = within(table).getByRole("row", { name: /linkedin job alerts/i });
    expect(row).toHaveTextContent("Job alert email");
    expect(row).toHaveTextContent(/skipped/i);
    expect(row).toHaveTextContent("1");
    expect(table).not.toHaveTextContent(/null|·\s*$/);
  });

  it("keeps the board headings for a board run", async () => {
    const { backend, user } = setup({ sources: [source()] });
    backend.on("POST", /^\/discovery\/run$/, () => ({
      status: 201,
      body: emptyRun({
        source_results: [
          {
            source_id: "src-1",
            provider: "greenhouse",
            board_token: "example-co",
            company_name: "Example Corp",
            fetched: 1,
            filtered_out: 0,
            duplicate: 0,
            created: 1,
            over_limit: 0,
            error_kind: null,
            error: null,
          },
        ],
      }),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    const panel = await resultsPanel(user);
    const table = within(panel).getByRole("table");
    expect(within(panel).getByRole("region", { name: "Results by board" })).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /example corp/i })).toHaveTextContent(
      "Greenhouse · example-co",
    );
    expect(table).not.toHaveTextContent(/skipped/i);
  });

  it("labels a Comeet run result by provider and uid, with its error label", async () => {
    const { backend, user } = setup({
      sources: [
        source({ provider: "comeet", board_token: "ZZ.001", api_token_masked: "…BCDE" }),
      ],
    });
    backend.on("POST", /^\/discovery\/run$/, () => ({
      status: 201,
      body: emptyRun({
        source_results: [
          {
            source_id: "src-1",
            provider: "comeet",
            board_token: "ZZ.001",
            company_name: "Example Corp",
            fetched: 0,
            filtered_out: 0,
            duplicate: 0,
            created: 0,
            over_limit: 0,
            error_kind: "invalid_source",
            error: "Comeet rejected the company uid or token (HTTP 400)",
          },
        ],
      }),
    }));
    await ready();
    await user.click(screen.getByRole("button", { name: "Find new jobs" }));
    const table = within(await resultsPanel(user)).getByRole("table");
    const row = within(table).getByRole("row", { name: /example corp/i });
    expect(row).toHaveTextContent("Comeet · ZZ.001");
    expect(row).toHaveTextContent("Invalid board");
  });
});

describe("inbox sources", () => {
  it("lists the three software-filed methods with a source label and no hand captures", async () => {
    setup({
      sources: [source()],
      captures: [
        capture({ id: "board", title: "Board Role", captured_at: "2025-03-01T10:00:00Z" }),
        alertCapture({ id: "alert", title: "Alert Role", captured_at: "2025-03-01T11:00:00Z" }),
        capture({
          id: "import",
          title: "Platform Engineer",
          capture_method: "operator_import",
          captured_at: "2025-03-01T12:00:00Z",
        }),
        capture({
          id: "ext",
          title: "Extension Role",
          capture_method: "browser_extension_current_page",
        }),
      ],
    });
    await ready();
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    const items = within(inbox).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Platform Engineer");
    expect(within(items[0]).getByText("Imported")).toHaveClass("discover-source-tag");
    expect(items[1]).toHaveTextContent("Alert Role");
    expect(within(items[1]).getByText("Job alert email")).toHaveClass(
      "discover-source-tag",
    );
    expect(items[2]).toHaveTextContent("Board Role");
    expect(within(items[2]).getByText("Watched board")).toHaveClass(
      "discover-source-tag",
    );
    expect(items[0]).toHaveTextContent("Source: Imported");
    expect(within(inbox).queryByText("Extension Role")).toBeNull();
  });

  it("renders an alert posting with no company, location or description cleanly", async () => {
    setup({ sources: [source()], captures: [alertCapture()] });
    await ready();
    const row = within(screen.getByRole("region", { name: "Jobs to review" })).getAllByRole(
      "listitem",
    )[0];
    expect(row).toHaveTextContent("Data Engineer");
    expect(row).toHaveTextContent("Company not given");
    expect(row).toHaveTextContent("Location not given");
    expect(row).toHaveTextContent(/browser extension/i);
    expect(row).not.toHaveTextContent(/null|undefined/);
    const open = within(row).getByRole("link", { name: /open posting/i });
    expect(open).toHaveAttribute("href", "https://www.linkedin.com/jobs/view/1234567890");
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(row).queryByRole("link", { name: /view posting/i })).toBeNull();
    expect(within(row).getByRole("link", { name: /add a description/i })).toHaveAttribute(
      "href",
      "/captures/cap-alert",
    );
  });

  it("does not link a posting whose URLs are not http(s)", async () => {
    setup({
      sources: [source()],
      captures: [
        alertCapture({
          external_url: "javascript:alert(1)",
          source_url: "ftp://example.com/job",
          canonical_url: "javascript:alert(1)",
        }),
      ],
    });
    await ready();
    const row = within(screen.getByRole("region", { name: "Jobs to review" })).getAllByRole(
      "listitem",
    )[0];
    expect(within(row).queryByRole("link", { name: /open posting|view posting/i })).toBeNull();
    expect(within(row).getByRole("link", { name: /add a description/i })).toBeInTheDocument();
  });

  it("still lists alert rows when no board is on the watchlist", async () => {
    setup({ captures: [alertCapture()] });
    await ready();
    expect(screen.getByText("Data Engineer")).toBeInTheDocument();
  });

  it("mentions the alert check in the empty inbox", async () => {
    setup();
    await ready();
    const inbox = screen.getByRole("region", { name: "Jobs to review" });
    expect(within(inbox).getByText(/check job-alert emails/i)).toBeInTheDocument();
    expect(within(inbox).getByText(/add a company board/i)).toBeInTheDocument();
  });
});

describe("recent runs", () => {
  onTab("history");

  it("labels each run by its trigger, with its status in words", async () => {
    setup({
      sources: [source()],
      runs: [
        emptyRun({ id: "r1", trigger: "alert_check", started_at: "2025-03-04T10:00:00Z" }),
        emptyRun({ id: "r2", trigger: "import", started_at: "2025-03-03T10:00:00Z" }),
        emptyRun({
          id: "r3",
          trigger: "scheduled",
          status: "failed",
          started_at: "2025-03-02T10:00:00Z",
        }),
        emptyRun({ id: "r4", trigger: "manual", started_at: "2025-03-01T10:00:00Z" }),
      ],
    });
    await ready();
    const recent = within(screen.getByRole("tabpanel")).getByRole("list", { name: "Recent runs" });
    const items = within(recent).getAllByRole("listitem");
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent("Job-alert check");
    expect(items[1]).toHaveTextContent("Import");
    expect(items[2]).toHaveTextContent("Scheduled board check");
    expect(items[2]).toHaveTextContent(/stopped early/i);
    expect(items[3]).toHaveTextContent("Board check");
    expect(items[3]).toHaveTextContent(/completed/i);
    expect(recent).not.toHaveTextContent(/null/);
  });

  it("offers a retry when the history cannot be loaded", async () => {
    const { backend, user } = setup({ sources: [source()] }, (b) =>
      b.on("GET", /\/discovery\/runs$/, () => ({
        status: 500,
        body: { detail: "Database is busy" },
      })),
    );
    await ready();
    expect(within(screen.getByRole("tabpanel")).getByRole("alert")).toHaveTextContent(/could not load recent runs/i);
    const before = backend.callsTo("GET", /\/discovery\/runs$/).length;
    await user.click(within(screen.getByRole("tabpanel")).getByRole("button", { name: /reload recent runs/i }));
    expect(within(screen.getByRole("tabpanel")).getByRole("heading", { name: "Recent runs" })).toHaveFocus();
    await waitFor(() =>
      expect(backend.callsTo("GET", /\/discovery\/runs$/)).toHaveLength(before + 1),
    );
  });
});

describe("boards only the browser can read, and the cap", () => {
  const greenhouse = source();
  const workday = source({
    id: "src-wd",
    provider: "workday",
    board_token: "acme.wd5.myworkdayjobs.com/Careers",
    company_name: "Acme",
  });
  const result = (over: Record<string, unknown> = {}) => ({
    source_id: "src-1",
    provider: "greenhouse",
    board_token: "example-co",
    company_name: "Example Corp",
    fetched: 9,
    filtered_out: 2,
    duplicate: 0,
    created: 3,
    over_limit: 4,
    error_kind: null,
    error: null,
    ...over,
  });
  const runWithWorkday = () =>
    emptyRun({
      source_results: [
        result(),
        result({
          source_id: "src-wd",
          provider: "workday",
          company_name: "Acme",
          fetched: 0,
          filtered_out: 0,
          created: 0,
          over_limit: 0,
          error_kind: "needs_browser",
          error: "Read from the browser extension.",
        }),
      ],
      totals: { fetched: 9, filtered_out: 2, duplicate: 0, created: 3, over_limit: 4, sources: 2, errors: 1 },
    });

  const listeners: Array<(e: MessageEvent) => void> = [];
  afterEach(() => listeners.splice(0).forEach((l) => window.removeEventListener("message", l)));
  function fakeExtension(scan: Record<string, unknown>) {
    const asked: string[] = [];
    const listener = (event: MessageEvent) => {
      const data = event.data as { source?: string; type: string; id: string };
      if (data?.source !== "jobapply-app") return;
      asked.push(data.type);
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { source: "jobapply-extension", id: data.id, ok: true, data: data.type === "PING" ? {} : scan },
          source: window,
        }),
      );
    };
    window.addEventListener("message", listener);
    listeners.push(listener);
    return asked;
  }

  it("says how many boards it reads, and which through the extension", async () => {
    setup({ sources: [greenhouse, workday] });
    await ready();
    expect(
      within(runRegion()).getByText(/reads everything you have switched on: 1 company board and 1 board through the browser extension/i),
    ).toBeInTheDocument();
  });

  it("reads the Workday boards through the extension after the run", async () => {
    const asked = fakeExtension({ total: 1, listed: 6, created: 2, stopped: [], errors: [] });
    const { backend, user } = setup({ sources: [greenhouse, workday] });
    backend.on("POST", /^\/discovery\/run$/, () => ({ status: 201, body: runWithWorkday() }));
    await ready();
    await user.click(within(runRegion()).getByRole("button", { name: "Find new jobs" }));
    expect(
      await within(runRegion()).findByText(
        "Found 3 new jobs from 1 board. 4 more matching jobs wait for the next search. To add them all at once, raise the limit in Filters. The browser extension read 1 board and found 2 new jobs.",
      ),
    ).toBeInTheDocument();
    expect(asked.filter((type) => type !== "PING")).toEqual(["SCAN_WORKDAY_SOURCES"]);
    // This one does not say its version, as builds before 0.2 did not.
    expect(within(runRegion()).getByText(/^Browser extension 0\.1\.0\. This app has .*install it again/)).toBeInTheDocument();
    // A Workday board is not counted as an error in the table.
    const panel = await resultsPanel(user);
    expect(within(panel).getByRole("row", { name: /total/i })).toHaveTextContent("No errors");
  });

  it("reads the alert emails on every search, and says when Gmail needs connecting", async () => {
    const { backend, user } = setup({ sources: [greenhouse] });
    const read = emptyRun({ trigger: "alert_check", totals: { fetched: 9, filtered_out: 0, duplicate: 0, created: 7, over_limit: 0, sources: 1, errors: 0 } });
    let alerts: unknown = { run: read, error: null };
    backend.on("POST", /^\/discovery\/run$/, () => ({ status: 201, body: emptyRun({ source_results: [result()], totals: { fetched: 9, filtered_out: 2, duplicate: 0, created: 3, over_limit: 0, sources: 1, errors: 0 }, alerts }) }));
    await ready();
    const find = () => user.click(within(runRegion()).getByRole("button", { name: "Find new jobs" }));
    await find();
    expect(await within(runRegion()).findByText("Found 3 new jobs from 1 board. Your LinkedIn alert emails added 7 new jobs.")).toBeInTheDocument();
    alerts = { run: null, error: { status: 409, detail: { message: "no" } } };
    await find();
    expect(await within(runRegion()).findByText(/alert emails were not read: Gmail is not connected\. Connect it in Settings\./)).toBeInTheDocument();
  });

  it("names the boards with errors, their code and what to do", async () => {
    const { user } = setup({
      sources: [
        greenhouse,
        source({ id: "s-c", company_name: "Globex", last_error: "board not found (HTTP 404)" }),
        source({ id: "s-p", company_name: "Paused Co", enabled: false, last_error: "board not found (HTTP 404)" }),
        source({ id: "s-w", company_name: "Initech", provider: "workday", browser: true, last_error: "Workday turns programs away. The browser extension reads it." }),
      ],
    });
    await ready();
    const panel = within(screen.getByRole("region", { name: "Boards with errors" }));
    expect(panel.getByRole("heading", { name: "1 board with errors" })).toBeInTheDocument();
    expect(panel.getByText("HTTP 404")).toBeInTheDocument();
    expect(panel.getByText("Globex")).toBeInTheDocument();
    expect(panel.getByText(/Remove the board, or add/)).toBeInTheDocument();
    expect(panel.queryByText("Paused Co")).toBeNull();
    expect(panel.getByText(/Not read yet by the browser extension: Initech\./)).toBeInTheDocument();
    await user.click(panel.getByRole("button", { name: "Pause or remove boards" }));
    expect(screen.getByRole("tab", { name: /boards/i })).toHaveAttribute("aria-selected", "true");
  });

  it("does not count a resting search as something to read", async () => {
    setup({ sources: [greenhouse, source({ id: "s-j", provider: "jsearch", board_token: "il:devops", company_name: "devops", resting: true })] });
    await ready();
    expect(within(runRegion()).getByText(/Reads all 1 board you have switched on/)).toBeInTheDocument();
  });

  it("skips boards read in the last day, and reads them again when asked", async () => {
    const { backend, user } = setup({ sources: [source({ resting: true })] });
    backend.on("POST", /^\/discovery\/run$/, () => ({ status: 201, body: emptyRun({ source_results: [] }) }));
    await ready();
    const bar = within(runRegion());
    expect(bar.getByText(/1 board read in the last day is skipped\./)).toBeInTheDocument();
    await user.click(bar.getByRole("button", { name: "Find new jobs" }));
    expect(await bar.findByText("Every board was read in the last day, so none was read again.")).toBeInTheDocument();
    await user.click(bar.getByRole("button", { name: "Read it again now" }));
    await waitFor(() => expect(backend.callsTo("POST", /^\/discovery\/run$/).map((c) => c.body)).toEqual([{ again: false, alerts: true }, { again: true, alerts: true }]));
  });

  it("finds and adds the board of a company seen in alerts", async () => {
    const { backend, user } = setup({ sources: [greenhouse] });
    backend.on("GET", /^\/discovery\/unwatched-companies$/, () => ({ status: 200, body: [{ company: "Globex", jobs: 3, example: "MLOps Engineer" }] }));
    backend.on("POST", /^\/discovery\/find-board$/, () => ({ status: 200, body: [{ provider: "lever", board_token: "globex", jobs: 20, in_your_places: 4, examples: ["Data Engineer"] }] }));
    backend.on("POST", /^\/discovery\/sources$/, () => ({ status: 201, body: source({ id: "s-g", provider: "lever", board_token: "globex", company_name: "Globex" }) }));
    await ready();
    await openTab(user, /boards/i);
    await user.click(await screen.findByRole("button", { name: "Find the board of Globex" }));
    expect(await screen.findByText(/Lever: 20 jobs, 4 in your places\..*Data Engineer/)).toBeInTheDocument();
    await user.click(within(screen.getByRole("list", { name: "Companies you do not follow yet" })).getByRole("button", { name: "Add board" }));
    expect(await screen.findByText(/^Added Globex\./)).toBeInTheDocument();
    expect(backend.callsTo("POST", /^\/discovery\/sources$/)[0].body).toEqual({ provider: "lever", board_token: "globex", company_name: "Globex" });
    expect(within(screen.getByRole("list", { name: "Company boards" })).getByText("Globex")).toBeInTheDocument();
  });

  it("says how to read the Workday boards when the extension is not there", async () => {
    const { backend, user } = setup({ sources: [greenhouse, workday] });
    backend.on("POST", /^\/discovery\/run$/, () => ({ status: 201, body: runWithWorkday() }));
    await ready();
    await user.click(within(runRegion()).getByRole("button", { name: "Find new jobs" }));
    expect(
      await within(runRegion()).findByText(/1 board was not read: Workday and Microsoft answer only your browser\. Install or reload the browser extension/, undefined, { timeout: 3000 }),
    ).toBeInTheDocument();
  });
});
