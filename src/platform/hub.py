"""Keepalive enxuto do hub: checa Ollama, emite alerta visível e valida loopback.

Uso:
    python -m src.platform.hub
    python yby.py hub
    python yby.py hub --once
    python yby.py hub --check-ports
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

DEFAULT_INTERVAL_SECONDS = 60.0
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_TIMEOUT_SECONDS = 5.0

logger = logging.getLogger("yby.hub")

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def is_loopback_host(host: str) -> bool:
    """True apenas para hosts loopback (127.0.0.0/8, ::1, localhost)."""

    cleaned = host.strip().strip("[]").casefold()
    if not cleaned:
        return False
    if cleaned in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def is_loopback_ollama_url(base_url: str) -> bool:
    """True se o host for loopback (D9 / fase P: sem Ollama remoto)."""

    host = (urlparse(base_url).hostname or "").casefold()
    return is_loopback_host(host)


def validate_loopback_config(environ: Mapping[str, str] | None = None) -> list[str]:
    """Valida que as configurações de rede do hub/gateway apontam apenas para loopback."""

    env = environ if environ is not None else os.environ
    violations: list[str] = []

    ollama_url = env.get("YBY_OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_BASE_URL
    if not is_loopback_ollama_url(ollama_url):
        violations.append(f"YBY_OLLAMA_BASE_URL fora do loopback: {ollama_url}")

    for var_name in ("FASTAPI_HOST", "YBY_HUB_HOST"):
        host = env.get(var_name, "").strip()
        if host and not is_loopback_host(host):
            violations.append(f"{var_name} fora do loopback: {host}")

    return violations


def _decode_proc_ipv4(hex_addr: str) -> str:
    raw = bytes.fromhex(hex_addr)
    return str(ipaddress.IPv4Address(raw[::-1]))


def _decode_proc_ipv6(hex_addr: str) -> str:
    raw = bytes.fromhex(hex_addr)
    words = [raw[i : i + 4][::-1] for i in range(0, 16, 4)]
    return str(ipaddress.IPv6Address(b"".join(words)))


def _current_process_socket_inodes(fd_dir: Path = Path("/proc/self/fd")) -> set[str]:
    """Coleta inodes de sockets abertos pelo processo atual (Linux /proc)."""

    inodes: set[str] = set()
    if not fd_dir.is_dir():
        return inodes
    for entry in fd_dir.iterdir():
        try:
            target = os.readlink(entry)
        except OSError:
            continue
        if target.startswith("socket:[") and target.endswith("]"):
            inodes.add(target[8:-1])
    return inodes


def _parse_proc_tcp_table(
    table_path: Path,
    *,
    ipv6: bool,
    pid_inodes: set[str] | None,
) -> list[tuple[str, int]]:
    if not table_path.is_file():
        return []
    exposed: list[tuple[str, int]] = []
    try:
        lines = table_path.read_text(encoding="utf-8").splitlines()[1:]
    except OSError:
        return []
    for line in lines:
        parts = line.split()
        if len(parts) < 10:
            continue
        state = parts[3]
        if state != "0A":  # TCP_LISTEN
            continue
        inode = parts[9]
        if pid_inodes is not None and inode not in pid_inodes:
            continue
        local_hex, port_hex = parts[1].split(":", 1)
        try:
            ip_str = _decode_proc_ipv6(local_hex) if ipv6 else _decode_proc_ipv4(local_hex)
            port = int(port_hex, 16)
        except ValueError:
            continue
        if not is_loopback_host(ip_str):
            exposed.append((ip_str, port))
    return exposed


def find_non_loopback_listening_ports(
    *,
    proc_net_tcp: Path = Path("/proc/net/tcp"),
    proc_net_tcp6: Path = Path("/proc/net/tcp6"),
    pid_inodes: set[str] | None = None,
) -> list[tuple[str, int]]:
    """Lista portas TCP em LISTEN fora do loopback (filtrável por inodes do processo)."""

    exposed = _parse_proc_tcp_table(proc_net_tcp, ipv6=False, pid_inodes=pid_inodes)
    exposed.extend(_parse_proc_tcp_table(proc_net_tcp6, ipv6=True, pid_inodes=pid_inodes))
    return exposed


def format_ollama_alert(base_url: str, status: str, *, consecutive_failures: int = 1) -> str:
    """Formata alerta visível de falha do Ollama (sem dependências externas)."""

    return (
        f"[ALERTA YBY HUB] Ollama indisponível em {base_url} "
        f"(falha #{consecutive_failures}): {status}\n"
        "  Ação sugerida: verifique 'systemctl status ollama' ou execute 'ollama serve'.\n"
        "  Política D12: nenhuma chamada à nuvem foi acionada automaticamente."
    )


def emit_ollama_alert(
    base_url: str,
    status: str,
    *,
    consecutive_failures: int = 1,
    stream: TextIO | None = None,
) -> str:
    """Emite alerta visível em stderr (+ sino de terminal quando em TTY)."""

    target = stream if stream is not None else sys.stderr
    message = format_ollama_alert(base_url, status, consecutive_failures=consecutive_failures)
    bell = "\a" if getattr(target, "isatty", lambda: False)() else ""
    target.write(f"{bell}{message}\n")
    target.flush()
    return message


def emit_ollama_recovery(
    base_url: str,
    *,
    failures_before: int,
    stream: TextIO | None = None,
) -> str:
    """Emite notificação em stderr quando o Ollama se recupera após falhas."""

    target = stream if stream is not None else sys.stderr
    message = f"[OK YBY HUB] Ollama recuperado em {base_url} após {failures_before} falha(s)."
    target.write(f"{message}\n")
    target.flush()
    return message


def default_hub_log_path() -> Path:
    custom = os.environ.get("YBY_HUB_LOG", "").strip()
    if custom:
        return Path(custom).expanduser()
    return Path.home() / ".local" / "state" / "yby-seed" / "hub.log"


def setup_logging(*, log_path: Path | None = None) -> None:
    """stderr + arquivo local (sem nuvem, sem porta)."""

    path = log_path or default_hub_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    for handler in (
        logging.StreamHandler(sys.stderr),
        logging.FileHandler(path, encoding="utf-8"),
    ):
        handler.setFormatter(fmt)
        root.addHandler(handler)


def check_ollama(base_url: str, *, timeout: float, session: Any | None = None) -> str:
    """Devolve 'ok' ou uma mensagem de erro curta."""

    url = f"{base_url.rstrip('/')}/api/tags"
    client = session or requests
    try:
        response = client.get(url, timeout=timeout)
    except requests.RequestException as exc:
        return f"indisponível ({exc})"
    if response.status_code >= 400:
        return f"HTTP {response.status_code}"
    return "ok"


def run_loop(
    *,
    base_url: str,
    interval: float,
    timeout: float,
    max_ticks: int | None = None,
    session: Any | None = None,
    alert_stream: TextIO | None = None,
) -> int:
    """Loop de saúde com alerta visível em falha e aviso de recuperação."""

    if not is_loopback_ollama_url(base_url):
        logger.error("URL Ollama fora do loopback: %s", base_url)
        return 2

    client = session
    owns_client = False
    if client is None:
        client = requests.Session()
        owns_client = True
    tick = 0
    consecutive_failures = 0
    logger.info("YBY hub ativo; Ollama=%s; intervalo=%ss", base_url, interval)
    try:
        while max_ticks is None or tick < max_ticks:
            status = check_ollama(base_url, timeout=timeout, session=client)
            if status == "ok":
                logger.info("ollama=%s", status)
                if consecutive_failures > 0:
                    emit_ollama_recovery(
                        base_url,
                        failures_before=consecutive_failures,
                        stream=alert_stream,
                    )
                    consecutive_failures = 0
            else:
                consecutive_failures += 1
                logger.warning("ollama falhou: %s", status)
                emit_ollama_alert(
                    base_url,
                    status,
                    consecutive_failures=consecutive_failures,
                    stream=alert_stream,
                )
            tick += 1
            if max_ticks is not None and tick >= max_ticks:
                break
            time.sleep(interval)
    finally:
        if owns_client:
            client.close()
    return 0


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Valor inválido em %s=%r; usando default %.1f", name, raw, default)
        return default
    return value


def main(argv: list[str] | None = None) -> int:
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(description="YBY hub keepalive")
    parser.add_argument(
        "--interval",
        type=float,
        default=_env_float("YBY_HUB_INTERVAL", DEFAULT_INTERVAL_SECONDS),
        help="Segundos entre checagens",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Uma checagem e sai",
    )
    parser.add_argument(
        "--check-ports",
        action="store_true",
        help="Valida que configuração e sockets do hub restringem-se ao loopback",
    )
    args = parser.parse_args(argv)

    setup_logging()

    if args.check_ports:
        violations = validate_loopback_config(os.environ)
        exposed = find_non_loopback_listening_ports(pid_inodes=_current_process_socket_inodes())
        for ip_addr, port in exposed:
            violations.append(f"porta exposta fora do loopback pelo processo: {ip_addr}:{port}")
        if violations:
            for item in violations:
                logger.error("loopback violado: %s", item)
                sys.stderr.write(f"[ALERTA YBY HUB] {item}\n")
            sys.stderr.flush()
            return 2
        logger.info("loopback=ok (nenhuma porta ou configuração fora do loopback)")
        print("loopback: OK (nenhuma porta exposta fora de 127.0.0.1/::1)")
        return 0

    base_url = os.environ.get("YBY_OLLAMA_BASE_URL", "").strip() or DEFAULT_OLLAMA_BASE_URL
    if not is_loopback_ollama_url(base_url):
        logger.error("YBY_OLLAMA_BASE_URL precisa ser loopback: %s", base_url)
        return 2

    timeout = _env_float("YBY_HUB_TIMEOUT", DEFAULT_TIMEOUT_SECONDS)
    if args.once:
        status = check_ollama(base_url, timeout=max(timeout, 0.1))
        if status == "ok":
            logger.info("ollama=%s", status)
            return 0
        logger.warning("ollama falhou: %s", status)
        emit_ollama_alert(base_url, status, consecutive_failures=1)
        return 1
    return run_loop(
        base_url=base_url,
        interval=max(args.interval, 1.0),
        timeout=max(timeout, 0.1),
        max_ticks=None,
    )


if __name__ == "__main__":
    sys.exit(main())
