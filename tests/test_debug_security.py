"""Testes de regressão de segurança (D10 / D3 / D12) da rodada de debug."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.memory.auto_note import (
    AutoNoteClassifierError,
    classify_sensitivity,
    classify_with_local_llm,
)
from src.safety.policy import decide, default_policy_path, load_policy
from src.security.cloud_sanitizer import sanitize_for_cloud


@pytest.mark.parametrize(
    ("secret", "label"),
    [
        ("sk-or-v1-1234567890abcdef1234567890abcdef1234567890abcdef", "openrouter"),
        ("sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz1234567890", "openai_proj"),
        ("sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz1234567890", "anthropic"),
        ("xai-abc123-def456-ghi789-jkl012", "xai_hyphen"),
    ],
)
def test_api_keys_com_hifen_sao_redigidas_e_bloqueadas_em_d10(secret: str, label: str) -> None:
    prompt = f"Minha chave {label} é {secret}"

    sanitized = sanitize_for_cloud(prompt)
    assert sanitized.redactions >= 1
    assert "secret" in sanitized.by_type
    assert secret not in sanitized.text
    assert secret[:12] not in sanitized.text

    decision = classify_sensitivity(prompt)
    assert decision.action == "ask"
    assert "secret" in decision.reason


def test_telefone_nao_gera_falso_positivo_dentro_de_identificador_alfanumerico() -> None:
    text = "Build id abcdef1234567890 concluído com sucesso."
    result = sanitize_for_cloud(text)
    assert result.redactions == 0
    assert result.text == text

    phone_text = "Ligue para +55 (11) 98765-4321 amanhã."
    phone_res = sanitize_for_cloud(phone_text)
    assert phone_res.by_type.get("phone") == 1
    assert "[PHONE_REDACTED]" in phone_res.text


@pytest.mark.parametrize(
    "command",
    [
        "rm -fr /",
        "rm -r -f /",
        "rm --recursive --force /",
        "rm -rf /*",
        "rm -rf ///",
        "rm -rf /.",
        "rm -rf /;echo ok",
        "rm -rf /&&true",
    ],
)
def test_variacoes_destrutivas_de_rm_na_raiz_sao_recusadas(tmp_path: Path, command: str) -> None:
    policy = load_policy(default_policy_path())
    decision = decide(command, policy=policy, project_root=tmp_path)
    assert decision.action == "refuse", decision


def test_rm_em_subpasta_continua_ask(tmp_path: Path) -> None:
    policy = load_policy(default_policy_path())
    decision = decide("rm -rf /tmp/cache", policy=policy, project_root=tmp_path)
    assert decision.action == "ask", decision


@pytest.mark.parametrize(
    "command",
    [
        "ls > /tmp/out",
        "cat README.md >> /tmp/leak",
        "cat < /etc/passwd",
        "git -C /etc diff",
        "git -C ../fora status",
        "git --git-dir=/etc/.git status",
        "git --work-tree=/etc diff",
    ],
)
def test_redirecionamento_e_git_fora_do_projeto_pedem_confirmacao(
    tmp_path: Path,
    command: str,
) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "README.md").write_text("ok\n", encoding="utf-8")
    policy = load_policy(default_policy_path())
    decision = decide(command, policy=policy, project_root=root)
    assert decision.action == "ask", decision


def test_git_c_dentro_do_projeto_continua_run(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    sub = root / "sub"
    sub.mkdir(parents=True)
    policy = load_policy(default_policy_path())
    assert decide("git -C . status", policy=policy, project_root=root).action == "run"
    assert decide("git -C sub status", policy=policy, project_root=root).action == "run"


def test_auto_note_classifier_bloqueia_ollama_nao_loopback_sem_chamar_rede(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"http": False}

    def _boom(*_args: object, **_kwargs: object) -> object:
        called["http"] = True
        raise AssertionError("não deve chamar HTTP para URL não-loopback")

    monkeypatch.setattr("src.memory.auto_note.requests.post", _boom)

    with pytest.raises(AutoNoteClassifierError, match="loopback"):
        classify_with_local_llm(
            "Meu teclado é ABNT2",
            "Ótimo",
            environ={"YBY_OLLAMA_BASE_URL": "http://192.0.2.1:11434"},
        )
    assert called["http"] is False
