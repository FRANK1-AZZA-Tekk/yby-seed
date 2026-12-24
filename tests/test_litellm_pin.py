"""LiteLLM precisa de teto de versão em pyproject e requirements."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_LITELLM_LINE = re.compile(r"^litellm\s*(.+)$", re.IGNORECASE)


def _litellm_spec(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.name == "pyproject.toml":
        match = re.search(r'"litellm([^"]*)"', text)
        assert match, f"litellm ausente em {path}"
        return match.group(1)
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        found = _LITELLM_LINE.match(stripped)
        if found:
            return found.group(1)
    raise AssertionError(f"litellm ausente em {path}")


def test_litellm_tem_teto_em_pyproject_e_requirements() -> None:
    for rel in ("pyproject.toml", "requirements.txt"):
        spec = _litellm_spec(ROOT / rel)
        assert "<" in spec, f"{rel} sem teto superior para litellm: {spec!r}"
        assert ">=" in spec, f"{rel} sem piso para litellm: {spec!r}"
