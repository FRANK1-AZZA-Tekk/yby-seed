import { ArrowsClockwise } from "@phosphor-icons/react/dist/ssr/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/ssr/CheckCircle";
import { WarningCircle } from "@phosphor-icons/react/dist/ssr/WarningCircle";
import { Button } from "@base-ui/react/button";
import type { CockpitStatus } from "../api/types";

const SERVICE_LABELS: Record<keyof CockpitStatus["services"], string> = {
  fastapi: "FastAPI",
  redis: "Redis",
  postgres_pgvector: "Postgres",
  mqtt: "MQTT",
};

interface StatusPanelProps {
  status: CockpitStatus | null;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
}

export function StatusPanel({
  status,
  loading,
  error,
  onRefresh,
}: StatusPanelProps) {
  const tone = status?.status === "ok" ? "ok" : "warn";

  return (
    <section className="yby-panel" aria-labelledby="c-status-title">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
        }}
      >
        <h2 id="c-status-title">C-STATUS</h2>
        <Button
          className="yby-btn"
          type="button"
          disabled={loading}
          onClick={onRefresh}
          aria-label="Atualizar status"
        >
          <ArrowsClockwise size={18} aria-hidden />
          Atualizar
        </Button>
      </div>

      {error ? (
        <p className="yby-error" role="alert">
          {error}
        </p>
      ) : null}

      {status ? (
        <>
          <div className="yby-status-row">
            <span className="yby-meta">Hub</span>
            <span className="yby-pill" data-tone={tone}>
              {status.status === "ok" ? (
                <>
                  <CheckCircle size={14} aria-hidden /> ok
                </>
              ) : (
                <>
                  <WarningCircle size={14} aria-hidden /> degraded
                </>
              )}
            </span>
          </div>

          {(
            Object.keys(SERVICE_LABELS) as Array<
              keyof CockpitStatus["services"]
            >
          ).map((key) => {
            const svc = status.services[key];
            const svcTone = svc.status === "up" ? "ok" : "warn";
            return (
              <div className="yby-status-row" key={key}>
                <span>{SERVICE_LABELS[key]}</span>
                <span className="yby-pill" data-tone={svcTone}>
                  {svc.status}
                  {svc.latency_ms != null ? ` · ${svc.latency_ms}ms` : ""}
                </span>
              </div>
            );
          })}

          <div className="yby-counts" aria-label="Contadores">
            <span>specs {status.yby_machine_specs_count}</span>
            <span>tasks {status.active_tasks}</span>
            <span>edge {status.pending_edge_events}</span>
            <span>chunks {status.indexed_chunks}</span>
          </div>
          <p className="yby-meta">{status.timestamp}</p>
        </>
      ) : !error ? (
        <p className="yby-meta">{loading ? "Carregando…" : "Sem dados"}</p>
      ) : null}
    </section>
  );
}
