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
  supervisor_quarantined_count?: number;
  supervisor_pending_approvals_count?: number;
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

export type FeedCategory =
  | "telemetry"
  | "agent_suggestion"
  | "background_task"
  | "alert";

export type FeedItemStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "approved"
  | "dismissed"
  | "done"
  | "failed"
  | "reverted";

export interface FeedItem {
  id: string;
  timestamp: string;
  source_node: string;
  category: FeedCategory;
  summary: string;
  action_payload: Record<string, unknown>;
  status: FeedItemStatus;
  topic: string | null;
  result: Record<string, unknown>;
}

export interface FeedListResponse {
  items: FeedItem[];
  total: number;
}

export interface FeedDecisionResponse {
  ok: boolean;
  item: FeedItem;
  detail: string;
}
