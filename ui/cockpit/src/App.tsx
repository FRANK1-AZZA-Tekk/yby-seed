import { useCallback, useEffect, useState } from "react";
import { Circle } from "@phosphor-icons/react/dist/ssr/Circle";
import { fetchStatus, postWebhook, CockpitApiError } from "./api/cockpitClient";
import { readToken, writeToken } from "./api/token";
import type { CockpitAction, CockpitStatus } from "./api/types";
import { ActionsPanel } from "./components/ActionsPanel";
import { AuthTokenForm } from "./components/AuthTokenForm";
import { StatusPanel } from "./components/StatusPanel";

function errorMessage(err: unknown): string {
  if (err instanceof CockpitApiError) {
    return `${err.status}: ${err.message}`;
  }
  if (err instanceof TypeError) {
    return "Hub inacessível em 127.0.0.1 (proxy /api → :8000). UI local-first continua utilizável.";
  }
  if (err instanceof Error) return err.message;
  return "Falha desconhecida";
}

export default function App() {
  const [token, setToken] = useState(() => readToken());
  const [status, setStatus] = useState<CockpitStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [busy, setBusy] = useState<CockpitAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastDetail, setLastDetail] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setStatusLoading(true);
    setStatusError(null);
    try {
      const next = await fetchStatus(token);
      setStatus(next);
    } catch (err) {
      setStatus(null);
      setStatusError(errorMessage(err));
    } finally {
      setStatusLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const runAction = async (
    action: CockpitAction,
    payload: Record<string, unknown> = {},
  ) => {
    setBusy(action);
    setActionError(null);
    try {
      const res = await postWebhook(token, action, payload);
      setLastDetail(res.detail || `${res.action} ok`);
      await refresh();
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="yby-app">
      <header>
        <div className="yby-brand">YBY</div>
        <p className="yby-lede">
          Cockpit PhoneBox — Function over Form. Loopback only.
        </p>
      </header>

      <main>
        <div
          className="yby-banner"
          data-tone={statusError ? "warn" : "ok"}
          role="status"
        >
          <Circle size={12} weight="fill" aria-hidden />
          {statusError
            ? "Modo degradado: API local offline ou token inválido."
            : "Pronto · proxy /api → http://127.0.0.1:8000"}
        </div>

        <div className="yby-layout">
          <StatusPanel
            status={status}
            loading={statusLoading}
            error={statusError}
            onRefresh={() => void refresh()}
          />
          <div style={{ display: "grid", gap: 28 }}>
            <AuthTokenForm
              initialToken={token}
              onSave={(next) => {
                writeToken(next);
                setToken(next.trim());
              }}
            />
            <ActionsPanel
              busy={busy}
              lastDetail={lastDetail}
              error={actionError}
              onCapture={(note, title) =>
                runAction("capture_inbox", { note, title })
              }
              onReindex={() =>
                runAction("trigger_reindex", { force_reindex: false })
              }
              onMqtt={() =>
                runAction("publish_mqtt", {
                  mqtt_topic: "yby/cockpit/action",
                  mqtt_payload: {
                    event: "spa_ping",
                    ts: new Date().toISOString(),
                  },
                })
              }
            />
          </div>
        </div>
      </main>
    </div>
  );
}
