"""Caminhos do atualizador. `YBY_ROUTER_ROOT` isola testes em diretório temporário."""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def repo_root() -> Path:
    override = os.environ.get("YBY_ROUTER_ROOT", "").strip()
    if override:
        return Path(override)
    return PACKAGE_DIR.parent


def data_dir() -> Path:
    path = repo_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def lanes_seed_path() -> Path:
    override = os.environ.get("YBY_LANES_SEED", "").strip()
    if override:
        return Path(override)
    return repo_root() / "config" / "lanes.seed.json"


def catalog_path() -> Path:
    return data_dir() / "openrouter_models.json"


def catalog_prev_path() -> Path:
    return data_dir() / "openrouter_models.prev.json"


def rankings_path() -> Path:
    return data_dir() / "external_rankings.json"


def router_config_path() -> Path:
    return data_dir() / "router_config.json"


def router_config_prev_path() -> Path:
    return data_dir() / "router_config.prev.json"


def weekly_diff_path() -> Path:
    return data_dir() / "weekly_diff.md"


def db_path() -> Path:
    return data_dir() / "yby_router.db"


def canary_prompts_path() -> Path:
    return repo_root() / "tests" / "canary_prompts.json"
