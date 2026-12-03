"""O1: template yby-vault existe e é estruturalmente válido (offline)."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "docs" / "yby-vault-template"


def test_vault_template_paths_existem() -> None:
    expected = [
        TEMPLATE / "00-inbox" / ".gitkeep",
        TEMPLATE / "01-specs" / "TEMPLATE_YBY_SPEC.md",
        TEMPLATE / "02-architecture" / "TOPOLOGIA_MALHA_YBY.canvas",
        TEMPLATE / "03-hardware" / "INVENTARIO_NOS_YBY.base",
        TEMPLATE / "03-hardware" / "nodes" / "pc-hub.md",
        TEMPLATE / "03-hardware" / "nodes" / "xiaomi-12.md",
        TEMPLATE / "03-hardware" / "nodes" / "moto-edge-30-phonebox.md",
        TEMPLATE / "03-hardware" / "nodes" / "t-watch-s3-plus.md",
        TEMPLATE / "03-hardware" / "nodes" / "yby-glass.md",
        TEMPLATE / "03-hardware" / "nodes" / "cybertupa.md",
    ]
    missing = [str(p.relative_to(ROOT)) for p in expected if not p.is_file()]
    assert missing == []


def test_topologia_canvas_json_valido() -> None:
    raw = (TEMPLATE / "02-architecture" / "TOPOLOGIA_MALHA_YBY.canvas").read_text(encoding="utf-8")
    data = json.loads(raw)
    assert isinstance(data.get("nodes"), list) and data["nodes"]
    assert isinstance(data.get("edges"), list)


def test_inventario_base_tem_filters_e_views() -> None:
    text = (TEMPLATE / "03-hardware" / "INVENTARIO_NOS_YBY.base").read_text(encoding="utf-8")
    assert re.search(r"(?m)^filters:\s*$", text)
    assert re.search(r"(?m)^views:\s*$", text)
    assert re.search(r"(?m)^properties:\s*$", text)


def test_spec_template_frontmatter_obrigatorio() -> None:
    text = (TEMPLATE / "01-specs" / "TEMPLATE_YBY_SPEC.md").read_text(encoding="utf-8")
    assert text.startswith("---\n")
    end = text.find("\n---\n", 4)
    assert end > 0
    front = text[4:end]
    assert "spec_id:" in front
    assert "offline_ready:" in front
