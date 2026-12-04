#!/usr/bin/env python3
"""Gate U0: hex do CSS seed vs YBY_HEX_* do watch (quando o clone estiver disponível).

Uso:
  python3 scripts/check_u0_tokens.py
  YBY_WATCH_ROOT=/path/to/yby-watch python3 scripts/check_u0_tokens.py

Exit 0 = OK; 1 = drift; 2 = CSS seed inválido.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS_CANDIDATES = [
    ROOT / "ui" / "cockpit" / "src" / "styles" / "tokens.css",
    ROOT / "docs" / "ui" / "tokens.css",
]

# SoT produto (DESIGN.md) — valores esperados no CSS.
EXPECTED_CSS = {
    "--yby-color-bg": "#000000",
    "--yby-color-fg": "#ffffff",
    "--yby-color-muted": "#8a8f98",
    "--yby-color-dim": "#3a3f46",
    "--yby-color-line": "#1a1d21",
    "--yby-color-critical": "#ff3b30",
}

# Nomes típicos no firmware (yby_ui_theme.h / macros YBY_HEX_*).
WATCH_HEX_TO_CSS = {
    "YBY_HEX_BG": "--yby-color-bg",
    "YBY_HEX_FG": "--yby-color-fg",
    "YBY_HEX_MUTED": "--yby-color-muted",
    "YBY_HEX_DIM": "--yby-color-dim",
    "YBY_HEX_LINE": "--yby-color-line",
    "YBY_HEX_CRITICAL": "--yby-color-critical",
}

_CSS_VAR_RE = re.compile(
    r"(--yby-color-[a-z0-9-]+)\s*:\s*(#[0-9A-Fa-f]{6})\s*;"
)
_WATCH_HEX_RE = re.compile(
    r"#\s*define\s+(YBY_HEX_[A-Z0-9_]+)\s+0x([0-9A-Fa-f]{6})"
)


def _norm(hex_color: str) -> str:
    return hex_color.lower()


def _parse_css(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    return {_norm_key(k): _norm(v) for k, v in _CSS_VAR_RE.findall(text)}


def _norm_key(key: str) -> str:
    return key.strip()


def _find_watch_header(watch_root: Path) -> Path | None:
    candidates = list(watch_root.rglob("yby_ui_theme.h"))
    return candidates[0] if candidates else None


def _parse_watch(header: Path) -> dict[str, str]:
    text = header.read_text(encoding="utf-8", errors="replace")
    out: dict[str, str] = {}
    for name, hex6 in _WATCH_HEX_RE.findall(text):
        out[name] = f"#{hex6.lower()}"
    return out


def main() -> int:
    css_path = next((p for p in CSS_CANDIDATES if p.is_file()), None)
    if css_path is None:
        print("ERRO: tokens.css não encontrado no seed", file=sys.stderr)
        return 2

    found = _parse_css(css_path)
    errors: list[str] = []
    for var, expected in EXPECTED_CSS.items():
        got = found.get(var)
        if got is None:
            errors.append(f"CSS falta {var}")
        elif got != expected:
            errors.append(f"CSS {var}={got} esperado {expected}")

    forbidden = "#00ff66"
    if any(v == forbidden for v in found.values()):
        errors.append("CSS contém Silicon Green #00FF66 (proibido no produto)")

    env_watch = os.environ.get("YBY_WATCH_ROOT", "").strip()
    watch_root: Path | None = Path(env_watch).expanduser() if env_watch else None
    if watch_root is None or not watch_root.is_dir():
        sibling = ROOT.parent / "yby-watch"
        watch_root = sibling if sibling.is_dir() else None

    if watch_root is not None and watch_root.is_dir():
        header = _find_watch_header(watch_root)
        if header is None:
            print(f"AVISO: yby_ui_theme.h não achado em {watch_root} — skip sync watch")
        else:
            watch_hex = _parse_watch(header)
            for macro, css_var in WATCH_HEX_TO_CSS.items():
                w = watch_hex.get(macro)
                c = found.get(css_var)
                if w is None:
                    errors.append(f"watch falta {macro} em {header}")
                elif c is not None and w != c:
                    errors.append(f"drift {macro}={w} vs {css_var}={c}")
            print(f"OK watch header: {header}")
    else:
        print("AVISO: yby-watch ausente — gate CSS-only (defina YBY_WATCH_ROOT para sync)")

    if errors:
        for line in errors:
            print(f"FALHA: {line}", file=sys.stderr)
        return 1

    print(f"OK U0 tokens: {css_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
