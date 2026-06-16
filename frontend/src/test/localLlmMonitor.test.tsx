import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const { getLocalLlmDiagnosticsMock, getLocalLlmRequestDetailMock } = vi.hoisted(() => ({
  getLocalLlmDiagnosticsMock: vi.fn(),
  getLocalLlmRequestDetailMock: vi.fn(),
}));

vi.mock("../api", async () => {
  const actual = await vi.importActual<typeof import("../api")>("../api");
  return {
    ...actual,
    getLocalLlmDiagnostics: getLocalLlmDiagnosticsMock,
    getLocalLlmRequestDetail: getLocalLlmRequestDetailMock,
  };
});

import { LocalLlmMonitorPage } from "../pages/LocalLlmMonitorPage";
import { ProviderTracePanel } from "../components/ProviderTrace";

const activeRequest = {
  request_id: "abc12345-0000-0000-0000-000000000000",
  run_id: "run-1",
  step: "ats_keywords",
  provider: "local_ollama",
  model: "qwen3.5:9b",
  endpoint_host: "100.104.129.123:11434",
  endpoint_path: "/api/chat",
  status: "running",
  started_at: "2026-06-15T09:14:21Z",
  completed_at: null,
  elapsed_ms: 252000,
  configured_context_budget_tokens: 16000,
  usable_input_budget_tokens: 14800,
  estimated_input_tokens: 3842,
  requested_num_ctx: 16000,
  num_ctx_sent: true,
  num_predict: 384,
  temperature: 0,
  stream: true,
  server_reported_context_tokens: 262144,
  active_runner_context_tokens: null,
  context_trust_status: "unverified",
  time_to_first_chunk_ms: 32000,
  time_to_first_content_ms: null,
  prompt_eval_count: 3842,
  prompt_eval_duration_ms: 31200,
  eval_count: 187,
  eval_duration_ms: 66785,
  total_duration_ms: 98000,
  load_duration_ms: 10,
  tokens_per_second: 2.8,
  approx_thinking_chars: 2960,
  approx_thinking_tokens: 740,
  approx_generated_chars: 748,
  approx_generated_tokens: 187,
  thinking_detected: true,
  content_detected: false,
  last_chunk_at: "2026-06-15T09:18:32Z",
  fallback_used: false,
  fallback_reason: null,
  error: null,
  timeout_kind: null,
};

function snapshot(overrides = {}) {
  return {
    active_request: activeRequest,
    active_requests: [activeRequest],
    recent_requests: [activeRequest],
    recent_events: [
      {
        event_id: "event-1",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:53Z",
        message: "thinking stream started",
        kind: "info",
      },
      {
        event_id: "event-2",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:24:21Z",
        message: "generation_timeout; fallback used",
        kind: "fallback",
      },
    ],
    provider_degraded: [
      {
        run_id: "run-1",
        degraded: true,
        reason: "generation timed out",
        timeout_failures: 2,
        updated_at: "2026-06-15T09:24:22Z",
      },
    ],
    ...overrides,
  };
}

function renderMonitor() {
  return render(
    <MemoryRouter>
      <LocalLlmMonitorPage />
    </MemoryRouter>,
  );
}

