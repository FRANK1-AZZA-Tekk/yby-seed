"""CLI do atualizador: python -m router_updater.cli <cmd>."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from router_updater import db
from router_updater.canary import run_canaries
from router_updater.fetch_openrouter import fetch_and_save, load_snapshot
from router_updater.matcher import load_catalog_models, match_lanes
from router_updater.ranker import apply_ranking, rank_lanes, rollback_router_config
from router_updater.router import reset_runtime_cache, select_route


def _print_diff(diff: dict[str, Any]) -> None:
    print(f"novos: {len(diff.get('added') or [])}")
    print(f"removidos: {len(diff.get('removed') or [])}")
    print(f"preço: {len(diff.get('price_changes') or [])}")
    print(f"contexto: {len(diff.get('context_changes') or [])}")


def cmd_fetch(_args: argparse.Namespace) -> int:
    snapshot = fetch_and_save()
    print(f"catálogo gravado: {snapshot['count']} modelos")
    _print_diff(snapshot.get("diff") or {})
    return 0


def _run_update(*, dry_run: bool, run_canary: bool) -> int:
    models = load_catalog_models()
    if not models:
        print("catálogo ausente: rode fetch antes", file=sys.stderr)
        return 2
    conn = db.connect()
    try:
        matched = match_lanes(models=models)
        ranking = rank_lanes(conn=conn, matched=matched)
        snapshot = load_snapshot() or {}
        ranking["catalog_diff"] = snapshot.get("diff")
        canary_map = None
        notes = "dry-run" if dry_run else "apply"
        if run_canary:
            catalog = {row["id"]: row for row in models}
            canary_map = run_canaries(ranking=ranking, catalog=catalog, conn=conn)
            ranking = rank_lanes(conn=conn, matched=matched, canary_passed=canary_map)
            ranking["catalog_diff"] = snapshot.get("diff")
            notes += f"; canary={len(canary_map)}"
        result = apply_ranking(ranking, dry_run=dry_run)
        db.insert_weekly_run(
            conn,
            source_week=ranking.get("week"),
            promoted_json=json.dumps(result["promoted"], ensure_ascii=False),
            demoted_json=json.dumps(result["demoted"], ensure_ascii=False),
            unmatched_json=json.dumps(result["unmatched"], ensure_ascii=False),
            applied=result["applied"],
            notes=notes,
        )
    finally:
        conn.close()
    reset_runtime_cache()
    print(result["report"])
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    if args.dry_run and args.apply:
        print("use --dry-run ou --apply", file=sys.stderr)
        return 2
    if not args.dry_run and not args.apply:
        print("informe --dry-run ou --apply", file=sys.stderr)
        return 2
    return _run_update(dry_run=args.dry_run, run_canary=bool(args.run_canary) and bool(args.apply))


def cmd_rollback(_args: argparse.Namespace) -> int:
    rollback_router_config()
    conn = db.connect()
    try:
        db.insert_weekly_run(
            conn,
            source_week=None,
            promoted_json="[]",
            demoted_json="[]",
            unmatched_json="[]",
            applied=True,
            notes="rollback",
        )
    finally:
        conn.close()
    reset_runtime_cache()
    print("router_config.json restaurado a partir de router_config.prev.json")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    conn = db.connect()
    try:
        budget = db.get_budget(conn)
        cooldowns = db.active_cooldowns(conn)
    finally:
        conn.close()
    cap = float(budget["hard_cap_usd"])
    spent = float(budget["spent_usd"])
    pct = 0.0 if cap <= 0 else 100.0 * spent / cap
    print(f"mês: {budget['month']}")
    print(f"gasto: US$ {spent:.4f} / {cap:.2f} ({pct:.1f}%)")
    print(f"modo: {budget['mode']}")
    if cooldowns:
        print("cooldowns:")
        for row in cooldowns:
            print(f"  {row['model_slug']} até {row['cooldown_until']}")
    else:
        print("cooldowns: nenhum")
    from router_updater.paths import router_config_path

    if not router_config_path().is_file():
        print("router_config.json ausente")
        return 0
    from router_updater.io_util import read_json

    config = read_json(router_config_path())
    for lane, row in (config.get("lanes") or {}).items():
        fallbacks = ", ".join(row.get("fallbacks") or []) or "—"
        print(f"{lane}: {row.get('primary')} | fallbacks: {fallbacks}")
        plan = select_route(lane)
        print(f"  seleção agora: {plan.get('primary')} ({plan.get('mode')})")
    return 0


def cmd_feedback(args: argparse.Namespace) -> int:
    vote = 1 if args.vote == "up" else -1
    conn = db.connect()
    try:
        db.record_feedback(conn, int(args.exec_id), vote)
    finally:
        conn.close()
    print(f"feedback gravado exec_id={args.exec_id} vote={args.vote}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="router_updater")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("fetch", help="baixa o catálogo OpenRouter")

    update = sub.add_parser("update", help="recalcula o ranking semanal")
    update.add_argument("--dry-run", action="store_true")
    update.add_argument("--apply", action="store_true")
    update.add_argument("--run-canary", action="store_true")

    sub.add_parser("rollback", help="restaura router_config.prev.json")
    sub.add_parser("status", help="mostra orçamento, cooldowns e campeões")

    feedback = sub.add_parser("feedback", help="registra voto real")
    feedback.add_argument("--exec-id", required=True, type=int)
    feedback.add_argument("--vote", required=True, choices=("up", "down"))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "fetch":
        return cmd_fetch(args)
    if args.cmd == "update":
        return cmd_update(args)
    if args.cmd == "rollback":
        return cmd_rollback(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "feedback":
        return cmd_feedback(args)
    parser.error("comando desconhecido")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
