import { authHeaders } from "./token";
import type {
  CockpitAction,
  CockpitStatus,
  CockpitWebhookResponse,
  FeedDecisionResponse,
  FeedItem,
  FeedListResponse,
} from "./types";

export class CockpitApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "CockpitApiError";
    this.status = status;
  }
}

async function parseError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    return JSON.stringify(body.detail ?? body);
  } catch {
    return res.statusText || `HTTP ${res.status}`;
  }
}

export async function fetchStatus(token: string): Promise<CockpitStatus> {
  const res = await fetch("/api/v1/cockpit/status", {
    method: "GET",
    headers: {
      Accept: "application/json",
      ...authHeaders(token),
    },
  });
  if (!res.ok) {
    throw new CockpitApiError(res.status, await parseError(res));
  }
  return (await res.json()) as CockpitStatus;
}

export async function postWebhook(
  token: string,
  action: CockpitAction,
  payload: Record<string, unknown> = {},
): Promise<CockpitWebhookResponse> {
  const res = await fetch("/api/v1/cockpit/webhook", {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...authHeaders(token),
    },
    body: JSON.stringify({ action, source: "cockpit-spa", ...payload }),
  });
  if (!res.ok) {
    throw new CockpitApiError(res.status, await parseError(res));
  }
  return (await res.json()) as CockpitWebhookResponse;
}

export async function fetchFeed(
  token: string,
  limit = 40,
): Promise<FeedListResponse> {
  const res = await fetch(`/api/v1/feed?limit=${limit}`, {
    method: "GET",
    headers: {
      Accept: "application/json",
      ...authHeaders(token),
    },
  });
  if (!res.ok) {
    throw new CockpitApiError(res.status, await parseError(res));
  }
  return (await res.json()) as FeedListResponse;
}

export async function approveFeedItem(
  token: string,
  itemId: string,
): Promise<FeedDecisionResponse> {
  const res = await fetch(`/api/v1/feed/${itemId}/approve`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...authHeaders(token),
    },
    body: JSON.stringify({}),
  });
  if (!res.ok) {
    throw new CockpitApiError(res.status, await parseError(res));
  }
  return (await res.json()) as FeedDecisionResponse;
}

export async function dismissFeedItem(
  token: string,
  itemId: string,
): Promise<FeedDecisionResponse> {
  const res = await fetch(`/api/v1/feed/${itemId}/dismiss`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      ...authHeaders(token),
    },
  });
  if (!res.ok) {
    throw new CockpitApiError(res.status, await parseError(res));
  }
  return (await res.json()) as FeedDecisionResponse;
}

/** Abre SSE local do Feed; retorna função de cleanup. */
export function subscribeFeedSse(
  token: string,
  onItem: (item: FeedItem) => void,
  onError?: (err: unknown) => void,
): () => void {
  const headers = authHeaders(token);
  const controller = new AbortController();
  void (async () => {
    try {
      const res = await fetch("/api/v1/feed/stream/sse", {
        method: "GET",
        headers: {
          Accept: "text/event-stream",
          ...headers,
        },
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        throw new CockpitApiError(res.status, await parseError(res));
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() ?? "";
        for (const chunk of chunks) {
          const lines = chunk.split("\n");
          let event = "message";
          let data = "";
          for (const line of lines) {
            if (line.startsWith("event:")) event = line.slice(6).trim();
            if (line.startsWith("data:")) data += line.slice(5).trim();
          }
          if (event === "feed" && data) {
            onItem(JSON.parse(data) as FeedItem);
          }
        }
      }
    } catch (err) {
      if ((err as { name?: string }).name === "AbortError") return;
      onError?.(err);
    }
  })();
  return () => controller.abort();
}
