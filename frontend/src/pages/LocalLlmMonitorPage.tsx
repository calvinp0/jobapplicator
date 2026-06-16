import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { getLocalLlmDiagnostics, getLocalLlmRequestDetail } from "../api";
import type {
  LocalLlmDiagnosticEvent,
  LocalLlmDiagnosticRecord,
  LocalLlmDiagnosticsSnapshot,
} from "../api";
import { EmptyState, PageHeader, SectionCard, StatusBadge } from "../components/ui";
import type { StatusBadgeVariant } from "../components/ui/StatusBadge";

export const LOCAL_LLM_MONITOR_POLL_MS = 2000;

function formatTime(value?: string | null): string {
  if (!value) return "unknown";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "unknown";
  return date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatDuration(ms?: number | null): string {
  if (ms == null) return "unknown";
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function yesNo(value: boolean): string {
  return value ? "yes" : "no";
}

function valueOrUnknown(value: unknown, suffix = ""): string {
  if (value === null || value === undefined || value === "") return "unknown";
  return `${value}${suffix}`;
}

function statusVariant(status: string): StatusBadgeVariant {
  if (status === "running") return "running";
  if (status === "succeeded") return "completed";
  if (status === "failed") return "failed";
  if (status.includes("fallback") || status.includes("degraded")) return "pending";
  return "default";
}

function lifecycleLabel(request: LocalLlmDiagnosticRecord): string {
  const phases: string[] = [];
  if (request.thinking_detected) phases.push("thinking started");
  if (request.content_detected) phases.push("content started");
  if (request.total_duration_ms != null || request.eval_count > 0) phases.push("final metrics recorded");
  return phases.length > 0 ? phases.join(" → ") : "—";
}

function thinkingControlLabel(request: LocalLlmDiagnosticRecord | null): string {
  if (!request) return "unknown";
  return request.think_sent ? "top-level think:false sent" : "not sent";
}

function transportStatusLabel(record: LocalLlmDiagnosticRecord | null): string {
  return record?.transport_status ?? "unknown";
}

function outputStatusLabel(record: LocalLlmDiagnosticRecord | null): string {
  return record?.output_status ?? "unknown";
}

function SuitabilityWarning({ request }: { request: LocalLlmDiagnosticRecord | null }) {
  if (!request || !request.thinking_detected || request.content_detected) return null;
  const message =
    request.fallback_reason ??
    request.error ??
    "model is emitting thinking but no content; use a non-thinking model or lower the reasoning mode";
  return (
    <div
      className="monitor-suitability-warning"
      role="alert"
      data-testid="local-llm-suitability-warning"
    >
      <strong>Model suitability warning:</strong> {message}
    </div>
  );
}

function FieldList({ rows }: { rows: Array<[string, string]> }) {
  return (
    <dl className="monitor-fields">
      {rows.map(([label, value]) => (
        <div key={label} className="monitor-field">
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function ActiveRequest({ request }: { request: LocalLlmDiagnosticRecord | null }) {
  if (!request) {
    return (
      <SectionCard title="Active request" data-testid="local-llm-active-request">
        <EmptyState
          title="No active local LLM request"
          description="The next local preflight call will appear here while it is running."
        />
      </SectionCard>
    );
  }
  return (
    <SectionCard
      title="Active request"
      actions={<StatusBadge variant={statusVariant(request.status)}>{request.status}</StatusBadge>}
      data-testid="local-llm-active-request"
    >
      <SuitabilityWarning request={request} />
      <FieldList
        rows={[
          ["Run", request.run_id ?? "unknown"],
          ["Step", request.step ?? "unknown"],
          ["Provider", request.provider],
          ["Model", request.model],
          ["Endpoint", `${request.endpoint_host} ${request.endpoint_path}`],
          ["Started", formatTime(request.started_at)],
          ["Elapsed", formatDuration(request.elapsed_ms)],
          ["Status", request.status],
        ]}
      />
    </SectionCard>
  );
}

function RequestOptions({ request }: { request: LocalLlmDiagnosticRecord | null }) {
  return (
    <SectionCard title="Request options" data-testid="local-llm-request-options">
      <FieldList
        rows={[
          ["Configured budget", valueOrUnknown(request?.configured_context_budget_tokens, " tokens")],
          ["Estimated input", valueOrUnknown(request?.estimated_input_tokens, " tokens")],
          ["Requested num_ctx", valueOrUnknown(request?.requested_num_ctx)],
          ["num_predict", valueOrUnknown(request?.num_predict)],
          ["Temperature", valueOrUnknown(request?.temperature)],
          ["Stream", request ? yesNo(request.stream) : "unknown"],
        ]}
      />
    </SectionCard>
  );
}

function LiveGeneration({ request }: { request: LocalLlmDiagnosticRecord | null }) {
  const lastTokenAge = useMemo(() => {
    if (!request?.last_chunk_at) return "unknown";
    const ageMs = Date.now() - new Date(request.last_chunk_at).getTime();
    if (Number.isNaN(ageMs)) return "unknown";
    return `${Math.max(0, ageMs / 1000).toFixed(1)}s`;
  }, [request]);
  return (
    <SectionCard title="Live generation" data-testid="local-llm-live-generation">
      <FieldList
        rows={[
          ["Thinking control", thinkingControlLabel(request)],
          ["Transport status", transportStatusLabel(request)],
          ["Output status", outputStatusLabel(request)],
          [
            "Prompt eval",
            request?.prompt_eval_count
              ? `done / ${request.prompt_eval_count} tokens / ${formatDuration(request.prompt_eval_duration_ms)}`
              : "pending",
          ],
          ["Lifecycle", request ? lifecycleLabel(request) : "unknown"],
          ["Thinking chars", `${request?.approx_thinking_chars ?? 0}`],
          ["Thinking tokens", `${request?.approx_thinking_tokens ?? 0}`],
          ["Content chars", `${request?.approx_generated_chars ?? 0}`],
          ["Content tokens", `${request?.approx_generated_tokens ?? 0}`],
          ["Tokens/sec", valueOrUnknown(request?.tokens_per_second)],
          ["Thinking detected", request ? yesNo(request.thinking_detected) : "unknown"],
          ["Content detected", request ? yesNo(request.content_detected) : "unknown"],
          ["Last token age", lastTokenAge],
        ]}
      />
    </SectionCard>
  );
}

function ServerContext({ request }: { request: LocalLlmDiagnosticRecord | null }) {
  return (
    <SectionCard title="Server / context" data-testid="local-llm-server-context">
      <FieldList
        rows={[
          [
            "Server-reported max context",
            valueOrUnknown(request?.server_reported_context_tokens, " tokens"),
          ],
          ["Requested num_ctx", valueOrUnknown(request?.requested_num_ctx)],
          [
            "Active runner context",
            valueOrUnknown(request?.active_runner_context_tokens, " tokens"),
          ],
          ["Trust status", request?.context_trust_status ?? "unverified"],
          ["Manual check", "run `ollama ps` on the Ollama server"],
        ]}
      />
    </SectionCard>
  );
}

function EventTimeline({ events }: { events: LocalLlmDiagnosticEvent[] }) {
  const deduped = useMemo(() => {
    const seen = new Set<string>();
    // Additionally deduplicate "thinking stream started" per (request_id) so a
    // model that emits many thinking chunks doesn't flood the timeline (task 153).
    const thinkingStartedSeen = new Set<string | null>();
    return events.filter((e) => {
      if (seen.has(e.event_id)) return false;
      seen.add(e.event_id);
      if (e.message === "thinking stream started") {
        const key = e.request_id ?? "__global__";
        if (thinkingStartedSeen.has(key)) return false;
        thinkingStartedSeen.add(key);
      }
      return true;
    });
  }, [events]);
  return (
    <SectionCard title="Event timeline" data-testid="local-llm-event-timeline">
      {deduped.length === 0 ? (
        <EmptyState title="No diagnostic events yet" />
      ) : (
        <ol className="monitor-events">
          {deduped.slice(0, 30).map((event) => (
            <li key={event.event_id}>
              <time>{formatTime(event.created_at)}</time>
              <span>{event.message}</span>
            </li>
          ))}
        </ol>
      )}
    </SectionCard>
  );
}

function isTruncated(record: LocalLlmDiagnosticRecord): boolean {
  return record.output_status === "output_truncated" || record.done_reason === "length";
}

function ContentPreview({ record }: { record: LocalLlmDiagnosticRecord }) {
  const head = record.content_preview_head;
  const tail = record.content_preview_tail;
  if (!head && !tail) return null;
  return (
    <details className="monitor-content-preview" data-testid="local-llm-content-preview">
      <summary>Generated output preview</summary>
      {head ? (
        <pre className="monitor-preview-block monitor-preview-head">{head}</pre>
      ) : null}
      {tail && tail !== head ? (
        <>
          <p className="monitor-preview-ellipsis">… (truncated) …</p>
          <pre className="monitor-preview-block monitor-preview-tail">{tail}</pre>
        </>
      ) : null}
    </details>
  );
}

function RequestDetailDrawer({
  requestId,
  onClose,
}: {
  requestId: string;
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<LocalLlmDiagnosticRecord | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setDetail(null);
    setLoadError(null);
    getLocalLlmRequestDetail(requestId)
      .then((d) => { if (!cancelled) setDetail(d); })
      .catch((err) => { if (!cancelled) setLoadError(err instanceof Error ? err.message : "Failed to load"); });
    return () => { cancelled = true; };
  }, [requestId]);

  return (
    <div className="monitor-detail-drawer" data-testid="local-llm-request-detail-drawer">
      <div className="monitor-detail-header">
        <span className="monitor-detail-title">Request detail</span>
        <button
          type="button"
          className="monitor-detail-close"
          aria-label="Close"
          onClick={onClose}
        >
          ✕
        </button>
      </div>
      {loadError ? (
        <p role="alert" className="form-error">{loadError}</p>
      ) : !detail ? (
        <p>Loading…</p>
      ) : (
        <div className="monitor-detail-body">
          {isTruncated(detail) ? (
            <div
              className="monitor-truncation-warning"
              role="alert"
              data-testid="local-llm-truncation-warning"
            >
              <strong>Output truncated:</strong> the model reached the output token
              limit (done_reason={detail.done_reason ?? "length"}).
              Increase the per-step budget in Local LLM Settings.
            </div>
          ) : null}
          <FieldList
            rows={[
              ["Request ID", detail.request_id],
              ["Run", detail.run_id ?? "—"],
              ["Step", detail.step ?? "—"],
              ["Task status", detail.status],
              ["Transport", detail.transport_status],
              ["Output status", detail.output_status],
              ["Done reason", detail.done_reason ?? "—"],
              ["Eval count", `${detail.eval_count}`],
              ["num_predict", valueOrUnknown(detail.num_predict)],
              ["Fallback used", yesNo(detail.fallback_used)],
              ["Fallback reason", detail.fallback_reason ?? "—"],
              ["Error", detail.error ?? "—"],
            ]}
          />
          <ContentPreview record={detail} />
        </div>
      )}
    </div>
  );
}

function RecentRequests({
  requests,
  onSelectRequest,
}: {
  requests: LocalLlmDiagnosticRecord[];
  onSelectRequest: (requestId: string) => void;
}) {
  return (
    <SectionCard title="Recent local LLM requests" data-testid="local-llm-recent-requests">
      {requests.length === 0 ? (
        <EmptyState title="No recent local LLM requests" />
      ) : (
        <div className="monitor-table-wrap">
          <table className="monitor-table">
            <thead>
              <tr>
                <th>Started</th>
                <th>Run</th>
                <th>Step</th>
                <th>Task status</th>
                <th>Transport</th>
                <th>Output</th>
                <th>Done reason</th>
                <th>Eval / limit</th>
                <th>think:false</th>
                <th>Thinking</th>
                <th>Content</th>
                <th>Request</th>
              </tr>
            </thead>
            <tbody>
              {requests.slice(0, 20).map((request) => (
                <tr key={request.request_id} className={isTruncated(request) ? "monitor-row-truncated" : ""}>
                  <td>{formatTime(request.started_at)}</td>
                  <td>{request.run_id ?? "unknown"}</td>
                  <td>{request.step ?? "unknown"}</td>
                  <td>{request.status}</td>
                  <td>{request.transport_status ?? "—"}</td>
                  <td>{request.output_status ?? "—"}</td>
                  <td>{request.done_reason ?? "—"}</td>
                  <td>
                    {request.eval_count > 0
                      ? `${request.eval_count}${request.num_predict != null ? ` / ${request.num_predict}` : ""}`
                      : "—"}
                  </td>
                  <td>{yesNo(request.think_sent ?? false)}</td>
                  <td>{yesNo(request.thinking_detected)}</td>
                  <td>{yesNo(request.content_detected)}</td>
                  <td className="mono">
                    <button
                      type="button"
                      className="monitor-request-id-btn"
                      onClick={() => onSelectRequest(request.request_id)}
                      data-testid="local-llm-request-id-btn"
                    >
                      {request.request_id.slice(0, 8)}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </SectionCard>
  );
}

function DegradedState({
  snapshot,
}: {
  snapshot: LocalLlmDiagnosticsSnapshot;
}) {
  if (snapshot.provider_degraded.length === 0) return null;
  return (
    <SectionCard title="Provider degraded state" data-testid="local-llm-degraded">
      <ul className="monitor-degraded">
        {snapshot.provider_degraded.map((item) => (
          <li key={`${item.run_id ?? "global"}-${item.updated_at}`}>
            local provider marked degraded after {item.timeout_failures} timeout failures
            {item.reason ? `: ${item.reason}` : ""}
          </li>
        ))}
      </ul>
    </SectionCard>
  );
}

export function LocalLlmMonitorPage() {
  const [snapshot, setSnapshot] = useState<LocalLlmDiagnosticsSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const location = useLocation();
  const navigate = useNavigate();

  // ?request=<request_id> opens the detail drawer on load (e.g. from ProviderTrace).
  const drawerRequestId = useMemo(() => {
    const params = new URLSearchParams(location.search);
    return params.get("request");
  }, [location.search]);

  function openDrawer(requestId: string) {
    navigate(`?request=${encodeURIComponent(requestId)}`, { replace: true });
  }

  function closeDrawer() {
    navigate("", { replace: true });
  }

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const next = await getLocalLlmDiagnostics();
        if (cancelled) return;
        setSnapshot(next);
        setError(null);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load diagnostics");
      }
    }
    void load();
    const id = setInterval(load, LOCAL_LLM_MONITOR_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  const active = snapshot?.active_request ?? null;
  const selected = active ?? snapshot?.recent_requests[0] ?? null;

  return (
    <div className="local-llm-monitor-page">
      <PageHeader
        title="Local LLM Monitor"
        description="Live diagnostics for experimental local LLM preflight requests."
        actions={<Link to="/settings">Local LLM settings</Link>}
      />
      {error ? <p role="alert" className="form-error">{error}</p> : null}
      <div className="monitor-grid">
        <ActiveRequest request={active} />
        <RequestOptions request={selected} />
        <LiveGeneration request={selected} />
        <ServerContext request={selected} />
      </div>
      {snapshot ? (
        <>
          <DegradedState snapshot={snapshot} />
          <EventTimeline events={snapshot.recent_events} />
          <RecentRequests
            requests={snapshot.recent_requests}
            onSelectRequest={openDrawer}
          />
        </>
      ) : null}
      {drawerRequestId ? (
        <RequestDetailDrawer requestId={drawerRequestId} onClose={closeDrawer} />
      ) : null}
    </div>
  );
}
