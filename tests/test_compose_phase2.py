"""Fase 2 — contrato do Compose opcional (tags fixas, MQTT, senha, memória)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "docker-compose.yml"
MOSQUITTO_CONF = ROOT / "config" / "mosquitto" / "mosquitto.conf"
MOSQUITTO_ACL = ROOT / "config" / "mosquitto" / "acl"
MOSQUITTO_PASSWD = ROOT / "config" / "mosquitto" / "passwd"

_MEM_RE = re.compile(r"^(\d+(?:\.\d+)?)([kmg])b?$", re.IGNORECASE)
_LATEST_RE = re.compile(r"(^|/|:)latest$", re.IGNORECASE)
_DEFAULT_PW_MARKERS = ("changeme", "local-only", "postgres123")


def _load_compose() -> dict:
    data = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "services" in data
    return data


def _mem_to_mb(raw: object) -> float:
    text = str(raw).strip().lower()
    match = _MEM_RE.match(text)
    if not match:
        raise AssertionError(f"mem_limit inválido: {raw!r}")
    value = float(match.group(1))
    unit = match.group(2)
    if unit == "k":
        return value / 1024.0
    if unit == "g":
        return value * 1024.0
    return value


def _image_tag(image: str) -> str:
    if "@" in image:
        return image.split("@", 1)[1]
    if ":" not in image.rsplit("/", 1)[-1]:
        return ""
    return image.rsplit(":", 1)[-1]


def test_compose_rejeita_latest_e_senha_default() -> None:
    data = _load_compose()
    services = data["services"]
    for name, spec in services.items():
        image = str(spec.get("image") or "")
        if not image:
            continue
        tag = _image_tag(image)
        assert tag, f"{name} precisa de tag explícita: {image}"
        assert not _LATEST_RE.search(image), f"{name} usa tag flutuante: {image}"
        assert tag.lower() != "latest", f"{name} usa :latest"

    postgres = services["postgres"]
    password = str(postgres["environment"]["POSTGRES_PASSWORD"])
    assert "YBY_PG_PASSWORD" in password
    assert ":-" not in password, "senha do Postgres não pode ter default no Compose"
    assert ":?" in password, "Compose deve exigir YBY_PG_PASSWORD"
    lowered = password.lower()
    assert not any(marker in lowered for marker in _DEFAULT_PW_MARKERS)


def test_compose_mosquitto_pin_e_arquivos_de_auth() -> None:
    data = _load_compose()
    mosquitto = data["services"]["mosquitto"]
    image = str(mosquitto["image"])
    tag = _image_tag(image)
    version = tag.split("-", 1)[0]
    parts = [int(p) for p in version.split(".") if p.isdigit()]
    assert parts >= [2, 1, 4], f"Mosquitto precisa ser >= 2.1.4, veio {image}"

    conf = MOSQUITTO_CONF.read_text(encoding="utf-8")
    assert "allow_anonymous false" in conf
    assert "password_file" in conf
    assert "acl_file" in conf
    assert "message_size_limit 256000" in conf
    assert MOSQUITTO_ACL.is_file()
    assert MOSQUITTO_PASSWD.is_file()
    volumes = " ".join(str(v) for v in mosquitto.get("volumes") or [])
    assert "mosquitto.conf" in volumes
    assert "acl" in volumes
    assert "passwd" in volumes


def test_compose_hardening_e_teto_de_memoria() -> None:
    data = _load_compose()
    total_mb = 0.0
    for name, spec in data["services"].items():
        assert spec.get("mem_limit"), f"{name} sem mem_limit"
        total_mb += _mem_to_mb(spec["mem_limit"])
        dropped = spec.get("cap_drop") or []
        assert "ALL" in dropped, f"{name} precisa cap_drop ALL"
        opts = [str(x) for x in (spec.get("security_opt") or [])]
        assert any("no-new-privileges" in item for item in opts), f"{name} sem no-new-privileges"
    assert total_mb < 6 * 1024, f"soma de memória {total_mb} MB excede 6 GB"
