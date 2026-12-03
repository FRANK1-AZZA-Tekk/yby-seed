import { authHeaders } from "./token";
import type {
  CockpitAction,
  CockpitStatus,
  CockpitWebhookResponse,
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
