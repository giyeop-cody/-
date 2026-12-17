"""네트워크 단절 시 판정 결과를 로컬 SQLite 큐에 임시 적재한다 (엣지 PC 내 edge_queue.db)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DEFAULT_BUFFER_PATH = "edge_queue.db"


@dataclass(frozen=True)
class BufferedItem:
    """큐에 적재된 전송 대기 항목."""

    id: int
    created_at: str
    payload: dict
    attempts: int
    last_error: str | None


class EdgeBuffer:
    """선입선출(FIFO) 전송 대기 큐."""

    def __init__(self, path: str | Path = DEFAULT_BUFFER_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                )
                """
            )

    def enqueue(self, payload: dict) -> int:
        """전송 실패한 페이로드를 큐에 적재하고 항목 ID를 반환한다."""
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO outbox (created_at, payload) VALUES (?, ?)",
                (datetime.now().isoformat(timespec="seconds"), json.dumps(payload, ensure_ascii=False)),
            )
            return int(cursor.lastrowid)

    def pending(self, limit: int = 50) -> list[BufferedItem]:
        """오래된 순서로 대기 항목을 반환한다."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, created_at, payload, attempts, last_error FROM outbox ORDER BY id LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            BufferedItem(
                id=row["id"],
                created_at=row["created_at"],
                payload=json.loads(row["payload"]),
                attempts=row["attempts"],
                last_error=row["last_error"],
            )
            for row in rows
        ]

    def mark_done(self, item_id: int) -> None:
        """전송 완료된 항목을 큐에서 제거한다."""
        with self._connect() as connection:
            connection.execute("DELETE FROM outbox WHERE id = ?", (item_id,))

    def mark_failed(self, item_id: int, error: str) -> None:
        """재전송 실패를 기록한다 (항목은 유지)."""
        with self._connect() as connection:
            connection.execute(
                "UPDATE outbox SET attempts = attempts + 1, last_error = ? WHERE id = ?",
                (error[:500], item_id),
            )

    def count(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS cnt FROM outbox").fetchone()
        return int(row["cnt"])

    def clear(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM outbox")
