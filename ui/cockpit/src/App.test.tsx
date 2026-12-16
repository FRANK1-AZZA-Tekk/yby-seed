import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";
import type { CockpitStatus, FeedItem } from "./api/types";

const sampleStatus: CockpitStatus = {
  status: "ok",
  timestamp: "2026-12-03T06:00:00Z",
  services: {
    fastapi: { status: "up", latency_ms: 2, detail: "" },
    redis: { status: "up", latency_ms: 1, detail: "" },
    postgres_pgvector: { status: "unconfigured", latency_ms: null, detail: "" },
    mqtt: { status: "up", latency_ms: 3, detail: "" },
  },
  yby_machine_specs_count: 1,
  active_tasks: 0,
  pending_edge_events: 0,
  indexed_chunks: 12,
};

const sampleFeedItem: FeedItem = {
  id: "feed-1",
  timestamp: "2026-12-15T22:00:00Z",
  source_node: "pc-hub",
  category: "agent_suggestion",
  summary: "Ativar offline_strict",
  action_payload: { action: "system_intent", requires_approval: true },
  status: "awaiting_approval",
  topic: null,
  result: {},
};

function mockFetchOk() {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url.includes("/stream/sse")) {
      return new Response("event: ready\ndata: {\"ok\": true}\n\n", {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }
    if (url.includes("/api/v1/feed/") && url.includes("/approve")) {
      return new Response(
        JSON.stringify({
          ok: true,
          detail: "aprovado",
          item: { ...sampleFeedItem, status: "done" },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.includes("/api/v1/feed") && !url.includes("/webhook")) {
      return new Response(
        JSON.stringify({ items: [sampleFeedItem], total: 1 }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.includes("/status")) {
      return new Response(JSON.stringify(sampleStatus), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (url.includes("/webhook")) {
      const body = JSON.parse(String(init?.body ?? "{}")) as { action: string };
      return new Response(
        JSON.stringify({
          ok: true,
          action: body.action,
          detail: `${body.action} accepted`,
          data: {},
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    return new Response("not found", { status: 404 });
  });
}

describe("YBY Cockpit SPA", () => {
  it("should render brand and status panel from API", async () => {
    mockFetchOk();
    render(<App />);
    expect(screen.getByText("YBY")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "C-STATUS" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("FastAPI")).toBeInTheDocument();
    });
    expect(screen.getByText(/chunks 12/i)).toBeInTheDocument();
  });

  it("should render agent feed cards with one-tap approve", async () => {
    const user = userEvent.setup();
    mockFetchOk();
    render(<App />);
    expect(screen.getByRole("heading", { name: "C-FEED" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/ativar offline_strict/i)).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: /aprovar/i }));
    await waitFor(() => {
      expect(screen.getByText(/aprovado/i)).toBeInTheDocument();
    });
  });

  it("should save token locally and send Authorization on refresh", async () => {
    const user = userEvent.setup();
    mockFetchOk();
    render(<App />);
    const tokenInput = screen.getByLabelText(/bearer token/i);
    await user.clear(tokenInput);
    await user.type(tokenInput, "secret-local");
    await user.click(screen.getByRole("button", { name: /guardar local/i }));
    expect(sessionStorage.getItem("yby.cockpit.token")).toBe("secret-local");

    await user.click(screen.getByRole("button", { name: /atualizar status/i }));
    await waitFor(() => {
      const calls = vi.mocked(fetch).mock.calls;
      const lastStatus = [...calls].reverse().find(([u]) => String(u).includes("/status"));
      expect(lastStatus?.[1]?.headers).toMatchObject({
        Authorization: "Bearer secret-local",
      });
    });
  });

  it("should submit capture_inbox with note via React Hook Form", async () => {
    const user = userEvent.setup();
    mockFetchOk();
    render(<App />);
    await waitFor(() => screen.getByText("FastAPI"));
    await user.type(screen.getByLabelText(/nota/i), "nota de teste");
    await user.click(screen.getByRole("button", { name: /^capture$/i }));
    await waitFor(() => {
      expect(screen.getByText(/capture_inbox accepted/i)).toBeInTheDocument();
    });
    const webhookCall = vi
      .mocked(fetch)
      .mock.calls.find(([u]) => String(u).includes("/webhook"));
    expect(webhookCall).toBeTruthy();
    const body = JSON.parse(String(webhookCall?.[1]?.body));
    expect(body.action).toBe("capture_inbox");
    expect(body.note).toBe("nota de teste");
  });
});
