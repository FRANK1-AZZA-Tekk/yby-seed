"""C6 — doc do Feed registra auth/ACL do broker fora de loopback."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "architecture" / "yby-agent-feed-and-plugins.md"


def test_feed_doc_mentions_mqtt_auth_acl_outside_loopback() -> None:
    text = DOC.read_text(encoding="utf-8")
    lower = text.lower()
    assert "mqtt" in lower
    assert "loopback" in lower or "127.0.0.1" in text
    assert "acl" in lower or "autentica" in lower
    assert "não substitui" in lower or "nao substitui" in lower or "não substitui" in text
