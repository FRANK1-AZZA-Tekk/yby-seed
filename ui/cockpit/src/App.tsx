import { useCallback, useEffect, useState } from "react";
import { Circle } from "@phosphor-icons/react/dist/ssr/Circle";
import {
  approveFeedItem,
  dismissFeedItem,
  fetchFeed,
  fetchStatus,
  postWebhook,
  subscribeFeedSse,
  CockpitApiError,
} from "./api/cockpitClient";
import { readToken, writeToken } from "./api/token";
import type { CockpitAction, CockpitStatus, FeedItem } from "./api/types";
import { ActionsPanel } from "./components/ActionsPanel";
import { AuthTokenForm } from "./components/AuthTokenForm";
import { FeedPanel } from "./components/FeedPanel";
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

function upsertFeedItem(prev: FeedItem[], next: FeedItem): FeedItem[] {
  const without = prev.filter((item) => item.id !== next.id);
  return [next, ...without].slice(0, 40);
}

export default function App() {
  const [token, setToken] = useState(() => readToken());
  const [status, setStatus] = useState<CockpitStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [busy, setBusy] = useState<CockpitAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastDetail, setLastDetail] = useState<string | null>(null);
  const [feedItems, setFeedItems] = useState<FeedItem[]>([]);
  const [feedLoading, setFeedLoading] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(null);
  const [feedBusyId, setFeedBusyId] = useState<string | null>(null);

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

  const refreshFeed = useCallback(async () => {
    setFeedLoading(true);
    setFeedError(null);
    try {
      const next = await fetchFeed(token);
      setFeedItems(next.items);
    } catch (err) {
      setFeedError(errorMessage(err));
    } finally {
      setFeedLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    void refreshFeed();
  }, [refreshFeed]);

  useEffect(() => {
    const stop = subscribeFeedSse(
      token,
      (item) => setFeedItems((prev) => upsertFeedItem(prev, item)),
      () => {
        /* SSE opcional — polling via refreshFeed permanece */
      },
    );
    const timer = window.setInterval(() => {
      void refreshFeed();
    }, 15000);
    return () => {
      stop();
      window.clearInterval(timer);
    };
  }, [token, refreshFeed]);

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

  const onApproveFeed = async (id: string) => {
    setFeedBusyId(id);
    setFeedError(null);
    try {
      const res = await approveFeedItem(token, id);
      setFeedItems((prev) => upsertFeedItem(prev, res.item));
      setLastDetail(res.detail);
    } catch (err) {
      setFeedError(errorMessage(err));
    } finally {
      setFeedBusyId(null);
    }
  };

  const onDismissFeed = async (id: string) => {
    setFeedBusyId(id);
    setFeedError(null);
    try {
      const res = await dismissFeedItem(token, id);
      setFeedItems((prev) => upsertFeedItem(prev, res.item));
      setLastDetail(res.detail);
    } catch (err) {
      setFeedError(errorMessage(err));
    } finally {
      setFeedBusyId(null);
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
          <div className="yby-stack">
            <StatusPanel
              status={status}
              loading={statusLoading}
              error={statusError}
              onRefresh={() => void refresh()}
            />
            <FeedPanel
              items={feedItems}
              loading={feedLoading}
              error={feedError}
              busyId={feedBusyId}
              onRefresh={() => void refreshFeed()}
              onApprove={(id) => void onApproveFeed(id)}
              onDismiss={(id) => void onDismissFeed(id)}
            />
          </div>
          <div className="yby-stack">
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
