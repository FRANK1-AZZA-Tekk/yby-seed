"""Testes de regressão de UX do CLI e execução segura da rodada de debug."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from src.actions.runner import run_command
from src.main import cli


def test_run_command_binario_inexistente_retorna_127_sem_traceback(tmp_path: Path) -> None:
    result = run_command(
        "binario_que_nao_existe_yby_test",
        project_root=tmp_path,
        input_fn=lambda: "s",
        output_fn=lambda _line: None,
    )
    assert result.approved is True
    assert result.executed is False
    assert result.exit_code == 127
    assert "comando não encontrado" in result.stderr


def test_run_command_oserror_retorna_126_sem_traceback(tmp_path: Path) -> None:
    def _deny(*_args: object, **_kwargs: object) -> object:
        raise PermissionError("permissão negada")

    result = run_command(
        "ls",
        project_root=tmp_path,
        runner=_deny,  # type: ignore[arg-type]
        output_fn=lambda _line: None,
    )
    assert result.approved is True
    assert result.executed is False
    assert result.exit_code == 126
    assert "falha ao executar" in result.stderr


def test_cli_recall_rejeita_limit_invalido_e_consulta_vazia(tmp_path: Path) -> None:
    runner = CliRunner()
    env = {"YBY_VAULT_PATH": str(tmp_path)}

    for bad_limit in ("0", "-1"):
        res = runner.invoke(cli, ["recall", "--limit", bad_limit, "teste"], env=env)
        assert res.exit_code == 2

    empty = runner.invoke(cli, ["recall", "   "], env=env)
    assert empty.exit_code == 1
    assert "Informe uma consulta" in empty.output


def test_cli_note_rejeita_conteudo_vazio_e_aceita_valido(tmp_path: Path) -> None:
    runner = CliRunner()
    env = {"YBY_VAULT_PATH": str(tmp_path)}

    empty = runner.invoke(cli, ["note", "titulo", "   "], env=env)
    assert empty.exit_code == 1
    assert "Informe o conteúdo da nota" in empty.output
    assert not (tmp_path / "titulo.md").exists()

    ok = runner.invoke(cli, ["note", "titulo", "conteúdo válido"], env=env)
    assert ok.exit_code == 0
    assert (tmp_path / "titulo.md").read_text(encoding="utf-8") == "conteúdo válido\n"


def test_cli_hub_rejeita_intervalo_nao_positivo() -> None:
    runner = CliRunner()
    for bad_interval in ("0", "-5"):
        res = runner.invoke(cli, ["hub", "--once", "--interval", bad_interval])
        assert res.exit_code == 2
