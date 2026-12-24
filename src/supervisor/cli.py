"""CLI em foreground do supervisor (sem root, sem systemd)."""

from __future__ import annotations

import argparse
import json
import sys
import time

from src.supervisor.engine import SupervisorError, supervisor_from_env


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.supervisor",
        description="Supervisor local de micro-apps YBY (PC Hub).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Mostra o resumo do supervisor")
    run = sub.add_parser("run", help="Monitor em foreground")
    run.add_argument("--interval", type=float, default=5.0)
    rb = sub.add_parser("rollback", help="Rollback manual determinístico")
    rb.add_argument("--app-id", required=True)
    rb.add_argument("--reason", default="rollback manual via CLI")
    uq = sub.add_parser("unquarantine", help="Reabilitação humana da quarentena")
    uq.add_argument("--app-id", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    supervisor = supervisor_from_env()
    try:
        if args.command == "status":
            print(json.dumps(supervisor.status(), ensure_ascii=False, indent=2))
            return 0
        if args.command == "rollback":
            result = supervisor.rollback(args.app_id, reason=args.reason, automatic=False)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("ok") else 1
        if args.command == "unquarantine":
            result = supervisor.unquarantine(args.app_id)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "run":
            print("supervisor em foreground; Ctrl+C encerra e mata workers.", file=sys.stderr)
            try:
                while True:
                    summary = supervisor.status()
                    print(
                        json.dumps(
                            {
                                "apps_active": summary["apps_active"],
                                "apps_quarantined": summary["apps_quarantined"],
                                "wasm_available": summary["wasm_backend"].get("available"),
                            },
                            ensure_ascii=False,
                        ),
                        flush=True,
                    )
                    time.sleep(max(0.5, float(args.interval)))
            except KeyboardInterrupt:
                return 0
        return 2
    except SupervisorError as exc:
        print(json.dumps(exc.as_dict(), ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        supervisor.shutdown()
