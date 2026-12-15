import { Check } from "@phosphor-icons/react/dist/ssr/Check";
import { X } from "@phosphor-icons/react/dist/ssr/X";
import type { FeedItem } from "../api/types";

type Props = {
  items: FeedItem[];
  loading: boolean;
  error: string | null;
  busyId: string | null;
  onRefresh: () => void;
  onApprove: (id: string) => void;
  onDismiss: (id: string) => void;
};

function formatTs(iso: string): string {
  try {
    return new Date(iso).toLocaleString("pt-BR", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      day: "2-digit",
      month: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function FeedPanel({
  items,
  loading,
  error,
  busyId,
  onRefresh,
  onApprove,
  onDismiss,
}: Props) {
  return (
    <section className="yby-panel" aria-labelledby="feed-heading">
      <div className="yby-panel-head">
        <h2 id="feed-heading" className="yby-meta">
          C-FEED
        </h2>
        <button
          type="button"
          className="yby-btn yby-btn-ghost"
          onClick={onRefresh}
          disabled={loading}
        >
          Atualizar feed
        </button>
      </div>

      {error ? (
        <p className="yby-error" role="alert">
          {error}
        </p>
      ) : null}

      {loading && items.length === 0 ? (
        <p className="yby-muted">Carregando feed…</p>
      ) : null}

      {!loading && items.length === 0 && !error ? (
        <p className="yby-muted">Nenhum card no feed local.</p>
      ) : null}

      <ul className="yby-feed-list">
        {items.map((item) => {
          const awaiting =
            item.status === "awaiting_approval" || item.status === "pending";
          return (
            <li key={item.id} className="yby-feed-card" data-status={item.status}>
              <div className="yby-feed-card-meta">
                <span className="yby-meta">{item.source_node}</span>
                <span className="yby-meta">{item.category}</span>
                <span className="yby-meta">{item.status}</span>
                <time className="yby-meta" dateTime={item.timestamp}>
                  {formatTs(item.timestamp)}
                </time>
              </div>
              <p className="yby-feed-summary">{item.summary}</p>
              {awaiting ? (
                <div className="yby-feed-actions">
                  <button
                    type="button"
                    className="yby-btn yby-btn-primary"
                    disabled={busyId === item.id}
                    onClick={() => onApprove(item.id)}
                  >
                    <Check size={16} weight="bold" aria-hidden />
                    Aprovar
                  </button>
                  <button
                    type="button"
                    className="yby-btn"
                    disabled={busyId === item.id}
                    onClick={() => onDismiss(item.id)}
                  >
                    <X size={16} weight="bold" aria-hidden />
                    Dispensar
                  </button>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
