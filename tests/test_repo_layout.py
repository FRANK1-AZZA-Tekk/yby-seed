"""Invariantes de layout do repositório (Fase 3 — limpeza estrutural)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_core_governance_files_exist() -> None:
    for rel in (
        "DECISIONS.md",
        "ARCHITECTURE.md",
        "README.md",
        "docs/README.md",
        "docs/PRIVACY.md",
        "docs/REQUIREMENTS.md",
        "litellm_config.yaml",
        ".env.example",
        "requirements.txt",
        "requirements-dev.txt",
        "requirements-hashed.txt",
        "requirements-dev-hashed.txt",
        "config/safety-allowlist.txt",
        "config/agent-policy.yaml",
        "scripts/doctor.py",
        "scripts/README.md",
        "evals/README.md",
        "evals/ptbr_basico.json",
        "evals/rag_ptbr.json",
        "yby.py",
    ):
        assert (ROOT / rel).is_file(), f"missing required path: {rel}"


def test_historical_docs_archived() -> None:
    hist = ROOT / "docs" / "archive" / "historical"
    assert hist.is_dir()
    assert (hist / "README.md").is_file()
    # Sample of moved historical docs (not v1 guides)
    for name in (
        "ARCHITECTURE.md",
        "QUICKSTART.md",
        "ROADMAP.md",
        "AUTO_EVOLUTION.md",
    ):
        assert (hist / name).is_file(), f"expected archived doc: {name}"
    # Must not remain at docs/ root
    assert not (ROOT / "docs" / "QUICKSTART.md").exists()
    # Pasta docs/architecture/ é para specs atuais (ex.: Agent Feed);
    # o ARCHITECTURE.md histórico permanece só em archive/historical/.
    arch = ROOT / "docs" / "architecture"
    if arch.exists():
        assert arch.is_dir()
        assert not (arch / "ARCHITECTURE.md").exists()
        assert (arch / "yby-agent-feed-and-plugins.md").is_file()


def test_skill_catalog_has_skill_md() -> None:
    skills = ROOT / "skills"
    assert skills.is_dir()
    skill_files = list(skills.glob("*/SKILL.md"))
    assert len(skill_files) >= 1, "expected at least one skills/*/SKILL.md"


def test_tests_requirements_redirects_to_dev() -> None:
    text = (ROOT / "tests" / "requirements.txt").read_text(encoding="utf-8")
    assert "-r ../requirements-dev.txt" in text
