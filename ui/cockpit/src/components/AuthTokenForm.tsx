import { Key } from "@phosphor-icons/react/dist/ssr/Key";
import { Button } from "@base-ui/react/button";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { zodResolver } from "@hookform/resolvers/zod";

const schema = z.object({
  token: z.string().max(512),
});

type FormValues = z.infer<typeof schema>;

interface AuthTokenFormProps {
  initialToken: string;
  onSave: (token: string) => void;
}

export function AuthTokenForm({ initialToken, onSave }: AuthTokenFormProps) {
  const {
    register,
    handleSubmit,
    formState: { isDirty },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { token: initialToken },
  });

  return (
    <section className="yby-panel" aria-labelledby="c-auth-title">
      <h2 id="c-auth-title">C-AUTH</h2>
      <p className="yby-lede" style={{ margin: 0 }}>
        Bearer necessário para mutações do Feed (`YBY_FEED_TOKEN` /
        `YBY_COCKPIT_TOKEN`). Fica só em sessionStorage neste browser — nunca
        gravado no código nem enviado à cloud.
      </p>
      <form
        className="yby-actions"
        onSubmit={handleSubmit((values) => onSave(values.token))}
      >
        <div className="yby-field">
          <label htmlFor="cockpit-token">Bearer token</label>
          <input
            id="cockpit-token"
            type="password"
            autoComplete="off"
            spellCheck={false}
            {...register("token")}
          />
        </div>
        <Button
          className="yby-btn yby-btn-primary"
          type="submit"
          disabled={!isDirty}
        >
          <Key size={18} aria-hidden />
          Guardar local
        </Button>
      </form>
    </section>
  );
}
