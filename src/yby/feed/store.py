"""Persistência local do Agent Feed (SQLite WAL — offline-first)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from src.yby.feed.schemas import FeedItem, FeedItemStatus


class FeedStore:
    """Store SQLite do Feed; path configurável para testes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sync()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_sync(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feed_items (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    source_node TEXT NOT NULL,
                    category TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    action_payload TEXT NOT NULL,
                    status TEXT NOT NULL,
                    topic TEXT,
                    result TEXT NOT NULL DEFAULT '{}',
                    idempotency_key TEXT
                )
                """
            )
            cols = {
                row[1] for row in conn.execute("PRAGMA table_info(feed_items)")
            }
            if "idempotency_key" not in cols:
                conn.execute(
                    "ALTER TABLE feed_items ADD COLUMN idempotency_key TEXT"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_feed_status ON feed_items(status)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_feed_ts ON feed_items(timestamp DESC)"
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_feed_node_idempotency
                ON feed_items(source_node, idempotency_key)
                WHERE idempotency_key IS NOT NULL AND idempotency_key != ''
                """
            )
            conn.commit()

    async def ensure_schema(self) -> None:
        await asyncio.to_thread(self._init_sync)

    def _row_to_item(self, row: sqlite3.Row) -> FeedItem:
        keys = set(row.keys())
        return FeedItem(
            id=row["id"],
            timestamp=datetime.fromisoformat(row["timestamp"]),
            source_node=row["source_node"],
            category=row["category"],
            summary=row["summary"],
            action_payload=json.loads(row["action_payload"] or "{}"),
            status=row["status"],
            topic=row["topic"],
            result=json.loads(row["result"] or "{}"),
            idempotency_key=row["idempotency_key"] if "idempotency_key" in keys else None,
        )

    def _insert_sync(self, item: FeedItem) -> FeedItem:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO feed_items (
                    id, timestamp, source_node, category, summary,
                    action_payload, status, topic, result, idempotency_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id,
                    item.timestamp.isoformat(),
                    item.source_node,
                    item.category,
                    item.summary,
                    json.dumps(item.action_payload, ensure_ascii=False),
                    item.status,
                    item.topic,
                    json.dumps(item.result, ensure_ascii=False),
                    item.idempotency_key,
                ),
            )
            conn.commit()
        return item

    async def insert(self, item: FeedItem) -> FeedItem:
        return await asyncio.to_thread(self._insert_sync, item)

    def _get_sync(self, item_id: str) -> FeedItem | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM feed_items WHERE id = ?", (item_id,)
            ).fetchone()
        return self._row_to_item(row) if row else None

    async def get(self, item_id: str) -> FeedItem | None:
        return await asyncio.to_thread(self._get_sync, item_id)

    def _get_by_idempotency_sync(
        self, *, source_node: str, idempotency_key: str
    ) -> FeedItem | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM feed_items
                WHERE source_node = ? AND idempotency_key = ?
                LIMIT 1
                """,
                (source_node, idempotency_key),
            ).fetchone()
        return self._row_to_item(row) if row else None

    async def get_by_idempotency(
        self, *, source_node: str, idempotency_key: str
    ) -> FeedItem | None:
        return await asyncio.to_thread(
            self._get_by_idempotency_sync,
            source_node=source_node,
            idempotency_key=idempotency_key,
        )

    def _list_sync(
        self,
        *,
        limit: int = 50,
        status: FeedItemStatus | None = None,
    ) -> list[FeedItem]:
        query = "SELECT * FROM feed_items"
        params: list[Any] = []
        if status is not None:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_item(row) for row in rows]

    async def list_items(
        self,
        *,
        limit: int = 50,
        status: FeedItemStatus | None = None,
    ) -> list[FeedItem]:
        return await asyncio.to_thread(self._list_sync, limit=limit, status=status)

    def _count_sync(
        self,
        status: FeedItemStatus | None = None,
        *,
        source_node: str | None = None,
    ) -> int:
        query = "SELECT COUNT(*) FROM feed_items"
        params: list[Any] = []
        clauses: list[str] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if source_node is not None:
            clauses.append("source_node = ?")
            params.append(source_node)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with self._connect() as conn:
            row = conn.execute(query, params).fetchone()
        return int(row[0]) if row else 0

    async def count(
        self,
        status: FeedItemStatus | None = None,
        *,
        source_node: str | None = None,
    ) -> int:
        return await asyncio.to_thread(
            self._count_sync, status, source_node=source_node
        )

    def _update_sync(
        self,
        item_id: str,
        *,
        status: FeedItemStatus | None = None,
        result: dict[str, Any] | None = None,
        action_payload: dict[str, Any] | None = None,
    ) -> FeedItem | None:
        item = self._get_sync(item_id)
        if item is None:
            return None
        new_status = status if status is not None else item.status
        new_result = result if result is not None else item.result
        new_payload = action_payload if action_payload is not None else item.action_payload
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE feed_items
                SET status = ?, result = ?, action_payload = ?
                WHERE id = ?
                """,
                (
                    new_status,
                    json.dumps(new_result, ensure_ascii=False),
                    json.dumps(new_payload, ensure_ascii=False),
                    item_id,
                ),
            )
            conn.commit()
        return self._get_sync(item_id)

    async def update(
        self,
        item_id: str,
        *,
        status: FeedItemStatus | None = None,
        result: dict[str, Any] | None = None,
        action_payload: dict[str, Any] | None = None,
    ) -> FeedItem | None:
        return await asyncio.to_thread(
            self._update_sync,
            item_id,
            status=status,
            result=result,
            action_payload=action_payload,
        )
