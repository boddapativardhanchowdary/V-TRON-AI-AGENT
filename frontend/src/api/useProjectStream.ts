import { useEffect, useState } from "react";

export interface SseLiveEvent {
  event_id: string;
  event_type: string;
  project_id: string | null;
  execution_run_id?: string | null;
  crawl_session_id?: string | null;
  timestamp: string;
  payload: Record<string, unknown>;
}

const KNOWN_EVENTS = [
  "run.status",
  "agent.stage",
  "step.started",
  "step.completed",
  "screenshot.captured",
  "log.entry",
  "metrics.updated",
  "bug.detected",
  "approval.requested",
  "budget.warning",
  "diff.detected",
  "report.ready",
  "system.kill_switch",
] as const;

export type SseConnectionState = "idle" | "connecting" | "open" | "reconnecting" | "closed";

interface UseProjectStreamOptions {
  projectId: string | null;
  enabled: boolean;
  onEvent: (event: SseLiveEvent) => void;
}

/**
 * Connects to GET /api/projects/{project_id}/stream using EventSource with HttpOnly cookie auth.
 * Never passes tokens in query strings; browser automatically sends Last-Event-ID on reconnect.
 */
export function useProjectStream({ projectId, enabled, onEvent }: UseProjectStreamOptions) {
  const [connectionState, setConnectionState] = useState<SseConnectionState>("idle");
  const [lastEventId, setLastEventId] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled || !projectId || typeof EventSource === "undefined") {
      setConnectionState("idle");
      return;
    }

    const url = `/api/projects/${encodeURIComponent(projectId)}/stream`;
    setConnectionState("connecting");
    const source = new EventSource(url, { withCredentials: true });

    const handleOpen = () => setConnectionState("open");
    const handleError = () => {
      if (source.readyState === EventSource.CLOSED) {
        setConnectionState("closed");
      } else {
        setConnectionState("reconnecting");
      }
    };

    const handleNamedEvent = (rawEvent: Event) => {
      const msg = rawEvent as MessageEvent<string>;
      if (!msg.data) return;
      try {
        const parsed = JSON.parse(msg.data) as SseLiveEvent;
        if (!parsed || typeof parsed !== "object" || parsed.payload === null || typeof parsed.payload !== "object") {
          return;
        }
        if (msg.lastEventId) {
          setLastEventId(msg.lastEventId);
        } else if (parsed.event_id) {
          setLastEventId(parsed.event_id);
        }
        onEvent(parsed);
      } catch {
        // Ignore malformed SSE payloads cleanly
      }
    };

    source.addEventListener("open", handleOpen);
    source.addEventListener("error", handleError);
    for (const evtName of KNOWN_EVENTS) {
      source.addEventListener(evtName, handleNamedEvent);
    }

    return () => {
      source.removeEventListener("open", handleOpen);
      source.removeEventListener("error", handleError);
      for (const evtName of KNOWN_EVENTS) {
        source.removeEventListener(evtName, handleNamedEvent);
      }
      source.close();
      setConnectionState("closed");
    };
  }, [projectId, enabled, onEvent]);

  return { connectionState, lastEventId };
}
