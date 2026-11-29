"""Executa um comando de shell só após a porta de segurança permitir.

`src/safety` decide e confirma. Este módulo só chama o subprocesso quando a
decisão é `run`, ou `ask` com sim. `refuse` nunca chega ao subprocesso.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from src.safety.policy import (
    Decision,
    Policy,
    confirm,
    decide,
    default_policy_path,
    load_policy,
)

DEFAULT_TIMEOUT = 30.0

Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class RunResult:
    """Resultado da tentativa de execução."""

    decision: Decision
    approved: bool
    executed: bool
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


def run_command(
    command: str,
    *,
    policy: Policy | None = None,
    project_root: Path | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    input_fn: Callable[[], str] = input,
    output_fn: Callable[[str], None] = print,
    runner: Runner | None = None,
    cwd: Path | str | None = None,
) -> RunResult:
    """Decide com a safety, confirma se preciso, e só então executa."""

    if timeout <= 0:
        raise ValueError("timeout deve ser maior que zero")

    root = Path(project_root) if project_root is not None else default_policy_path().parents[1]
    active_policy = policy if policy is not None else load_policy(default_policy_path())
    decision = decide(command, policy=active_policy, project_root=root)

    if decision.action == "refuse":
        output_fn(f"refuse: {decision.reason}")
        return RunResult(
            decision=decision,
            approved=False,
            executed=False,
            exit_code=None,
            stdout="",
            stderr="",
        )

    approved = confirm(
        command,
        decision,
        input_fn=input_fn,
        output_fn=output_fn,
    )
    if not approved:
        return RunResult(
            decision=decision,
            approved=False,
            executed=False,
            exit_code=None,
            stdout="",
            stderr="",
        )

    try:
        argv = _argv(command)
    except ValueError as exc:
        return RunResult(
            decision=decision,
            approved=True,
            executed=False,
            exit_code=1,
            stdout="",
            stderr=f"comando inválido: {exc}",
        )
    if not argv:
        return RunResult(
            decision=decision,
            approved=True,
            executed=False,
            exit_code=1,
            stdout="",
            stderr="comando vazio",
        )
    workdir = Path(cwd) if cwd is not None else root
    execute = runner or _default_runner

    try:
        completed = execute(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(workdir),
            check=False,
            env=scrubbed_env(),
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _as_text(exc.stdout)
        stderr = _as_text(exc.stderr)
        if not stderr:
            stderr = f"timeout após {timeout:g}s"
        return RunResult(
            decision=decision,
            approved=True,
            executed=True,
            exit_code=None,
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
        )
    except FileNotFoundError:
        return RunResult(
            decision=decision,
            approved=True,
            executed=False,
            exit_code=127,
            stdout="",
            stderr=f"comando não encontrado: {argv[0]}",
        )
    except OSError as exc:
        return RunResult(
            decision=decision,
            approved=True,
            executed=False,
            exit_code=126,
            stdout="",
            stderr=f"falha ao executar {argv[0]}: {exc}",
        )

    return RunResult(
        decision=decision,
        approved=True,
        executed=True,
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )


def _argv(command: str) -> Sequence[str]:
    return shlex.split(command.strip(), posix=True)


def _default_runner(
    argv: Sequence[str],
    *,
    capture_output: bool,
    text: bool,
    timeout: float,
    cwd: str,
    check: bool,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        capture_output=capture_output,
        text=text,
        timeout=timeout,
        cwd=cwd,
        check=check,
        shell=False,
        env=env if env is not None else scrubbed_env(),
    )


_SECRET_MARKERS = (
    "API_KEY",
    "ACCESS_KEY",
    "PRIVATE_KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "DATABASE_URL",
    "AUTH",  # REDISCLI_AUTH, SSH_AUTH_SOCK (ponteiro de credencial)
    "MYSQL_PWD",
    "REDIS_URL",
    "MONGO_URL",
    "MONGODB_URI",
    "GH_PAT",
    "GITHUB_PAT",
)


def scrubbed_env(source: dict[str, str] | None = None) -> dict[str, str]:
    """Ambiente do subprocesso sem chaves do `.env`. PATH e HOME ficam."""

    env = dict(os.environ if source is None else source)
    for name in list(env):
        upper = name.upper()
        if any(marker in upper for marker in _SECRET_MARKERS):
            env.pop(name, None)
    return env


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