describe("LocalLlmMonitorPage", () => {
  beforeEach(() => {
    getLocalLlmDiagnosticsMock.mockResolvedValue(snapshot());
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("displays the active request and live metrics", async () => {
    renderMonitor();

    expect(await screen.findByRole("heading", { name: "Local LLM Monitor" })).toBeInTheDocument();
    const active = screen.getByTestId("local-llm-active-request");
    expect(within(active).getByText("run-1")).toBeInTheDocument();
    expect(within(active).getByText("qwen3.5:9b")).toBeInTheDocument();
    expect(within(active).getByText("100.104.129.123:11434 /api/chat")).toBeInTheDocument();

    const options = screen.getByTestId("local-llm-request-options");
    expect(within(options).getByText("16000 tokens")).toBeInTheDocument();
    expect(within(options).getByText("3842 tokens")).toBeInTheDocument();
    expect(within(options).getByText("384")).toBeInTheDocument();

    const live = screen.getByTestId("local-llm-live-generation");
    expect(within(live).getByText("2.8")).toBeInTheDocument();
    // thinking-detected and content-detected flags
    expect(within(live).getByText("yes")).toBeInTheDocument();
    expect(within(live).getByText("no")).toBeInTheDocument();
  });

  it("shows separate thinking and content char/token rows in live generation", async () => {
    renderMonitor();

    const live = await screen.findByTestId("local-llm-live-generation");
    // Thinking counts (from approx_thinking_chars / approx_thinking_tokens)
    expect(within(live).getByText("2960")).toBeInTheDocument();
    expect(within(live).getByText("740")).toBeInTheDocument();
    // Content counts (from approx_generated_chars / approx_generated_tokens)
    expect(within(live).getByText("748")).toBeInTheDocument();
    expect(within(live).getByText("187")).toBeInTheDocument();
    // Labels are distinct
    expect(within(live).getByText("Thinking chars")).toBeInTheDocument();
    expect(within(live).getByText("Thinking tokens")).toBeInTheDocument();
    expect(within(live).getByText("Content chars")).toBeInTheDocument();
    expect(within(live).getByText("Content tokens")).toBeInTheDocument();
  });

  it("shows lifecycle state in live generation", async () => {
    renderMonitor();

    const live = await screen.findByTestId("local-llm-live-generation");
    // activeRequest: thinking_detected=true, content_detected=false, total_duration_ms=98000
    expect(within(live).getByText(/thinking started/)).toBeInTheDocument();
    expect(within(live).getByText(/final metrics recorded/)).toBeInTheDocument();
    // content started should NOT appear in lifecycle because content_detected=false
    const lifecycleRow = within(live).getByText("Lifecycle").closest(".monitor-field");
    expect(lifecycleRow?.textContent).not.toMatch(/content started/);
  });

  it("shows lifecycle with content started when content_detected is true", async () => {
    const withContent = {
      ...activeRequest,
      thinking_detected: true,
      content_detected: true,
      approx_thinking_chars: 1200,
      approx_thinking_tokens: 300,
      approx_generated_chars: 500,
      approx_generated_tokens: 125,
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({ active_request: withContent, active_requests: [withContent], recent_requests: [withContent] }),
    );
    renderMonitor();

    const live = await screen.findByTestId("local-llm-live-generation");
    expect(within(live).getByText(/thinking started.*content started/)).toBeInTheDocument();
  });

  it("shows the suitability warning when thinking detected but no content", async () => {
    // activeRequest has thinking_detected=true, content_detected=false, fallback_reason=null
    // the warning should still render using the default message
    renderMonitor();

    const active = await screen.findByTestId("local-llm-active-request");
    const warning = within(active).getByTestId("local-llm-suitability-warning");
    expect(warning).toBeInTheDocument();
    expect(warning).toHaveAttribute("role", "alert");
    expect(warning.textContent).toMatch(/model.*thinking.*content/i);
  });

  it("shows the backend suitability message when fallback_reason is set", async () => {
    const withWarning = {
      ...activeRequest,
      thinking_detected: true,
      content_detected: false,
      fallback_reason: "model emitted reasoning but no content; use a non-thinking model or lower the reasoning mode",
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({ active_request: withWarning, active_requests: [withWarning], recent_requests: [withWarning] }),
    );
    renderMonitor();

    const active = await screen.findByTestId("local-llm-active-request");
    const warning = within(active).getByTestId("local-llm-suitability-warning");
    expect(warning.textContent).toContain("model emitted reasoning but no content");
  });

  it("does not show suitability warning for a normal request with content", async () => {
    const normal = {
      ...activeRequest,
      thinking_detected: false,
      content_detected: true,
      approx_thinking_chars: 0,
      approx_thinking_tokens: 0,
      approx_generated_chars: 1200,
      approx_generated_tokens: 300,
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({ active_request: normal, active_requests: [normal], recent_requests: [normal] }),
    );
    renderMonitor();

    await screen.findByTestId("local-llm-active-request");
    expect(screen.queryByTestId("local-llm-suitability-warning")).not.toBeInTheDocument();
  });

  it("shows Thinking control, Transport status, and Output status in live generation", async () => {
    const withStatuses = {
      ...activeRequest,
      think_sent: true,
      transport_status: "completed",
      output_status: "content_valid",
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: withStatuses,
        active_requests: [withStatuses],
        recent_requests: [withStatuses],
      }),
    );
    renderMonitor();

    const live = await screen.findByTestId("local-llm-live-generation");
    expect(within(live).getByText("Thinking control")).toBeInTheDocument();
    expect(within(live).getByText("top-level think:false sent")).toBeInTheDocument();
    expect(within(live).getByText("Transport status")).toBeInTheDocument();
    expect(within(live).getByText("completed")).toBeInTheDocument();
    expect(within(live).getByText("Output status")).toBeInTheDocument();
    expect(within(live).getByText("content_valid")).toBeInTheDocument();
  });

  it("shows 'not sent' for Thinking control when think_sent is false", async () => {
    const withoutThink = {
      ...activeRequest,
      think_sent: false,
      transport_status: "completed",
      output_status: "thinking_only",
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: withoutThink,
        active_requests: [withoutThink],
        recent_requests: [withoutThink],
      }),
    );
    renderMonitor();

    const live = await screen.findByTestId("local-llm-live-generation");
    expect(within(live).getByText("not sent")).toBeInTheDocument();
    expect(within(live).getByText("thinking_only")).toBeInTheDocument();
  });

  it("shows task status and transport/output status in the recent requests table", async () => {
    const req = {
      ...activeRequest,
      status: "fallback",
      think_sent: false,
      transport_status: "completed",
      output_status: "thinking_only",
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: req,
        active_requests: [req],
        recent_requests: [req],
      }),
    );
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    expect(within(table).getByText("fallback")).toBeInTheDocument();
    expect(within(table).getByText("completed")).toBeInTheDocument();
    expect(within(table).getByText("thinking_only")).toBeInTheDocument();
    // The table header labels match the spec
    expect(within(table).getByText("Task status")).toBeInTheDocument();
    expect(within(table).getByText("Transport")).toBeInTheDocument();
    expect(within(table).getByText("Output")).toBeInTheDocument();
  });

  it("shows the suitability warning clearly for a thinking-only fallback", async () => {
    const thinkingOnly = {
      ...activeRequest,
      thinking_detected: true,
      content_detected: false,
      think_sent: false,
      transport_status: "completed",
      output_status: "thinking_only",
      status: "fallback",
      fallback_reason:
        "model emitted reasoning but no content; use Reasoning mode: off or increase num_predict",
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: thinkingOnly,
        active_requests: [thinkingOnly],
        recent_requests: [thinkingOnly],
      }),
    );
    renderMonitor();

    const active = await screen.findByTestId("local-llm-active-request");
    const warning = within(active).getByTestId("local-llm-suitability-warning");
    expect(warning).toHaveAttribute("role", "alert");
    expect(warning.textContent).toMatch(/reasoning mode/i);
  });

  it("deduplicates 'thinking stream started' per request_id even with different event_ids", async () => {
    const thinkingEvents = [
      {
        event_id: "chunk-event-1",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:53Z",
        message: "thinking stream started",
        kind: "info",
      },
      {
        event_id: "chunk-event-2",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:54Z",
        message: "thinking stream started",
        kind: "info",
      },
      {
        event_id: "chunk-event-3",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:55Z",
        message: "thinking stream started",
        kind: "info",
      },
    ];
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({ recent_events: thinkingEvents }),
    );
    renderMonitor();

    const timeline = await screen.findByTestId("local-llm-event-timeline");
    const items = within(timeline).getAllByText("thinking stream started");
    // Despite 3 events (all with different event_ids), only one is rendered.
    expect(items).toHaveLength(1);
  });

  it("deduplicates events with the same event_id in the timeline", async () => {
    const dupeEvents = [
      {
        event_id: "event-1",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:53Z",
        message: "thinking stream started",
        kind: "info",
      },
      // duplicate of event-1
      {
        event_id: "event-1",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:14:53Z",
        message: "thinking stream started",
        kind: "info",
      },
      {
        event_id: "event-2",
        request_id: activeRequest.request_id,
        run_id: "run-1",
        step: "ats_keywords",
        created_at: "2026-06-15T09:24:21Z",
        message: "content stream started",
        kind: "info",
      },
    ];
    getLocalLlmDiagnosticsMock.mockResolvedValue(snapshot({ recent_events: dupeEvents }));
    renderMonitor();

    const timeline = await screen.findByTestId("local-llm-event-timeline");
    const items = within(timeline).getAllByText("thinking stream started");
    expect(items).toHaveLength(1);
  });

  it("renders events, fallback, and degraded state without raw secrets", async () => {
    renderMonitor();

    const timeline = await screen.findByTestId("local-llm-event-timeline");
    expect(within(timeline).getByText("thinking stream started")).toBeInTheDocument();
    expect(within(timeline).getByText("generation_timeout; fallback used")).toBeInTheDocument();
    expect(screen.getByTestId("local-llm-degraded")).toHaveTextContent(
      "local provider marked degraded after 2 timeout failures",
    );
    expect(screen.queryByText(/raw prompt/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/api key/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/private reasoning/i)).not.toBeInTheDocument();
  });

  it("does not show 'succeeded' as task status for a truncation-fallback request", async () => {
    const fallbackReq = {
      ...activeRequest,
      status: "fallback",
      transport_status: "completed",
      output_status: "output_truncated",
      done_reason: "length",
      fallback_used: true,
    };
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: fallbackReq,
        active_requests: [fallbackReq],
        recent_requests: [fallbackReq],
      }),
    );
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    expect(within(table).queryByText("succeeded")).not.toBeInTheDocument();
    expect(within(table).getByText("fallback")).toBeInTheDocument();
    expect(within(table).getByText("output_truncated")).toBeInTheDocument();
  });
});

