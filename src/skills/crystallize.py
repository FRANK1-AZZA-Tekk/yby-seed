"""Cristalização de skills a partir de execuções bem-sucedidas (SKILL.md + índice)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from src.yby_machine.permissions import MicroAppPermissions, deny_all_permissions

SkillStatus = Literal["draft", "verified", "deprecated"]

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*['\"]?[^\s'\"]+"), r"\1={{SECRET_REDACTED}}"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"), "Bearer {{SECRET_REDACTED}}"),
    (re.compile(r"\bsk-[A-Za-z0-9]{8,}\b"), "{{SECRET_REDACTED}}"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"), "{{SECRET_REDACTED}}"),
    (re.compile(r"(?i)(cookie|set-cookie)\s*[:=]\s*[^\s;]+"), r"\1={{SECRET_REDACTED}}"),
]
_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "{{param_cpf}}"),
    (re.compile(r"\b\d{11}\b"), "{{param_cpf}}"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "{{param_email}}"),
    (re.compile(r"(?<!\d)(?:\+55\s?)?(?:\(?\d{2}\)?\s?)?\d{4,5}-\d{4}(?!\d)"), "{{param_telefone}}"),
]


class ToolCallRecord(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class RunRecord(BaseModel):
    run_id: str
    goal: str
    status: str
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    outcome_summary: str = ""
    permissions_used: dict[str, Any] | None = None
    rollback_hint: str = ""
    permission_violation: bool = False
    csp_violation: bool = False


class CrystallizeResult(BaseModel):
    crystallized: bool
    reason: str
    path: str | None = None
    skill_id: str | None = None
    fingerprint_sha256: str | None = None
    status: str | None = None
    usage_count: int | None = None


class SkillPlan(BaseModel):
    """Passos estruturados; o loader nunca executa shell/código do Markdown."""

    skill_id: str
    status: str
    steps: list[dict[str, Any]]
    required_tools: list[str]
    required_permissions: dict[str, Any]
    allowed: bool
    message: str


def auto_skills_dir(environ: dict[str, str] | None = None) -> Path:
    source = environ if environ is not None else os.environ
    raw = source.get("YBY_AUTO_SKILLS_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path("skills") / "auto"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (text or "").casefold()).strip("-")
    return (cleaned or "skill")[:48]


def sanitize_text(value: str) -> str:
    text = value or ""
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    for pattern, repl in _PII_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _sanitize_obj(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, list):
        return [_sanitize_obj(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _sanitize_obj(v) for k, v in value.items()}
    return value


def normalize_tool_calls(tool_calls: list[ToolCallRecord]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for call in tool_calls:
        args = _sanitize_obj(call.arguments)
        abstract: dict[str, Any] = {}
        if isinstance(args, dict):
            for key, val in args.items():
                if isinstance(val, str) and val and not val.startswith("{{"):
                    abstract[key] = f"{{{{param_{key}}}}}"
                else:
                    abstract[key] = val
        normalized.append({"name": call.name, "arguments": abstract})
    return normalized


def fingerprint_tool_calls(tool_calls: list[ToolCallRecord]) -> str:
    payload = json.dumps(
        normalize_tool_calls(tool_calls),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def should_crystallize(record: RunRecord) -> tuple[bool, str]:
    if record.status != "success":
        return False, "execução sem status success"
    if record.permission_violation or record.csp_violation:
        return False, "houve violação de permissão/CSP"
    if len(record.tool_calls) < 2:
        return False, "menos de 2 tool_calls"
    return True, "ok"


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".yby-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _parse_skill(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md sem frontmatter YAML")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("frontmatter YAML incompleto")
    meta = yaml.safe_load(text[4:end]) or {}
    if not isinstance(meta, dict):
        raise ValueError("frontmatter YAML inválido")
    return meta, text[end + 5 :]


def _dump_skill(meta: dict[str, Any], body: str) -> str:
    front = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{front}\n---\n{body.lstrip()}"


def _index_path(root: Path) -> Path:
    return root / "index.json"


def _load_index(root: Path) -> dict[str, Any]:
    path = _index_path(root)
    if not path.is_file():
        return {"skills": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {"skills": []}
    data.setdefault("skills", [])
    return data


def _sorted_index(skills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    order = {"verified": 0, "draft": 1, "deprecated": 2}
    return sorted(
        skills,
        key=lambda item: (order.get(str(item.get("status")), 9), -int(item.get("usage_count") or 0)),
    )


def _write_index(root: Path, skills: list[dict[str, Any]]) -> None:
    payload = {"skills": _sorted_index(skills), "updated_at": _now()}
    _atomic_write(_index_path(root), json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _find_by_fingerprint(root: Path, fingerprint: str) -> Path | None:
    if not root.exists():
        return None
    for skill_md in root.glob("*/SKILL.md"):
        try:
            meta, _body = _parse_skill(skill_md)
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if str(meta.get("fingerprint_sha256") or "") == fingerprint:
            return skill_md
    return None


def _required_permissions(record: RunRecord) -> dict[str, Any]:
    if record.permissions_used:
        try:
            return MicroAppPermissions.model_validate(record.permissions_used).model_dump(mode="json")
        except Exception:  # noqa: BLE001
            return deny_all_permissions().model_dump(mode="json")
    return deny_all_permissions().model_dump(mode="json")


def _skill_body(record: RunRecord, steps: list[dict[str, Any]], history_line: str) -> str:
    step_lines = []
    for index, step in enumerate(steps, start=1):
        args = json.dumps(step.get("arguments") or {}, ensure_ascii=False, sort_keys=True)
        step_lines.append(f"{index}. `{step['name']}` com argumentos {args}")
    goal = sanitize_text(record.goal)
    outcome = sanitize_text(record.outcome_summary or "Execução concluída.")
    rollback = sanitize_text(record.rollback_hint or "Restaurar o último estado válido e interromper.")
    perms = json.dumps(_required_permissions(record), ensure_ascii=False, indent=2)
    return (
        f"# {sanitize_text(record.goal)[:80]}\n\n"
        f"## Objetivo\n\n{goal}\n\n"
        f"## Pré-condições e Permissões\n\n"
        f"Contrato alinhado ao YBY-Spec (`permissions`). Sem execução cega de shell.\n\n"
        f"```json\n{perms}\n```\n\n"
        f"## Passos Determinísticos\n\n"
        + "\n".join(step_lines)
        + "\n\n"
        f"## Critério de Validação\n\n{outcome}\n\n"
        f"## Fallback e Rollback\n\n{rollback}\n\n"
        f"## Histórico de Execuções\n\n{history_line}\n"
    )


def _maybe_index_optional(skill_path: Path) -> None:
    """Hook não-bloqueante: tenta indexar no RAG do cofre se o vault estiver configurado."""

    vault = os.environ.get("YBY_VAULT_PATH", "").strip()
    if not vault:
        return
    try:
        import asyncio

        from src.yby.obsidian_rag import ObsidianVaultIndexer, create_obsidian_store_from_env

        async def _run() -> None:
            indexer = ObsidianVaultIndexer(store=create_obsidian_store_from_env())
            await indexer.reindex_vault(Path(vault), force=False)

        asyncio.run(_run())
    except Exception:  # noqa: BLE001
        return
    _ = skill_path


def crystallize_run(
    record: RunRecord | dict[str, Any],
    *,
    root: Path | None = None,
) -> CrystallizeResult:
    rec = record if isinstance(record, RunRecord) else RunRecord.model_validate(record)
    ok, reason = should_crystallize(rec)
    if not ok:
        return CrystallizeResult(crystallized=False, reason=reason)

    base = root or auto_skills_dir()
    fingerprint = fingerprint_tool_calls(rec.tool_calls)
    existing = _find_by_fingerprint(base, fingerprint)
    now = _now()
    tools: list[str] = []
    for call in rec.tool_calls:
        if call.name not in tools:
            tools.append(call.name)
    steps = normalize_tool_calls(rec.tool_calls)
    history = f"- {now}: sucesso `run_id={sanitize_text(rec.run_id)}` — {sanitize_text(rec.outcome_summary)}"

    if existing is not None:
        meta, body = _parse_skill(existing)
        usage = int(meta.get("usage_count") or 0) + 1
        success = int(meta.get("success_count") or 0) + 1
        meta["usage_count"] = usage
        meta["success_count"] = success
        meta["consecutive_failures"] = 0
        meta["last_used_at"] = now
        status = str(meta.get("status") or "draft")
        if status == "draft" and success >= 3 and int(meta.get("consecutive_failures") or 0) == 0:
            status = "verified"
            meta["status"] = status
        if "## Histórico de Execuções" in body:
            body = body.rstrip() + "\n" + history + "\n"
        else:
            body = body.rstrip() + "\n\n## Histórico de Execuções\n\n" + history + "\n"
        _atomic_write(existing, _dump_skill(meta, body))
        _refresh_index_entry(base, meta, existing)
        _maybe_index_optional(existing)
        return CrystallizeResult(
            crystallized=True,
            reason="skill existente atualizada (mesmo fingerprint)",
            path=str(existing),
            skill_id=str(meta.get("id")),
            fingerprint_sha256=fingerprint,
            status=str(meta.get("status")),
            usage_count=usage,
        )

    slug = _slug(rec.goal)
    skill_id = f"auto-{fingerprint[:12]}"
    skill_dir = base / slug
    # evita colisão de slug com fingerprint diferente
    if skill_dir.exists() and (skill_dir / "SKILL.md").is_file():
        skill_dir = base / f"{slug}-{fingerprint[:8]}"
    skill_path = skill_dir / "SKILL.md"
    meta = {
        "id": skill_id,
        "name": slug,
        "description": sanitize_text(rec.goal)[:200],
        "triggers": _triggers_from_goal(rec.goal),
        "required_tools": tools,
        "required_permissions": _required_permissions(rec),
        "status": "draft",
        "usage_count": 1,
        "success_count": 1,
        "failure_count": 0,
        "consecutive_failures": 0,
        "fingerprint_sha256": fingerprint,
        "source_run_id": rec.run_id,
        "created_at": now,
        "last_used_at": now,
        "tags": ["yby-skill", "auto-crystallize"],
    }
    body = _skill_body(rec, steps, history)
    _atomic_write(skill_path, _dump_skill(meta, body))
    _refresh_index_entry(base, meta, skill_path)
    _maybe_index_optional(skill_path)
    return CrystallizeResult(
        crystallized=True,
        reason="skill cristalizada",
        path=str(skill_path),
        skill_id=skill_id,
        fingerprint_sha256=fingerprint,
        status="draft",
        usage_count=1,
    )


def _triggers_from_goal(goal: str) -> list[str]:
    text = sanitize_text(goal).strip()
    words = [w for w in re.split(r"\s+", text) if len(w) > 3][:6]
    triggers = [text[:80]] if text else ["rotina yby"]
    triggers.extend(words)
    # únicos, preservando ordem
    seen: set[str] = set()
    out: list[str] = []
    for item in triggers:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _refresh_index_entry(root: Path, meta: dict[str, Any], path: Path) -> None:
    index = _load_index(root)
    skills = [s for s in index.get("skills", []) if s.get("id") != meta.get("id")]
    skills.append(
        {
            "id": meta.get("id"),
            "name": meta.get("name"),
            "status": meta.get("status"),
            "usage_count": meta.get("usage_count"),
            "fingerprint_sha256": meta.get("fingerprint_sha256"),
            "path": str(path),
        }
    )
    _write_index(root, skills)


def record_skill_outcome(
    skill_id: str,
    *,
    success: bool,
    root: Path | None = None,
) -> dict[str, Any]:
    base = root or auto_skills_dir()
    target: Path | None = None
    meta: dict[str, Any] | None = None
    body = ""
    for skill_md in base.glob("*/SKILL.md"):
        parsed, parsed_body = _parse_skill(skill_md)
        if str(parsed.get("id")) == skill_id:
            target = skill_md
            meta = parsed
            body = parsed_body
            break
    if target is None or meta is None:
        raise FileNotFoundError(f"skill não encontrada: {skill_id}")

    now = _now()
    meta["usage_count"] = int(meta.get("usage_count") or 0) + 1
    meta["last_used_at"] = now
    if success:
        meta["success_count"] = int(meta.get("success_count") or 0) + 1
        meta["consecutive_failures"] = 0
        if (
            str(meta.get("status")) == "draft"
            and int(meta["success_count"]) >= 3
            and int(meta["consecutive_failures"]) == 0
        ):
            meta["status"] = "verified"
        line = f"- {now}: sucesso registrado"
    else:
        meta["failure_count"] = int(meta.get("failure_count") or 0) + 1
        meta["consecutive_failures"] = int(meta.get("consecutive_failures") or 0) + 1
        if int(meta["consecutive_failures"]) >= 3:
            meta["status"] = "deprecated"
        line = f"- {now}: falha registrada"
    if "## Histórico de Execuções" in body:
        body = body.rstrip() + "\n" + line + "\n"
    _atomic_write(target, _dump_skill(meta, body))
    _refresh_index_entry(base, meta, target)
    return meta


def promote_skill(skill_id: str, *, root: Path | None = None) -> dict[str, Any]:
    """Aprovação humana explícita: draft → verified."""

    base = root or auto_skills_dir()
    for skill_md in base.glob("*/SKILL.md"):
        meta, body = _parse_skill(skill_md)
        if str(meta.get("id")) == skill_id:
            meta["status"] = "verified"
            meta["consecutive_failures"] = 0
            _atomic_write(skill_md, _dump_skill(meta, body))
            _refresh_index_entry(base, meta, skill_md)
            return meta
    raise FileNotFoundError(f"skill não encontrada: {skill_id}")


def plan_skill(
    skill_id: str,
    *,
    granted: MicroAppPermissions | dict[str, Any] | None = None,
    available_tools: list[str] | None = None,
    root: Path | None = None,
) -> SkillPlan:
    """Lê SKILL.md e devolve passos. Nunca executa shell nem código do Markdown."""

    base = root or auto_skills_dir()
    for skill_md in base.glob("*/SKILL.md"):
        meta, body = _parse_skill(skill_md)
        if str(meta.get("id")) != skill_id:
            continue
        required_tools = [str(t) for t in (meta.get("required_tools") or [])]
        required_perms = meta.get("required_permissions") or deny_all_permissions().model_dump()
        granted_perms = (
            deny_all_permissions()
            if granted is None
            else (
                granted
                if isinstance(granted, MicroAppPermissions)
                else MicroAppPermissions.model_validate(granted)
            )
        )
        missing_tools = []
        if available_tools is not None:
            missing_tools = [t for t in required_tools if t not in set(available_tools)]
        needed = MicroAppPermissions.model_validate(required_perms)
        missing_caps = [c for c in needed.capabilities if c not in set(granted_perms.capabilities)]
        steps = _extract_steps(body)
        allowed = not missing_tools and not missing_caps and str(meta.get("status")) != "deprecated"
        message = "plano estruturado pronto (sem execução)"
        if str(meta.get("status")) == "deprecated":
            message = "skill deprecated: reuso bloqueado"
        elif missing_tools:
            message = "ferramentas ausentes: " + ", ".join(missing_tools)
        elif missing_caps:
            message = "permissões insuficientes: " + ", ".join(missing_caps)
        return SkillPlan(
            skill_id=skill_id,
            status=str(meta.get("status")),
            steps=steps,
            required_tools=required_tools,
            required_permissions=needed.model_dump(mode="json"),
            allowed=allowed,
            message=message,
        )
    raise FileNotFoundError(f"skill não encontrada: {skill_id}")


def _extract_steps(body: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    in_section = False
    for line in body.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == "## Passos Determinísticos"
            continue
        if not in_section:
            continue
        match = re.match(r"^\d+\.\s+`([^`]+)`\s+com argumentos\s+(\{.*\})\s*$", line.strip())
        if match:
            try:
                args = json.loads(match.group(2))
            except json.JSONDecodeError:
                args = {}
            steps.append({"name": match.group(1), "arguments": args})
    return steps
