"""Testes operacionais da Fase P: backup/restauração, loopback e prontidão systemd/reboot."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from click.testing import CliRunner

from src.main import cli

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKUP_SCRIPT = REPO_ROOT / "scripts" / "backup-vault.sh"
INSTALL_HUB_SCRIPT = REPO_ROOT / "scripts" / "install-hub-service.sh"
HUB_UNIT_SCRIPTS = REPO_ROOT / "scripts" / "yby-hub.service"
HUB_UNIT_DEPLOY = REPO_ROOT / "deploy" / "systemd" / "yby-hub.service"
BACKUP_TIMER = REPO_ROOT / "scripts" / "yby-vault-backup.timer"
BACKUP_SERVICE = REPO_ROOT / "scripts" / "yby-vault-backup.service"


def _run_bash(
    script: Path,
    args: list[str],
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    merged_env = dict(os.environ)
    merged_env.update(env)
    return subprocess.run(
        ["bash", str(script), *args],
        env=merged_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_backup_e_restauracao_real_do_vault(tmp_path: Path) -> None:
    vault_src = tmp_path / "vault_origem"
    (vault_src / "auto").mkdir(parents=True)
    (vault_src / ".yby").mkdir(parents=True)
    (vault_src / "notas.md").write_text(
        "# Nota principal\nConteúdo importante do vault.\n",
        encoding="utf-8",
    )
    (vault_src / "auto" / "2026-11-29-pref.md").write_text(
        "Prefiro respostas curtas.\n",
        encoding="utf-8",
    )
    (vault_src / ".yby" / "index.json").write_text('{"notes": 2}\n', encoding="utf-8")

    backup_dir = tmp_path / "backups"
    backup_proc = _run_bash(
        BACKUP_SCRIPT,
        [],
        {"YBY_VAULT_PATH": str(vault_src), "YBY_BACKUP_DIR": str(backup_dir)},
    )
    assert backup_proc.returncode == 0, backup_proc.stderr
    archives = sorted(backup_dir.glob("yby-vault-*.tar.gz"))
    assert len(archives) == 1

    restore_dest = tmp_path / "vault_restaurado"
    restore_proc = _run_bash(
        BACKUP_SCRIPT,
        ["--restore", str(archives[0])],
        {"YBY_VAULT_PATH": str(restore_dest)},
    )
    assert restore_proc.returncode == 0, restore_proc.stderr
    assert (restore_dest / "notas.md").read_text(encoding="utf-8") == (
        "# Nota principal\nConteúdo importante do vault.\n"
    )
    assert (restore_dest / "auto" / "2026-11-29-pref.md").read_text(encoding="utf-8") == (
        "Prefiro respostas curtas.\n"
    )
    assert (restore_dest / ".yby" / "index.json").read_text(encoding="utf-8") == '{"notes": 2}\n'


def test_restore_recusa_sobrescrever_pasta_nao_vazia(tmp_path: Path) -> None:
    vault_src = tmp_path / "vault_origem"
    vault_src.mkdir()
    (vault_src / "a.md").write_text("original\n", encoding="utf-8")

    backup_dir = tmp_path / "backups"
    backup_proc = _run_bash(
        BACKUP_SCRIPT,
        [],
        {"YBY_VAULT_PATH": str(vault_src), "YBY_BACKUP_DIR": str(backup_dir)},
    )
    assert backup_proc.returncode == 0, backup_proc.stderr
    archive = next(backup_dir.glob("yby-vault-*.tar.gz"))

    occupied_dest = tmp_path / "vault_ocupado"
    occupied_dest.mkdir()
    sentinel = occupied_dest / "existente.md"
    sentinel.write_text("nao sobrescrever\n", encoding="utf-8")

    restore_proc = _run_bash(
        BACKUP_SCRIPT,
        ["--restore", str(archive)],
        {"YBY_VAULT_PATH": str(occupied_dest)},
    )
    assert restore_proc.returncode != 0
    assert "não está vazia" in restore_proc.stderr
    assert sentinel.read_text(encoding="utf-8") == "nao sobrescrever\n"
    assert not (occupied_dest / "a.md").exists()


def test_backup_retencao_mantem_ultimos_7(tmp_path: Path) -> None:
    vault_src = tmp_path / "vault"
    vault_src.mkdir()
    backup_dir = tmp_path / "backups"

    for idx in range(1, 10):
        (vault_src / "estado.md").write_text(f"versao-{idx}\n", encoding="utf-8")
        proc = _run_bash(
            BACKUP_SCRIPT,
            [],
            {
                "YBY_VAULT_PATH": str(vault_src),
                "YBY_BACKUP_DIR": str(backup_dir),
                "YBY_BACKUP_KEEP": "7",
                "YBY_BACKUP_STAMP": f"20261129-00000{idx}",
            },
        )
        assert proc.returncode == 0, proc.stderr

    remaining = sorted(p.name for p in backup_dir.glob("yby-vault-*.tar.gz"))
    assert len(remaining) == 7
    assert remaining[0] == "yby-vault-20261129-000003.tar.gz"
    assert remaining[-1] == "yby-vault-20261129-000009.tar.gz"


def test_units_systemd_prontas_para_reboot_e_sincronizadas(tmp_path: Path) -> None:
    scripts_text = HUB_UNIT_SCRIPTS.read_text(encoding="utf-8")
    deploy_text = HUB_UNIT_DEPLOY.read_text(encoding="utf-8")
    assert scripts_text == deploy_text

    for required in (
        "After=network-online.target ollama.service",
        "Wants=network-online.target",
        "Restart=on-failure",
        "RestartSec=10",
        "WantedBy=default.target",
        "ExecStart=__YBY_PYTHON__ -m src.platform.hub",
    ):
        assert required in scripts_text

    timer_text = BACKUP_TIMER.read_text(encoding="utf-8")
    service_text = BACKUP_SERVICE.read_text(encoding="utf-8")
    assert "OnCalendar=daily" in timer_text
    assert "Persistent=true" in timer_text
    assert "YBY_BACKUP_KEEP=7" in service_text

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    install_proc = _run_bash(INSTALL_HUB_SCRIPT, [], {"HOME": str(fake_home)})
    assert install_proc.returncode == 0, install_proc.stderr
    installed_unit = fake_home / ".config" / "systemd" / "user" / "yby-hub.service"
    assert installed_unit.is_file()
    installed_text = installed_unit.read_text(encoding="utf-8")
    assert "__YBY_ROOT__" not in installed_text
    assert "__YBY_PYTHON__" not in installed_text
    assert "WantedBy=default.target" in installed_text


def test_cli_hub_check_ports_e_env_example_loopback(
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("YBY_HUB_LOG", str(tmp_path / "hub.log"))
    monkeypatch.setenv("YBY_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.delenv("FASTAPI_HOST", raising=False)
    monkeypatch.delenv("YBY_HUB_HOST", raising=False)

    ok_res = CliRunner().invoke(cli, ["hub", "--check-ports"])
    assert ok_res.exit_code == 0
    assert "loopback: OK" in ok_res.output

    monkeypatch.setenv("FASTAPI_HOST", "0.0.0.0")
    fail_res = CliRunner().invoke(cli, ["hub", "--check-ports"])
    assert fail_res.exit_code == 2
    assert "FASTAPI_HOST fora do loopback" in fail_res.output

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "FASTAPI_HOST=0.0.0.0" not in env_example
