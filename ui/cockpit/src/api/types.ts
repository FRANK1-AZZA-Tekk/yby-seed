export type ServiceState = "up" | "down" | "unconfigured";

export interface ServiceHealth {
  status: ServiceState;
  latency_ms: number | null;
  detail: string;
}

export interface CockpitStatus {
  status: "ok" | "degraded";
  timestamp: string;
  services: {
    fastapi: ServiceHealth;
    redis: ServiceHealth;
    postgres_pgvector: ServiceHealth;
    mqtt: ServiceHealth;
  };
  yby_machine_specs_count: number;
  active_tasks: number;
  pending_edge_events: number;
  indexed_chunks: number;
}

export type CockpitAction =
  | "capture_inbox"
  | "trigger_reindex"
  | "publish_mqtt";

export interface CockpitWebhookResponse {
  ok: boolean;
  action: CockpitAction;
  detail: string;
  data: Record<string, unknown>;
}
