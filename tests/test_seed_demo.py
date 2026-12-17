"""간편 데모 시드(--quick) 테스트: RTSP와 YOLO 가중치 없이 카메라·구역만 준비한다."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from scripts.seed_demo import main


def _run(monkeypatch, tmp_path: Path, args: list[str]) -> Path:
    database = tmp_path / "quick.db"
    storage = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    monkeypatch.setenv("STORAGE_DIR", str(storage))
    monkeypatch.setenv("ENABLE_SCHEDULER", "0")
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", *args])
    assert main() == 0
    return database


def test_quick_seed_prepares_upload_camera_without_rtsp_or_history(monkeypatch, tmp_path) -> None:
    database = _run(monkeypatch, tmp_path, ["--quick"])
    storage = tmp_path / "storage"

    with sqlite3.connect(database) as connection:
        camera = connection.execute("SELECT name, source_type, rtsp_url FROM cameras").fetchone()
        zones = connection.execute("SELECT COUNT(*) FROM zones").fetchone()[0]
        inspections = connection.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]

    assert camera == ("작업장_01_빠른테스트", "UPLOAD", None)
    assert zones == 2
    assert inspections == 0
    assert (storage / "references" / "camera_1.jpg").is_file()


def test_quick_seed_is_idempotent_and_reset_cleans_reference(monkeypatch, tmp_path) -> None:
    database = _run(monkeypatch, tmp_path, ["--quick"])
    storage = tmp_path / "storage"
    assert (storage / "references" / "camera_1.jpg").is_file()

    # 재실행은 중복 생성하지 않는다.
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--quick"])
    assert main() == 0
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM cameras").fetchone()[0] == 1

    # --reset은 이전 참조 이미지도 정리하고 새로 만든다.
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--quick", "--reset"])
    assert main() == 0
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM cameras").fetchone()[0] == 1
        new_id = connection.execute("SELECT id FROM cameras").fetchone()[0]
        assert connection.execute("SELECT COUNT(*) FROM zones").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM inspections").fetchone()[0] == 0
    references = list((storage / "references").glob("camera_*.jpg"))
    assert references == [storage / "references" / f"camera_{new_id}.jpg"]
