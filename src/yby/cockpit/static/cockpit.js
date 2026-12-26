(() => {
  const CSRF = { "Content-Type": "application/json", "X-YBY-Cockpit-Action": "1" };
  const state = {
    filter: "all",
    live: false,
    timer: null,
    abort: null,
    lastFocus: null,
  };

  const $ = (id) => document.getElementById(id);

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([key, value]) => {
        if (value === undefined || value === null) return;
        if (key === "className") node.className = String(value);
        else if (key.startsWith("on")) return;
        else node.setAttribute(key, String(value));
      });
    }
    if (text !== undefined) node.textContent = String(text);
    return node;
  }

  function show(node, visible) {
    node.classList.toggle("hidden", !visible);
    if (visible) node.removeAttribute("hidden");
    else node.setAttribute("hidden", "");
  }

  function setAlert(id, message) {
    const node = $(id);
    if (!message) {
      node.textContent = "";
      show(node, false);
      return;
    }
    node.textContent = message;
    show(node, true);
  }

  function metric(dl, label, value) {
    const wrap = el("div");
    wrap.append(el("dt", null, label), el("dd", null, value));
    dl.append(wrap);
  }

  function formatPt(ts) {
    if (!ts) return "—";
    const date = new Date(ts);
    if (Number.isNaN(date.getTime())) return "—";
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(date.getDate())}/${pad(date.getMonth() + 1)} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }

  function shortSha(sha) {
    const value = String(sha || "");
    if (value.length < 16) return value || "—";
    return `${value.slice(0, 8)}…${value.slice(-6)}`;
  }

  async function api(path, options) {
    const response = await fetch(path, options);
    const text = await response.text();
    let body = null;
    try {
      body = text ? JSON.parse(text) : null;
    } catch (_err) {
      body = { message: text };
    }
    if (!response.ok) {
      const detail = body && body.detail ? body.detail : body;
      const message =
        (detail && (detail.message || detail.msg)) ||
        (typeof detail === "string" ? detail : `Falha HTTP ${response.status}`);
      const error = new Error(message);
      error.status = response.status;
      error.body = detail;
      throw error;
    }
    return body;
  }

  function abortLive() {
    if (state.abort) {
      state.abort.abort();
      state.abort = null;
    }
  }

  function closeModal() {
    const root = $("modal-root");
    root.replaceChildren();
    show(root, false);
    if (state.lastFocus && typeof state.lastFocus.focus === "function") {
      state.lastFocus.focus();
    }
  }

  function openModal(title, build) {
    const root = $("modal-root");
    state.lastFocus = document.activeElement;
    root.replaceChildren();
    const dialog = el("div", {
      className: "dialog",
      role: "dialog",
      "aria-modal": "true",
      "aria-labelledby": "modal-title",
    });
    dialog.append(el("h2", { id: "modal-title" }, title));
    build(dialog);
    root.append(dialog);
    show(root, true);
    const focusable = dialog.querySelector("button, input, textarea, select");
    if (focusable) focusable.focus();
  }

  function confirmTwoSteps(title, firstText, secondText, onConfirm) {
    openModal(title, (dialog) => {
      const msg = el("p", null, firstText);
      dialog.append(msg);
      const next = el("button", { type: "button" }, "Continuar");
      const cancel = el("button", { type: "button" }, "Cancelar");
      dialog.append(next, cancel);
      cancel.addEventListener("click", closeModal);
      let step = 1;
      next.addEventListener("click", async () => {
        if (step === 1) {
          step = 2;
          msg.textContent = secondText;
          next.textContent = "Confirmar";
          return;
        }
        try {
          await onConfirm();
          closeModal();
          await refreshAll();
        } catch (err) {
          msg.textContent = err.message || "Falha na ação.";
        }
      });
    });
  }

  function selectTab(name) {
    const overview = name === "overview";
    $("tab-overview").setAttribute("aria-selected", overview ? "true" : "false");
    $("tab-supervisor").setAttribute("aria-selected", overview ? "false" : "true");
    show($("panel-overview"), overview);
    show($("panel-supervisor"), !overview);
  }

  function renderOverview(status) {
    const dl = $("overview-metrics");
    dl.replaceChildren();
    metric(dl, "Status", status.status);
    metric(dl, "Quarentena", status.supervisor_quarantined_count);
    metric(dl, "Escalações pendentes", status.supervisor_pending_approvals_count);
    metric(dl, "Specs", status.yby_machine_specs_count);
    const services = status.services || {};
    ["mqtt", "postgres_pgvector", "redis"].forEach((key) => {
      const item = services[key] || {};
      metric(dl, key, item.status || "—");
    });
  }

  function renderSupervisor(status, cockpit) {
    const runtime = $("extism-runtime");
    const backend = status.wasm_backend || {};
    if (backend.available) {
      runtime.className = "runtime ok";
      runtime.textContent =
        "Runtime Extism DISPONÍVEL. O executor Wasm pode promover canaries com isolamento local.";
    } else {
      runtime.className = "runtime fail";
      runtime.textContent =
        "Runtime Extism INDISPONÍVEL (Fail-Closed). Deploys com allow_wasm=true são recusados até instalar o extra opcional libextism/extism.";
    }
    const dl = $("supervisor-metrics");
    dl.replaceChildren();
    metric(dl, "Ativos", status.apps_active || 0);
    metric(dl, "Canary/Degradado", status.apps_canary_degraded || 0);
    metric(dl, "Quarentena", status.apps_quarantined || 0);
    metric(dl, "Escalações pendentes", status.pending_approvals || 0);
    metric(dl, "Rollbacks (24h)", status.rollbacks_24h || 0);
    metric(dl, "VmRSS total (MB)", status.memory_rss_mb_total || 0);

    const services = (cockpit && cockpit.services) || {};
    const degraded = ["mqtt", "postgres_pgvector", "redis"]
      .filter((key) => (services[key] || {}).status === "down")
      .map((key) => key);
    $("service-degrade").textContent = degraded.length
      ? `Degradação local: ${degraded.join(", ")}.`
      : "MQTT, PostgreSQL e Redis sem queda detectada.";

    const qCount = Number(status.apps_quarantined || 0);
    const pCount = Number(status.pending_approvals || 0);
    $("badge-quarantine").textContent = String(qCount);
    $("badge-pending").textContent = String(pCount);
    show($("badge-quarantine"), qCount > 0);
    show($("badge-pending"), pCount > 0);

    renderQuarantine(status.apps || []);
    renderApps(status.apps || []);
  }

  function renderQuarantine(apps) {
    const banner = $("quarantine-banner");
    banner.replaceChildren();
    const quarantined = apps.filter((app) => app.state === "QUARANTINED");
    if (!quarantined.length) {
      show(banner, false);
      return;
    }
    banner.append(el("strong", null, "Alerta de quarentena"));
    quarantined.forEach((app) => {
      const block = el("div");
      block.append(
        el("p", null, `App ${app.app_id}`),
        el("p", { className: "mono" }, `Versão bloqueada: ${app.active_version || "—"}`),
        el("p", { className: "mono" }, `Last known good: ${app.last_known_good || "—"}`),
        el("p", null, app.reason_pt_br || "Motivo não informado."),
        el(
          "p",
          null,
          `Falhas: ${app.failure_count || 0} · backoff/tentativas: ${app.restart_attempts || 0}`,
        ),
        el("p", { className: "mono" }, formatPt(app.updated_at)),
      );
      const btn = el("button", { type: "button" }, "Liberar quarentena");
      btn.addEventListener("click", () => {
        confirmTwoSteps(
          "Liberar quarentena",
          `Você vai reabilitar o app ${app.app_id}. Confirme que revisou o motivo da quarentena.`,
          "Segundo passo: a reabilitação é irreversível neste ciclo e exige unquarantine humano.",
          () =>
            api(`/api/v1/supervisor/apps/${encodeURIComponent(app.app_id)}/unquarantine`, {
              method: "POST",
              headers: CSRF,
              body: JSON.stringify({ confirmed: true }),
            }),
        );
      });
      block.append(btn);
      banner.append(block);
    });
    show(banner, true);
  }

  function renderApps(apps) {
    const body = $("apps-body");
    body.replaceChildren();
    const filtered = apps.filter((app) => {
      if (state.filter === "all") return true;
      if (state.filter === "wasm") return Boolean(app.has_wasm);
      if (state.filter === "DEGRADED") return app.state === "DEGRADED" || app.state === "CANARY";
      return app.state === state.filter;
    });
    show($("apps-empty"), filtered.length === 0);
    filtered.forEach((app) => {
      const tr = el("tr");
      const add = (text, className) => tr.append(el("td", className ? { className } : null, text));
      add(app.app_id);
      add(app.state || "—", `state-${app.state || ""}`);
      add(app.active_version || "—", "mono");
      add(app.last_known_good || "—", "mono");
      add(app.has_wasm ? "sim" : "não");
      add(shortSha(app.sha256), "sha");
      add(app.peak_rss_mb || 0, "mono");
      const actions = el("td");
      const permBtn = el("button", { type: "button", "aria-label": `Permissões de ${app.app_id}` }, "Permissões");
      permBtn.addEventListener("click", () => {
        openModal(`Permissões — ${app.app_id}`, (dialog) => {
          const pre = el("pre", { className: "mono" }, JSON.stringify(app.permissions || {}, null, 2));
          dialog.append(pre);
          const close = el("button", { type: "button" }, "Fechar");
          close.addEventListener("click", closeModal);
          dialog.append(close);
        });
      });
      const histBtn = el("button", { type: "button", "aria-label": `Histórico de ${app.app_id}` }, "Histórico");
      histBtn.addEventListener("click", async () => {
        try {
          const history = await api(`/api/v1/supervisor/apps/${encodeURIComponent(app.app_id)}/history`);
          openModal(`Histórico — ${app.app_id}`, (dialog) => {
            dialog.append(el("pre", { className: "mono" }, JSON.stringify(history, null, 2)));
            const close = el("button", { type: "button" }, "Fechar");
            close.addEventListener("click", closeModal);
            dialog.append(close);
          });
        } catch (err) {
          setAlert("status-error", err.message);
        }
      });
      const rbBtn = el("button", { type: "button", "aria-label": `Rollback de ${app.app_id}` }, "Rollback");
      const canRollback = Boolean(app.last_known_good) && app.last_known_good !== app.active_version;
      rbBtn.disabled = !canRollback;
      rbBtn.addEventListener("click", () => {
        confirmTwoSteps(
          "Rollback manual",
          `Rollback de ${app.app_id} para ${app.last_known_good}. A versão ativa atual será substituída.`,
          "Segundo passo: confirme o rollback. Sem last_known_good o app iria para quarentena.",
          () =>
            api(`/api/v1/supervisor/apps/${encodeURIComponent(app.app_id)}/rollback`, {
              method: "POST",
              headers: CSRF,
              body: JSON.stringify({ reason: "rollback manual pelo cockpit" }),
            }),
        );
      });
      actions.append(permBtn, histBtn, rbBtn);
      tr.append(actions);
      body.append(tr);
    });
  }

  function renderApprovals(payload) {
    const list = $("approvals-list");
    list.replaceChildren();
    const items = (payload && payload.approvals) || [];
    show($("approvals-empty"), items.length === 0);
    items.forEach((item) => {
      const card = el("article", { className: "card" });
      card.append(
        el("h3", null, `${item.app_id} · ${item.source}`),
        el("p", { className: "mono" }, `Versão candidata: ${item.candidate_version || "—"}`),
        el("p", { className: "mono" }, `Versão ativa: ${item.active_version || "—"}`),
      );
      const shaRow = el("p", { className: "sha" }, `SHA-256: ${shortSha(item.package_sha256)}`);
      const copy = el("button", { type: "button", "aria-label": "Copiar SHA-256" }, "Copiar SHA-256");
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(String(item.package_sha256 || ""));
          copy.textContent = "SHA-256 copiado";
        } catch (_err) {
          copy.textContent = "Não foi possível copiar";
        }
      });
      card.append(shaRow, copy);
      const diff = item.diff_permissions || {};
      const grid = el("div", { className: "diff" });
      const current = el("div", { className: "card" });
      current.append(el("h4", null, "Permissão atual"), el("p", null, item.active_version || "nenhuma"));
      const next = el("div", {
        className: diff.requires_user_approval ? "card diff-critical" : "card",
      });
      next.append(el("h4", null, "Nova permissão"));
      (diff.changes || []).forEach((change) => {
        next.append(el("p", null, change));
      });
      grid.append(current, next);
      card.append(grid);

      const checkId = `confirm-${item.approval_id}`;
      const label = el("label", { for: checkId });
      const checkbox = el("input", { type: "checkbox", id: checkId });
      label.append(
        checkbox,
        document.createTextNode(
          " Confirmo que revisei e autorizo as novas permissões acima para este micro-app",
        ),
      );
      const approve = el("button", { type: "button" }, "Aprovar escalada e implantar");
      approve.disabled = true;
      checkbox.addEventListener("change", () => {
        approve.disabled = !checkbox.checked;
      });
      approve.addEventListener("click", async () => {
        try {
          await api(`/api/v1/supervisor/approvals/${encodeURIComponent(item.approval_id)}/approve`, {
            method: "POST",
            headers: CSRF,
            body: JSON.stringify({
              confirmed: true,
              expected_sha256: item.package_sha256,
            }),
          });
          await refreshAll();
        } catch (err) {
          setAlert("status-error", err.message);
        }
      });
      const reason = el("input", {
        type: "text",
        maxlength: "400",
        "aria-label": `Motivo da rejeição de ${item.app_id}`,
        placeholder: "Motivo opcional",
      });
      const reject = el("button", { type: "button" }, "Rejeitar");
      reject.addEventListener("click", async () => {
        try {
          await api(`/api/v1/supervisor/approvals/${encodeURIComponent(item.approval_id)}/reject`, {
            method: "POST",
            headers: CSRF,
            body: JSON.stringify({ reason: reason.value || null }),
          });
          await refreshAll();
        } catch (err) {
          setAlert("status-error", err.message);
        }
      });
      card.append(label, approve, reason, reject);
      list.append(card);
    });
  }

  function renderEvents(payload) {
    const list = $("events-list");
    list.replaceChildren();
    const events = (payload && payload.events) || [];
    show($("events-empty"), events.length === 0);
    events.forEach((event) => {
      const li = el("li");
      li.append(
        el("span", null, `${formatPt(event.timestamp)} · ${event.app_id || "—"} · ${event.event || "—"}`),
        el("div", null, event.reason_pt_br || ""),
      );
      list.append(li);
    });
  }

  async function refreshAll() {
    abortLive();
    state.abort = new AbortController();
    const signal = state.abort.signal;
    setAlert("status-error", "");
    setAlert("overview-error", "");
    try {
      const [cockpit, supervisor, approvals] = await Promise.all([
        api("/api/v1/cockpit/status", { signal }),
        api("/api/v1/supervisor/status", { signal }),
        api("/api/v1/supervisor/approvals?status=pending", { signal }),
      ]);
      const params = new URLSearchParams({ limit: "100" });
      if ($("event-type").value) params.set("event_type", $("event-type").value);
      if ($("event-app").value.trim()) params.set("app_id", $("event-app").value.trim());
      const events = await api(`/api/v1/supervisor/events?${params.toString()}`, { signal });
      renderOverview(cockpit);
      renderSupervisor(supervisor, cockpit);
      renderApprovals(approvals);
      renderEvents(events);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      setAlert("status-error", err.message || "Falha ao atualizar o supervisor.");
      setAlert("overview-error", err.message || "Falha ao ler o status do cockpit.");
    }
  }

  function scheduleLive() {
    if (state.timer) {
      window.clearInterval(state.timer);
      state.timer = null;
    }
    if (!state.live) return;
    state.timer = window.setInterval(() => {
      if (document.visibilityState === "hidden") return;
      refreshAll();
    }, 5000);
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("modal-root").classList.contains("hidden")) {
      closeModal();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") abortLive();
  });

  $("tab-overview").addEventListener("click", () => selectTab("overview"));
  $("tab-supervisor").addEventListener("click", () => selectTab("supervisor"));
  $("btn-refresh").addEventListener("click", () => refreshAll());
  $("toggle-live").addEventListener("change", (event) => {
    state.live = Boolean(event.target.checked);
    scheduleLive();
  });
  document.querySelectorAll(".filter").forEach((button) => {
    button.addEventListener("click", () => {
      state.filter = button.getAttribute("data-filter") || "all";
      document.querySelectorAll(".filter").forEach((other) => {
        other.setAttribute("aria-pressed", other === button ? "true" : "false");
      });
      refreshAll();
    });
  });
  $("event-type").addEventListener("change", () => refreshAll());
  $("event-app").addEventListener("change", () => refreshAll());
  $("btn-inspect-share").addEventListener("click", async () => {
    const envelope = $("share-envelope").value.trim();
    const out = $("share-inspect-result");
    out.textContent = "";
    if (!envelope) {
      out.textContent = "Informe um envelope para inspecionar.";
      return;
    }
    try {
      const result = await api("/api/v1/share/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          envelope,
          queue_approval_on_escalation: true,
        }),
      });
      out.textContent = JSON.stringify(result, null, 2);
      await refreshAll();
    } catch (err) {
      out.textContent = err.message || "Falha ao inspecionar o envelope.";
    }
  });

  const hash = window.location.hash.replace("#", "");
  if (hash === "supervisor") selectTab("supervisor");
  refreshAll();
})();
