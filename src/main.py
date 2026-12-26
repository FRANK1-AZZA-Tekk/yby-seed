#!/usr/bin/env python3
"""
YBY SEED - Ponto de Entrada Principal

Uso:
    python yby.py ask "..."
    python yby.py ask --voice
    python yby.py listen
    python yby.py run "ls"
    python yby.py gate "rm arquivo"

Comandos:
    ask     - Responde em texto (sem shell); --voice grava, pergunta e fala
    listen  - Push-to-talk: grava até Enter → ask → TTS
    hub     - Keepalive do PC Hub (saúde do Ollama)
    run     - Executa comando após a porta de segurança
    gate    - Decide run/ask/refuse; em ask pede s/n; nunca executa
    route   - Previsão de rota (local/nuvem); não executa o pedido
    note    - Grava nota no vault
    recall  - Busca no vault
    agent   - Loop de agente P0 (opt-in; não altera o ask)
    machine - Spec-First: prompt → YBYSpec → PWA offline (HTML/CSS/JS)
    share   - Exportar/inspecionar/instalar micro-app via envelope # + SHA-256
    evo     - Observabilidade local v0.1 (relatórios; sem aplicar código)
    cloud   - FinOps local (report / prune; S5 / #42)
    assist  - Sessão PT-BR para tools cadastradas do PC (sem nuvem)
    reminders - Entrega de lembretes (once; sem sessão)
    painel  - Painel local de consulta (somente leitura, loopback)
    sentinel - Sentinela local (coletar → avaliar → notificar)
    supervisor - Daemon local de micro-apps (status/run/rollback)
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import click
from dotenv import load_dotenv
from loguru import logger

from src.actions.runner import DEFAULT_TIMEOUT, run_command
from src.agent_loop.loop import ControlledAgentLoop
from src.agent_loop.planner import OllamaJsonPlanner, ScriptedPlanner
from src.agent_loop.tools import ApprovalRequest, vault_registry_or_skip
from src.assist.cli import assist_cli
from src.assist.reminders_cli import reminders_cli
from src.engine.cloud_cli import cloud_cli
from src.engine.config import EngineConfig, EngineConfigError
from src.engine.hybrid import HybridEngine, engine_from_env, route_decision_from_config
from src.engine.providers import OllamaProvider
from src.engine.routing import route_display_reasons
from src.evo.cli import evo_cli
from src.memory.auto_note import VOICE_SAVED_CONFIRMATION, maybe_save_auto_note
from src.memory.vault import VaultError, vault_from_env
from src.painel.cli import painel_cmd
from src.platform.hub import main as hub_main
from src.safety.policy import decide, default_policy_path, load_policy
from src.sentinel.cli import sentinel_cli
from src.voice.config import VoiceConfig, voice_config_from_env
from src.voice.session import VoiceError, listen_once
from src.voice.tts import TtsError, speak
from src.yby_machine.compiler import write_pwa
from src.yby_machine.translator import prompt_to_spec_result

_LOG_READY = False


def _configure_logging() -> None:
    """Arquivo de log só quando o CLI roda. Importar o módulo não cria `logs/`."""

    global _LOG_READY
    if _LOG_READY:
        return
    _LOG_READY = True
    try:
        Path("logs").mkdir(exist_ok=True)
        logger.add("logs/yby_seed_{time}.log", rotation="1 day", retention="7 days")
    except OSError:
        return


@click.group()
def cli():
    """YBY SEED - Programação em Linguagem Natural"""
    _configure_logging()


cli.add_command(evo_cli)
cli.add_command(cloud_cli)
cli.add_command(assist_cli)
cli.add_command(reminders_cli)
cli.add_command(painel_cmd)
cli.add_command(sentinel_cli)


@cli.group("supervisor")
def supervisor_cli() -> None:
    """Supervisor local de micro-apps: status, monitor e rollback."""


@supervisor_cli.command("status")
def supervisor_status_cmd() -> None:
    """Mostra o resumo do supervisor."""

    from src.supervisor.cli import main as supervisor_main

    raise SystemExit(supervisor_main(["status"]))


@supervisor_cli.command("run")
@click.option("--interval", default=5.0, show_default=True)
def supervisor_run_cmd(interval: float) -> None:
    """Monitor em foreground, sem root e sem systemd."""

    from src.supervisor.cli import main as supervisor_main

    raise SystemExit(supervisor_main(["run", "--interval", str(interval)]))


@supervisor_cli.command("rollback")
@click.option("--app-id", required=True)
@click.option("--reason", default="rollback manual via CLI", show_default=True)
def supervisor_rollback_cmd(app_id: str, reason: str) -> None:
    """Rollback manual determinístico para last_known_good."""

    from src.supervisor.cli import main as supervisor_main

    raise SystemExit(supervisor_main(["rollback", "--app-id", app_id, "--reason", reason]))


@cli.command(
    "run",
    context_settings={"ignore_unknown_options": True, "allow_interspersed_args": False},
)
@click.option(
    "--timeout",
    default=DEFAULT_TIMEOUT,
    show_default=True,
    type=float,
    help="Segundos máximos do subprocesso.",
)
@click.argument("comando", nargs=-1, required=True, type=click.UNPROCESSED)
def run_cmd(timeout: float, comando: tuple[str, ...]) -> None:
    """Executa um comando só se a porta de segurança permitir.

    Allowlist roda direto. Fora dela, pergunta s/n. Recusa nunca executa.
    """

    texto = " ".join(comando).strip()
    if not texto:
        click.echo('Informe um comando. Exemplo: yby run "ls"', err=True)
        raise SystemExit(1)
    if timeout <= 0:
        click.echo("--timeout deve ser maior que zero.", err=True)
        raise SystemExit(1)

    policy = load_policy(default_policy_path())
    project_root = default_policy_path().parents[1]
    result = run_command(
        texto,
        policy=policy,
        project_root=project_root,
        timeout=timeout,
        input_fn=lambda: click.prompt("s/n", prompt_suffix=" "),
        output_fn=click.echo,
    )

    if not result.approved:
        raise SystemExit(1)

    if result.stdout:
        click.echo(result.stdout, nl=False)
        if not result.stdout.endswith("\n"):
            click.echo()
    if result.stderr:
        click.echo(result.stderr, err=True, nl=False)
        if not result.stderr.endswith("\n"):
            click.echo(err=True)

    if result.timed_out:
        click.echo(f"timeout após {timeout:g}s", err=True)
        raise SystemExit(124)
    raise SystemExit(0 if result.exit_code == 0 else (result.exit_code or 1))


_ROUTE_DISCLAIMER = (
    "previsão: não verifica disponibilidade, cache, confirmação, orçamento nem custo."
)


@cli.command("route")
@click.option(
    "--heavy",
    is_flag=True,
    help="Força a nuvem, mesmo num pedido curto (igual ao `ask`).",
)
@click.argument("pedido", nargs=-1, required=False)
def route_cmd(heavy: bool, pedido: tuple[str, ...]) -> None:
    """Mostra a rota prevista (local ou nuvem) e os motivos. Não chama modelo nem rede."""

    texto = " ".join(pedido).strip()
    if not texto:
        click.echo(
            'Informe um pedido. Exemplo: yby route "explica uma lista" ou yby route --heavy "oi"',
            err=True,
        )
        raise SystemExit(1)

    try:
        config = EngineConfig.from_env()
    except EngineConfigError as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(1) from exc

    decision = route_decision_from_config(config, texto, explicit_heavy=heavy)
    motivos = "; ".join(route_display_reasons(decision))
    click.echo(_ROUTE_DISCLAIMER)
    click.echo(f"rota: {decision.target}")
    click.echo(f"motivos: {motivos}")


@cli.command()
@click.option(
    "--heavy",
    is_flag=True,
    help="Força a nuvem, mesmo num pedido curto.",
)
@click.option(
    "--cloud-exception",
    "cloud_exception",
    is_flag=True,
    help="Concede 1 uso além do teto de orçamento (não bypassa local_only).",
)
@click.option(
    "--voice/--no-voice",
    default=False,
    help="Grava até Enter, pergunta ao motor e fala a resposta (Piper).",
)
@click.option(
    "--no-memory",
    is_flag=True,
    help="Desabilita a gravação automática de nota no vault nesta execução.",
)
@click.argument("pergunta", nargs=-1, required=False)
def ask(
    heavy: bool,
    cloud_exception: bool,
    voice: bool,
    no_memory: bool,
    pergunta: tuple[str, ...],
) -> None:
    """Responde um pedido em texto. Com --voice, usa microfone e TTS local."""

    if cloud_exception:
        os.environ["YBY_CLOUD_BUDGET_EXCEPTION"] = "1"

    if voice:
        _voice_turn(heavy=heavy, no_memory=no_memory)
        return

    texto = " ".join(pergunta).strip()
    if not texto:
        click.echo(
            'Informe um pedido. Exemplo: yby ask "explica uma lista" '
            "(ou yby ask --voice / yby listen)",
            err=True,
        )
        raise SystemExit(1)

    engine = build_engine()
    try:
        resposta = engine.reply(texto, explicit_heavy=heavy)
        if resposta.notice:
            click.echo(resposta.notice, err=True)
        if resposta.provider == "none":
            raise SystemExit(1)

        motivo = "; ".join(resposta.reasons)
        click.echo(f"modelo: {resposta.provider} {resposta.model} ({motivo})", err=True)
        click.echo(resposta.text)
        _run_auto_memory(texto, resposta.text, no_memory=no_memory)
    finally:
        _close_resource(engine)


@cli.command("listen")
@click.option(
    "--heavy",
    is_flag=True,
    help="Força a nuvem, mesmo num pedido curto.",
)
@click.option(
    "--no-memory",
    is_flag=True,
    help="Desabilita a gravação automática de nota no vault nesta execução.",
)
def listen_cmd(heavy: bool, no_memory: bool) -> None:
    """Push-to-talk: grava até Enter, transcreve, pergunta e fala a resposta."""

    _voice_turn(heavy=heavy, no_memory=no_memory)


@cli.command("hub")
@click.option(
    "--once",
    is_flag=True,
    help="Uma checagem do Ollama e sai (sem loop).",
)
@click.option(
    "--interval",
    default=None,
    type=click.FloatRange(min=0.0, min_open=True),
    help="Segundos entre checagens (padrão: YBY_HUB_INTERVAL ou 60).",
)
@click.option(
    "--check-ports",
    is_flag=True,
    help="Valida que configuração e sockets do hub restringem-se ao loopback.",
)
def hub_cmd(once: bool, interval: float | None, check_ports: bool) -> None:
    """Keepalive do hub: pinga o Ollama em loop (serviço systemd)."""

    argv: list[str] = []
    if once:
        argv.append("--once")
    if interval is not None:
        argv.extend(["--interval", str(interval)])
    if check_ports:
        argv.append("--check-ports")
    raise SystemExit(hub_main(argv))


@cli.command(
    context_settings={"ignore_unknown_options": True, "allow_interspersed_args": False},
)
@click.argument("comando", nargs=-1, required=True, type=click.UNPROCESSED)
def gate(comando: tuple[str, ...]) -> None:
    """Classifica um comando como run/ask/refuse sem executar e sem prompt.

    Em ask apenas imprime a decisão (útil em scripts). Em refuse, exit 1.
    """

    texto = " ".join(comando).strip()
    policy = load_policy(default_policy_path())
    project_root = default_policy_path().parents[1]
    decision = decide(texto, policy=policy, project_root=project_root)
    click.echo(f"{decision.action}: {decision.reason}")
    raise SystemExit(0 if decision.action != "refuse" else 1)


@cli.command()
@click.argument("titulo")
@click.argument("texto", nargs=-1, required=True)
def note(titulo: str, texto: tuple[str, ...]) -> None:
    """Grava uma nota Markdown no vault Obsidian."""

    corpo = " ".join(texto).strip()
    if not corpo:
        click.echo('Informe o conteúdo da nota. Exemplo: yby note "titulo" "texto"', err=True)
        raise SystemExit(1)

    load_dotenv(override=False)
    try:
        vault = vault_from_env()
        path = vault.write_note(titulo, corpo + "\n")
    except VaultError as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(1) from exc
    click.echo(path)


@cli.command("agent")
@click.argument("tarefa", nargs=-1, required=True)
@click.option(
    "--max-steps",
    default=8,
    show_default=True,
    type=click.IntRange(1, 32),
    help="Teto de iterações do loop.",
)
@click.option(
    "--script",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="JSON com lista de passos do planner (demo sem LLM).",
)
@click.option(
    "--local",
    is_flag=True,
    help="Planner via Ollama local (não usa nuvem neste comando).",
)
@click.option("--json", "as_json", is_flag=True, help="Saída estruturada em JSON.")
@click.option(
    "--no-memory",
    is_flag=True,
    help="Desabilita a gravação automática de nota no vault nesta execução.",
)
def agent_cmd(
    tarefa: tuple[str, ...],
    max_steps: int,
    script: Path | None,
    local: bool,
    as_json: bool,
    no_memory: bool,
) -> None:
    """Loop de agente controlado (P0/B1). Fora do fluxo padrão do `ask`.

    Sem --script, use --local com Ollama. Tools: echo_json, vault_search,
    vault_search_semantic e vault_note_write (se YBY_VAULT_PATH; escrita exige
    confirmação humana [s/n] em stderr, máximo 1 por rodada). Ao concluir
    (`completed`), grava memória automática local (respeita --no-memory,
    YBY_AUTO_MEMORY e D10).
    """

    load_dotenv(override=False)
    texto = " ".join(tarefa).strip()
    if not texto:
        click.echo('Informe uma tarefa. Exemplo: yby agent "resuma o vault"', err=True)
        raise SystemExit(1)
    if script and local:
        click.echo("Use apenas um de --script ou --local.", err=True)
        raise SystemExit(1)
    if not script and not local:
        click.echo(
            "Informe --script <arquivo.json> (demo) ou --local (Ollama).",
            err=True,
        )
        raise SystemExit(1)

    registry = vault_registry_or_skip(approve=_confirm_agent_action)
    ollama: OllamaProvider | None = None
    try:
        if script:
            try:
                raw = json.loads(script.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                click.echo(f"Script JSON inválido: {exc}", err=True)
                raise SystemExit(1) from exc
            if not isinstance(raw, list):
                click.echo("O script deve ser um JSON array de passos.", err=True)
                raise SystemExit(1)
            try:
                planner: ScriptedPlanner | OllamaJsonPlanner = ScriptedPlanner(raw)
            except (ValueError, Exception) as exc:
                click.echo(f"Script inválido: {exc}", err=True)
                raise SystemExit(1) from exc
        else:
            try:
                cfg = EngineConfig.from_env()
            except EngineConfigError as exc:
                click.echo(str(exc), err=True)
                raise SystemExit(1) from exc
            ollama = OllamaProvider(cfg.ollama_base_url, timeout=cfg.ollama_timeout)
            planner = OllamaJsonPlanner(ollama, model=cfg.local_model)

        loop = ControlledAgentLoop(
            registry=registry,
            planner=planner,
            max_iterations=max_steps,
            abort_on_denial=True,
        )
        result = loop.run(texto)

        if as_json:
            payload = {
                "status": result.status,
                "task": result.task,
                "iterations": result.iterations,
                "final_answer": result.final_answer,
                "abort_reason": result.abort_reason,
                "steps": [
                    {
                        "iteration": s.iteration,
                        "kind": s.kind,
                        "detail": s.detail,
                        "error": s.error,
                    }
                    for s in result.steps
                ],
            }
            click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            click.echo(f"status: {result.status} ({result.iterations} passos)")
            if result.abort_reason:
                click.echo(f"abort: {result.abort_reason}", err=True)
            if result.final_answer is not None:
                click.echo(json.dumps(result.final_answer, ensure_ascii=False, indent=2))
            for step in result.steps:
                if step.error:
                    click.echo(f"  [{step.kind}] erro: {step.error}", err=True)

        if result.status == "completed":
            _run_auto_memory(
                texto,
                _format_agent_reply_for_memory(result.final_answer),
                no_memory=no_memory,
                confirm_on_stderr=as_json,
            )
            raise SystemExit(0)
        if result.status == "aborted":
            raise SystemExit(2)
        raise SystemExit(1)
    finally:
        if ollama is not None:
            _close_resource(ollama)


@cli.command()
@click.argument("consulta")
@click.option(
    "--semantic",
    is_flag=True,
    help="Busca semântica via embeddings locais (Ollama), com fallback para palavra-chave.",
)
@click.option(
    "-k",
    "--limit",
    default=3,
    show_default=True,
    type=click.IntRange(min=1),
    help="Quantidade máxima de notas retornadas.",
)
def recall(consulta: str, semantic: bool, limit: int) -> None:
    """Busca notas no índice do vault (palavra-chave ou --semantic local)."""

    if not consulta.strip():
        click.echo('Informe uma consulta. Exemplo: yby recall "projeto"', err=True)
        raise SystemExit(1)

    load_dotenv(override=False)
    try:
        vault = vault_from_env()
        if semantic:
            result = vault.search_semantic(consulta, k=limit)
            if result.fallback_reason:
                click.echo(
                    f"Aviso: busca semântica indisponível ({result.fallback_reason}); "
                    "usando busca por palavra-chave.",
                    err=True,
                )
            hits = result.hits
        else:
            hits = vault.search(consulta, k=limit)
    except VaultError as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(1) from exc
    if not hits:
        click.echo("Nenhuma nota.")
        return
    for hit in hits:
        click.echo(f"{hit.score:.2f} {hit.name}")


@cli.command("machine")
@click.argument("prompt", nargs=-1, required=True)
@click.option(
    "-o",
    "--out",
    "out_dir",
    default="generated/yby-machine",
    show_default=True,
    help="Pasta onde gravar o PWA (index.html, styles.css, app.js, …).",
)
@click.option(
    "--fallback-only",
    is_flag=True,
    help="Não chama Ollama; monta a spec só por palavras-chave.",
)
def machine_cmd(prompt: tuple[str, ...], out_dir: str, fallback_only: bool) -> None:
    """Gera um micro-app PWA offline a partir de um pedido em português.

    Fluxo Spec-First: Ollama (local) → YBYSpec JSON → templates HTML/CSS/JS.
    Sem nuvem automática. Se o modelo falhar, usa fallback por palavras-chave.

    Depois: cd na pasta -o e rode ``python3 -m http.server 8765``; abra
    http://127.0.0.1:8765/ no navegador. Ver src/yby_machine/README.md.
    """

    texto = " ".join(prompt).strip()
    if not texto:
        click.echo('Informe um pedido. Ex.: yby machine "encomendas com Pix"', err=True)
        raise SystemExit(1)

    load_dotenv(override=False)

    if fallback_only:
        from src.yby_machine.fallback import fallback_spec_from_prompt

        spec = fallback_spec_from_prompt(texto)
        source = "fallback"
    else:
        result = asyncio.run(prompt_to_spec_result(texto))
        spec = result.spec
        source = result.source

    files = write_pwa(spec, out_dir)
    click.echo(f"origem: {source}", err=True)
    click.echo(f"app: {spec.title} ({spec.name})", err=True)
    click.echo(f"arquivos: {len(files)} em {out_dir}", err=True)
    click.echo(
        f"abra: cd {out_dir} && python3 -m http.server 8765 --bind 127.0.0.1",
        err=True,
    )


@cli.group("share")
def share_cli() -> None:
    """Compartilha micro-apps locais via envelope #v1 (SHA-256, zero servidor)."""