describe("LocalLlmMonitorPage — request detail drawer (task 163)", () => {
  const truncatedRequest = {
    ...activeRequest,
    status: "fallback",
    transport_status: "completed",
    output_status: "output_truncated",
    done_reason: "length",
    eval_count: 256,
    num_predict: 256,
    fallback_used: true,
    fallback_reason: "local output truncated at num_predict=256; deterministic fallback used",
    content_preview_head: '{"key": "value start',
    content_preview_tail: 'end of content"}',
  };

  beforeEach(() => {
    getLocalLlmDiagnosticsMock.mockResolvedValue(
      snapshot({
        active_request: truncatedRequest,
        active_requests: [truncatedRequest],
        recent_requests: [truncatedRequest],
      }),
    );
    getLocalLlmRequestDetailMock.mockResolvedValue(truncatedRequest);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("opens the request detail drawer when the request ID button is clicked", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    expect(await screen.findByTestId("local-llm-request-detail-drawer")).toBeInTheDocument();
  });

  it("shows request options and metrics in the detail drawer", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    const drawer = await screen.findByTestId("local-llm-request-detail-drawer");
    await screen.findByText(truncatedRequest.request_id);
    expect(within(drawer).getByText("Request ID")).toBeInTheDocument();
    expect(within(drawer).getByText("output_truncated")).toBeInTheDocument();
    expect(within(drawer).getByText("Fallback reason")).toBeInTheDocument();
    expect(within(drawer).getByText(
      "local output truncated at num_predict=256; deterministic fallback used",
    )).toBeInTheDocument();
  });

  it("shows done reason and eval/limit in the detail drawer", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    const drawer = await screen.findByTestId("local-llm-request-detail-drawer");
    await screen.findByText(truncatedRequest.request_id);
    expect(within(drawer).getByText("Done reason")).toBeInTheDocument();
    expect(within(drawer).getByText("length")).toBeInTheDocument();
    expect(within(drawer).getByText("Eval count")).toBeInTheDocument();
    // eval_count=256 and num_predict=256
    expect(within(drawer).getAllByText("256").length).toBeGreaterThanOrEqual(1);
    expect(within(drawer).getByText("num_predict")).toBeInTheDocument();
  });

  it("shows a truncation warning in the detail drawer when output is truncated", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    const warning = await screen.findByTestId("local-llm-truncation-warning");
    expect(warning).toHaveAttribute("role", "alert");
    expect(warning.textContent).toMatch(/truncated/i);
    expect(warning.textContent).toMatch(/length/);
  });

  it("shows generated content preview collapsed by default", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    const preview = await screen.findByTestId("local-llm-content-preview");
    expect(preview.tagName.toLowerCase()).toBe("details");
    expect(preview).not.toHaveAttribute("open");
  });

  it("does not show raw prompt or API key in the detail drawer", async () => {
    const user = userEvent.setup();
    renderMonitor();

    const table = await screen.findByTestId("local-llm-recent-requests");
    await user.click(within(table).getByTestId("local-llm-request-id-btn"));

    await screen.findByTestId("local-llm-request-detail-drawer");
    await screen.findByText(truncatedRequest.request_id);
    expect(screen.queryByText(/raw prompt/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/api.?key/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/authorization/i)).not.toBeInTheDocument();
  });
});

describe("ProviderTracePanel diagnostics link", () => {
  it("links local fallback rows to the monitor", () => {
    render(
      <MemoryRouter>
        <ProviderTracePanel
          trace={[
            {
              step: "ats_keywords",
              label: "ATS keywords",
              provider: "ollama",
              provider_label: "Ollama",
              model: "qwen3.5:9b",
              status: "fallback",
              fallback_used: true,
              warning: "Local LLM step fell back to deterministic extractor: generation timeout",
              details: { diagnostic_request_id: "abc12345-0000" },
            },
          ]}
        />
      </MemoryRouter>,
    );

    // task 163: the link now embeds the request ID in the URL so the monitor
    // opens the detail drawer directly.
    const link = screen.getByRole("link", { name: /open local llm diagnostics/i });
    expect(link).toHaveAttribute("href", expect.stringContaining("/admin/local-llm"));
    expect(link).toHaveAttribute("href", expect.stringContaining("abc12345-0000"));
  });
});
