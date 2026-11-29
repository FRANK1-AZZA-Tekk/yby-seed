"""Hub keepalive da plataforma: checagem Ollama, alerta visível e loopback."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import requests

from src.platform.hub import (
    check_ollama,
    emit_ollama_alert,
    find_non_loopback_listening_ports,
    is_loopback_host,
    main,
    run_loop,
    validate_loopback_config,
)


class _Resp:
    def __init__(self, status: int) -> None:
        self.status_code = status


class _Session:
    def __init__(self, response: _Resp | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.urls: list[str] = []

    def get(self, url: str, **_kwargs: object) -> _Resp:
        self.urls.append(url)
        if self.error:
            raise self.error
        assert self.response is not None
        return self.response


class _SequenceSession:
    def __init__(self, steps: list[_Resp | Exception]) -> None:
        self.steps = list(steps)
        self.urls: list[str] = []

    def get(self, url: str, **_kwargs: object) -> _Resp:
        self.urls.append(url)
        item = self.steps.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _TtyStringIO(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_check_ollama_ok() -> None:
    session = _Session(_Resp(200))
    assert check_ollama("http://127.0.0.1:11434", timeout=1, session=session) == "ok"
    assert session.urls == ["http://127.0.0.1:11434/api/tags"]


def test_check_ollama_erro() -> None:
    session = _Session(error=requests.ConnectionError("down"))
    status = check_ollama("http://127.0.0.1:11434", timeout=1, session=session)
    assert "indisponível" in status


def test_run_loop_once() -> None:
    stream = io.StringIO()
    code = run_loop(
        base_url="http://127.0.0.1:9",
        interval=1.0,
        timeout=0.1,
        max_ticks=1,
        alert_stream=stream,
    )
    assert code == 0
    assert "[ALERTA YBY HUB]" in stream.getvalue()


def test_main_once(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("YBY_OLLAMA_BASE_URL", "http://127.0.0.1:9")
    assert main(["--once"]) == 1
    captured = capsys.readouterr()
    assert "[ALERTA YBY HUB]" in captured.err
    assert "D12" in captured.err


def test_run_loop_emite_alerta_visivel_e_recuperacao(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.platform.hub.time.sleep", lambda _s: None)
    session = _SequenceSession(
        [
            requests.ConnectionError("ollama parado"),
            _Resp(503),
            _Resp(200),
        ]
    )
    stream = io.StringIO()

    code = run_loop(
        base_url="http://127.0.0.1:11434",
        interval=1.0,
        timeout=0.5,
        max_ticks=3,
        session=session,
        alert_stream=stream,
    )

    assert code == 0
    output = stream.getvalue()
    assert "(falha #1)" in output
    assert "(falha #2): HTTP 503" in output
    assert "[OK YBY HUB] Ollama recuperado em http://127.0.0.1:11434 após 2 falha(s)." in output


def test_emit_ollama_alert_usa_bell_apenas_em_tty() -> None:
    non_tty = io.StringIO()
    emit_ollama_alert("http://127.0.0.1:11434", "HTTP 500", stream=non_tty)
    assert "\a" not in non_tty.getvalue()
    assert "[ALERTA YBY HUB]" in non_tty.getvalue()

    tty = _TtyStringIO()
    emit_ollama_alert("http://127.0.0.1:11434", "HTTP 500", stream=tty)
    assert tty.getvalue().startswith("\a[ALERTA YBY HUB]")


def test_validate_loopback_config_aceita_e_bloqueia() -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("[::1]") is True
    assert is_loopback_host("0.0.0.0") is False
    assert is_loopback_host("::") is False
    assert is_loopback_host("192.168.1.10") is False

    assert (
        validate_loopback_config(
            {
                "YBY_OLLAMA_BASE_URL": "http://127.0.0.1:11434",
                "FASTAPI_HOST": "127.0.0.1",
            }
        )
        == []
    )

    violations = validate_loopback_config(
        {
            "YBY_OLLAMA_BASE_URL": "http://192.168.1.50:11434",
            "FASTAPI_HOST": "0.0.0.0",
        }
    )
    assert len(violations) == 2
    assert any("YBY_OLLAMA_BASE_URL" in v for v in violations)
    assert any("FASTAPI_HOST" in v for v in violations)


def test_find_non_loopback_listening_ports_parseia_proc_net_tcp(tmp_path: Path) -> None:
    # 0100007F = 127.0.0.1 (loopback), 00000000 = 0.0.0.0 (público), porta 1F90 = 8080
    tcp_table = tmp_path / "tcp"
    tcp_table.write_text(
        "  sl local_address rem_address st tx_q rx_q tr tm->when retrnsmt uid timeout inode\n"
        "   0: 0100007F:2C4A 00000000:0000 0A 0:0 0:0 0 1000 0 11111\n"
        "   1: 00000000:1F90 00000000:0000 0A 0:0 0:0 0 1000 0 22222\n"
        "   2: 00000000:1F91 00000000:0000 01 0:0 0:0 0 1000 0 33333\n",
        encoding="utf-8",
    )
    empty_tcp6 = tmp_path / "tcp6"
    empty_tcp6.write_text("  sl local_address rem_address st\n", encoding="utf-8")

    assert find_non_loopback_listening_ports(
        proc_net_tcp=tcp_table,
        proc_net_tcp6=empty_tcp6,
    ) == [("0.0.0.0", 8080)]
    assert (
        find_non_loopback_listening_ports(
            proc_net_tcp=tcp_table,
            proc_net_tcp6=empty_tcp6,
            pid_inodes={"11111"},
        )
        == []
    )


def test_main_check_ports_ok_e_bloqueio(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("YBY_HUB_LOG", str(tmp_path / "hub.log"))
    monkeypatch.setenv("YBY_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("FASTAPI_HOST", "127.0.0.1")
    assert main(["--check-ports"]) == 0
    assert "loopback: OK" in capsys.readouterr().out

    monkeypatch.setenv("FASTAPI_HOST", "0.0.0.0")
    assert main(["--check-ports"]) == 2
    assert "FASTAPI_HOST fora do loopback" in capsys.readouterr().err
