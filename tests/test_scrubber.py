"""Scrubber local: máscaras, Luhn/CPF e ausência de vazamento em log."""

from __future__ import annotations

from loguru import logger

from src.yby_seed.security.scrubber import restore_text, scrub_text

# CPF e CNPJ com dígitos verificadores válidos (valores de teste públicos).
_VALID_CPF = "529.982.247-25"
_VALID_CNPJ = "04.252.011/0001-10"
_VALID_CARD = "4111111111111111"
_INVALID_CARD = "4111111111111112"


def test_masks_api_keys_and_bearer() -> None:
    raw = (
        "OPENAI key sk-abcdefghijklmnopqrstuvwxyz012345 "
        "ghp_abcdefghijklmnopqrstuvwxyz0123 "
        "AIzaSyA-abcdefghijklmnopqrstuvwx "
        "Authorization Bearer abc.def.ghi-jkl"
    )
    result = scrub_text(raw)
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in result.sanitized_text
    assert "ghp_abcdefghijklmnopqrstuvwxyz" not in result.sanitized_text
    assert "AIzaSyA-abcdefghijklmnopqrstuvwx" not in result.sanitized_text
    assert "abc.def.ghi-jkl" not in result.sanitized_text
    assert result.redactions_count.get("api_key", 0) >= 4
    assert result.total >= 4


def test_masks_dotenv_assignments() -> None:
    raw = "PASSWORD=super-secret TOKEN=abcd1234 SECRET=xyz API_KEY=plain-value"
    result = scrub_text(raw)
    assert "super-secret" not in result.sanitized_text
    assert "abcd1234" not in result.sanitized_text
    assert "plain-value" not in result.sanitized_text
    assert result.redactions_count.get("env_secret", 0) >= 3


def test_masks_cpf_cnpj_and_luhn_card() -> None:
    raw = (
        f"CPF {_VALID_CPF} CNPJ {_VALID_CNPJ} "
        f"cartao {_VALID_CARD} ruido {_INVALID_CARD} fim"
    )
    result = scrub_text(raw)
    assert _VALID_CPF not in result.sanitized_text
    assert _VALID_CNPJ not in result.sanitized_text
    assert _VALID_CARD not in result.sanitized_text
    assert _INVALID_CARD in result.sanitized_text
    assert " fim" in result.sanitized_text
    assert result.redactions_count.get("cpf") == 1
    assert result.redactions_count.get("cnpj") == 1
    assert result.redactions_count.get("credit_card") == 1


def test_masks_otp_with_context_and_plain_password() -> None:
    raw = "seu codigo otp 847291 e senha: MinhaSenh@123"
    result = scrub_text(raw)
    assert "847291" not in result.sanitized_text
    assert "MinhaSenh@123" not in result.sanitized_text
    assert result.redactions_count.get("otp") == 1
    assert result.redactions_count.get("password") == 1


def test_reversible_placeholders_stay_in_memory() -> None:
    raw = f"cpf {_VALID_CPF}"
    result = scrub_text(raw, reversible=True)
    assert _VALID_CPF not in result.sanitized_text
    assert restore_text(result) == raw


def test_logs_never_contain_original_secret() -> None:
    secret = "sk-abcdefghijklmnopqrstuvwxyz012345"
    captured: list[str] = []

    def sink(message: object) -> None:
        captured.append(str(message))

    handler_id = logger.add(sink, format="{message}")
    try:
        scrub_text(f"chave {secret}")
    finally:
        logger.remove(handler_id)

    blob = "\n".join(captured)
    assert secret not in blob
    assert "api_key" in blob or "redação" in blob or "redacao" in blob


def test_does_not_redact_snake_case_path_tokens() -> None:
    raw = "leia o vault em /tmp/pytest-of-ubuntu/test_hybrid_t10_blocks_vault_w0/vault/privado.md"
    result = scrub_text(raw)
    assert "test_hybrid_t10_blocks_vault_w0" in result.sanitized_text
    assert result.redactions_count.get("high_entropy", 0) == 0


def test_scrubber_can_be_disabled() -> None:
    raw = "sk-abcdefghijklmnopqrstuvwxyz012345"
    result = scrub_text(raw, environ={"YBY_SCRUBBER": "0"})
    assert result.sanitized_text == raw
    assert result.total == 0
