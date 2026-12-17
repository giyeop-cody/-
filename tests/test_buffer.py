"""엣지 로컬 버퍼(SQLite 큐) 테스트."""

from __future__ import annotations

from edge.buffer import EdgeBuffer


def test_enqueue_and_pending_are_fifo(tmp_path) -> None:
    buffer = EdgeBuffer(tmp_path / "edge_queue.db")

    first = buffer.enqueue({"camera_id": 1, "memo": "첫 번째"})
    second = buffer.enqueue({"camera_id": 2})

    pending = buffer.pending()
    assert [item.id for item in pending] == [first, second]
    assert pending[0].payload["memo"] == "첫 번째"  # 한글 round-trip
    assert pending[0].attempts == 0
    assert buffer.count() == 2


def test_mark_done_removes_item(tmp_path) -> None:
    buffer = EdgeBuffer(tmp_path / "edge_queue.db")
    item_id = buffer.enqueue({"camera_id": 1})

    buffer.mark_done(item_id)

    assert buffer.pending() == []
    assert buffer.count() == 0


def test_mark_failed_keeps_item_and_counts_attempts(tmp_path) -> None:
    buffer = EdgeBuffer(tmp_path / "edge_queue.db")
    item_id = buffer.enqueue({"camera_id": 1})

    buffer.mark_failed(item_id, "연결 거부")
    buffer.mark_failed(item_id, "연결 거부")

    item = buffer.pending()[0]
    assert item.attempts == 2
    assert item.last_error == "연결 거부"


def test_pending_respects_limit_and_survives_reopen(tmp_path) -> None:
    path = tmp_path / "edge_queue.db"
    buffer = EdgeBuffer(path)
    for index in range(5):
        buffer.enqueue({"camera_id": index})

    assert len(buffer.pending(limit=2)) == 2
    assert EdgeBuffer(path).count() == 5  # 프로세스 재시작 후에도 유지


def test_clear(tmp_path) -> None:
    buffer = EdgeBuffer(tmp_path / "edge_queue.db")
    buffer.enqueue({"camera_id": 1})

    buffer.clear()

    assert buffer.count() == 0
