import { ArrowsClockwise } from "@phosphor-icons/react/dist/ssr/ArrowsClockwise";
import { Broadcast } from "@phosphor-icons/react/dist/ssr/Broadcast";
import { NotePencil } from "@phosphor-icons/react/dist/ssr/NotePencil";
import { Button } from "@base-ui/react/button";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";
import type { CockpitAction } from "../api/types";

const captureSchema = z.object({
  note: z.string().trim().min(1, "Nota obrigatória").max(8000),
  title: z.string().max(160).optional(),
});

type CaptureValues = z.infer<typeof captureSchema>;

interface ActionsPanelProps {
  busy: CockpitAction | null;
  lastDetail: string | null;
  error: string | null;
  onCapture: (note: string, title?: string) => Promise<void>;
  onReindex: () => Promise<void>;
  onMqtt: () => Promise<void>;
}

export function ActionsPanel({
  busy,
  lastDetail,
  error,
  onCapture,
  onReindex,
  onMqtt,
}: ActionsPanelProps) {
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<CaptureValues>({
    resolver: zodResolver(captureSchema),
    defaultValues: { note: "", title: "" },
  });

  return (
    <section className="yby-panel" aria-labelledby="c-actions-title">
      <h2 id="c-actions-title">C-ACTIONS</h2>

      <form
        className="yby-actions"
        onSubmit={handleSubmit(async (values) => {
          await onCapture(values.note, values.title || undefined);
          reset({ note: "", title: "" });
        })}
      >
        <div className="yby-field">
          <label htmlFor="capture-title">Título (opcional)</label>
          <input id="capture-title" type="text" {...register("title")} />
        </div>
        <div className="yby-field">
          <label htmlFor="capture-note">Nota (capture_inbox)</label>
          <textarea id="capture-note" {...register("note")} />
          {errors.note ? (
            <p className="yby-error">{errors.note.message}</p>
          ) : null}
        </div>
        <Button
          className="yby-btn yby-btn-primary"
          type="submit"
          disabled={busy !== null}
        >
          <NotePencil size={18} aria-hidden />
          Capture
        </Button>
      </form>

      <div className="yby-actions">
        <Button
          className="yby-btn"
          type="button"
          disabled={busy !== null}
          onClick={() => void onReindex()}
        >
          <ArrowsClockwise size={18} aria-hidden />
          Reindex
        </Button>
        <Button
          className="yby-btn"
          type="button"
          disabled={busy !== null}
          onClick={() => void onMqtt()}
        >
          <Broadcast size={18} aria-hidden />
          MQTT
        </Button>
      </div>

      {error ? (
        <p className="yby-error" role="alert">
          {error}
        </p>
      ) : null}
      {lastDetail ? <p className="yby-meta">{lastDetail}</p> : null}
      {busy ? <p className="yby-meta">Executando {busy}…</p> : null}
    </section>
  );
}