@share_cli.command("export")
@click.option("--spec", "spec_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--app-id", required=True)
@click.option("--app-version", default="1.0.0", show_default=True)
@click.option("--author", "author_handle", default="local", show_default=True)
@click.option("--svg/--no-svg", default=True, show_default=True)
@click.option("--out", "out_dir", default="", help="Se informado, grava o bundle de PR nesta pasta.")
def share_export_cmd(
    spec_path: str,
    app_id: str,
    app_version: str,
    author_handle: str,
    svg: bool,
    out_dir: str,
) -> None:
    """Gera envelope, SHA-256 e, se couber, SVG do QR Code."""

    from src.yby_machine.share import export_share, write_pr_bundle
    from src.yby_machine.spec import YBYSpec

    spec = YBYSpec.model_validate(json.loads(Path(spec_path).read_text(encoding="utf-8")))
    result = export_share(
        spec=spec,
        app_id=app_id,
        app_version=app_version,
        author_handle=author_handle,
        include_svg=svg,
    )
    click.echo(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    if out_dir:
        written = write_pr_bundle(result, Path(out_dir))
        click.echo("bundle: " + ", ".join(written), err=True)


@share_cli.command("inspect")
@click.argument("envelope")
def share_inspect_cmd(envelope: str) -> None:
    """Dry-run: valida integridade, schema e diff de permissões sem instalar."""

    from src.yby_machine.share import inspect_share

    result = inspect_share(envelope)
    click.echo(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    if not result.ok:
        raise SystemExit(1)


@share_cli.command("install")
@click.argument("envelope")
@click.option("--approve-escalation", is_flag=True, help="Confirma upgrade com escalada de permissões.")
def share_install_cmd(envelope: str, approve_escalation: bool) -> None:
    """Instala só se o envelope for válido e a escalada estiver aprovada."""

    from src.yby_machine.share import install_share

    result = install_share(envelope, approve_escalation=approve_escalation)
    click.echo(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    if not result.ok:
        raise SystemExit(1)


@cli.command("crystallize")
@click.option("--run", "run_path", required=True, type=click.Path(exists=True, dir_okay=False))
def crystallize_cmd(run_path: str) -> None:
    """Cristaliza um registro de execução bem-sucedida em SKILL.md (draft)."""

    from src.skills.crystallize import crystallize_run

    payload = json.loads(Path(run_path).read_text(encoding="utf-8"))
    result = crystallize_run(payload)
    click.echo(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    if not result.crystallized:
        raise SystemExit(1)


def _confirm_cloud(message: str) -> bool:
    answer = click.prompt(message, default="n", show_default=False).strip().casefold()
    return answer in {"s", "sim", "y", "yes"}


def _confirm_stderr(message: str) -> bool:
    answer = click.prompt(
        message,
        default="n",
        show_default=False,
        err=True,
    ).strip().casefold()
    return answer in {"s", "sim", "y", "yes"}


def _preview_agent_action(request: ApprovalRequest) -> str:
    """Formata preview legível da ação manual antes da confirmação humana."""

    lines = [
        "[ação controlada] Confirmação humana necessária:",
        f"  tool: {request.tool}",
        f"  política: {request.decision.reason}",
    ]
    if request.plan_reason:
        lines.append(f"  motivo do plano: {request.plan_reason}")
    for key, val in request.arguments.items():
        if isinstance(val, str):
            shown = val if len(val) <= 240 else f"{val[:237]}..."
        else:
            shown = json.dumps(val, ensure_ascii=False)
        lines.append(f"  {key}: {shown}")
    if request.sensitive_reason:
        lines.append(
            f"  [AVISO D10] conteúdo potencialmente sensível: {request.sensitive_reason}"
        )
    return "\n".join(lines)


def _confirm_agent_action(request: ApprovalRequest) -> bool:
    """Mostra o preview em `stderr` e solicita aprovação humana explícita `[s/n]`."""

    click.echo(_preview_agent_action(request), err=True)
    try:
        answer = (
            click.prompt(
                f"Aprovar execução de '{request.tool}'? [s/n]",
                default="n",
                show_default=False,
                err=True,
            )
            .strip()
            .casefold()
        )
    except (click.Abort, EOFError):
        return False
    return answer in {"s", "sim", "y", "yes"}


def _has_tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _format_agent_reply_for_memory(final_answer: dict[str, Any] | None) -> str:
    """Serializa `final_answer` do agente em texto limpo para memória automática."""

    if not final_answer:
        return ""
    if len(final_answer) == 1:
        only_value = next(iter(final_answer.values()))
        if isinstance(only_value, str):
            return only_value.strip()
    return json.dumps(final_answer, ensure_ascii=False)


def _run_auto_memory(
    prompt: str,
    reply_text: str,
    *,
    no_memory: bool,
    voice_config: VoiceConfig | None = None,
    confirm_on_stderr: bool = False,
) -> None:
    """Grava nota automática no vault após concluir `ask`, `listen` ou `agent`."""

    result = maybe_save_auto_note(
        prompt,
        reply_text,
        enabled=not no_memory,
        confirm_fn=_confirm_stderr if confirm_on_stderr else _confirm_cloud,
        has_tty_fn=_has_tty,
        error_fn=lambda msg: click.echo(msg, err=True),
    )
    if result.notice:
        click.echo(result.notice, err=True)
    if result.saved and voice_config is not None:
        try:
            wav_path = speak(VOICE_SAVED_CONFIRMATION, voice_config)
        except TtsError as exc:
            click.echo(f"TTS indisponível para confirmação de memória: {exc}", err=True)
        else:
            if wav_path is not None:
                wav_path.unlink(missing_ok=True)


def build_engine() -> HybridEngine:
    """Ponto de troca nos testes. Em execução normal, lê o ambiente."""

    return engine_from_env(
        confirm_fn=_confirm_cloud,
        has_tty_fn=_has_tty,
    )


def _wait_enter(_prompt: str = "") -> str:
    """Bloqueia até Enter no push-to-talk."""

    return click.get_text_stream("stdin").readline()


def _voice_turn(*, heavy: bool, no_memory: bool = False) -> None:
    """Fluxo de voz compartilhado por `ask --voice` e `listen`."""

    engine = build_engine()
    try:
        voice_config = voice_config_from_env()
        try:
            turn = listen_once(
                engine,
                voice_config,
                explicit_heavy=heavy,
                input_fn=_wait_enter,
                output_fn=lambda msg: click.echo(msg, err=True),
            )
        except VoiceError as exc:
            click.echo(str(exc), err=True)
            click.echo(
                "Texto continua disponível: python yby.py ask \"sua pergunta\"",
                err=True,
            )
            raise SystemExit(1) from exc

        resposta = turn.reply
        if resposta.notice:
            click.echo(resposta.notice, err=True)
        if resposta.provider == "none":
            raise SystemExit(1)

        motivo = "; ".join(resposta.reasons)
        click.echo(f"modelo: {resposta.provider} {resposta.model} ({motivo})", err=True)
        click.echo(resposta.text)
        _run_auto_memory(
            turn.transcript,
            resposta.text,
            no_memory=no_memory,
            voice_config=voice_config,
        )
    finally:
        _close_resource(engine)


def _close_resource(resource: Any) -> None:
    """Chama ``close()`` sem mascarar ``SystemExit``/``KeyboardInterrupt`` pendentes.

    Captura a exceção ativa *antes* do ``close``: dentro de um ``except`` aninhado,
    ``sys.exc_info()`` aponta para a falha do cleanup, não para a pendente (#121).
    """

    pending = sys.exc_info()[1]
    try:
        resource.close()
    except Exception as close_exc:
        if pending is not None:
            raise pending from close_exc
        raise


if __name__ == "__main__":
    cli()
