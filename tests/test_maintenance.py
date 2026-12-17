"""저장소 유지보수(이미지 보관 정책) 테스트."""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pytest

from backend.config import Settings
from backend.database import Base, make_engine, make_session_factory
from backend.models import Camera, Inspection, Zone
from backend.services.inspection_service import run_inspection
from backend.services.maintenance import RetentionPolicy, prune_images
from core.detector import MockDetector
from core.types import Detection
from edge.pipeline import EdgePipeline

BASE_TIME = datetime(2026, 12, 1, 9, 0, 0)
INSIDE = Detection("suitcase", 0.9, (400, 200, 520, 420))  # 적재 구역 내부 → NORMAL
OUTSIDE = Detection("suitcase", 0.9, (900, 200, 1020, 420))  # 적재 구역 외부 → VIOLATION


@pytest.fixture
def storage(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        storage_dir=tmp_path / "storage",
        enable_scheduler=False,
    )
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)
    with session_factory() as db:
        camera = Camera(name="cam", source_type="UPLOAD", created_at=BASE_TIME)
        db.add(camera)
        db.flush()
        db.add(
            Zone(
                camera_id=camera.id,
                name="적재구역",
                zone_type="KEEP_IN",
                polygon_json="[[0.2, 0.2], [0.6, 0.2], [0.6, 0.7], [0.2, 0.7]]",
                target_classes_json='["box"]',
                buffer_px=8,
                is_active=True,
                created_at=BASE_TIME,
            )
        )
        db.commit()
    return settings, session_factory


def _add_inspection(storage, inspected_at: datetime, detection: Detection) -> int:
    settings, session_factory = storage
    pipeline = EdgePipeline(MockDetector([detection]))
    with session_factory() as db:
        camera = db.get(Camera, 1)
        inspection = run_inspection(db, settings, pipeline, camera, np.full((720, 1280, 3), 80, np.uint8), "MANUAL", inspected_at)
        return inspection.id


def _get(storage, inspection_id: int) -> Inspection:
    _settings, session_factory = storage
    with session_factory() as db:
        return db.get(Inspection, inspection_id)


def test_prune_deletes_raw_first_and_keeps_rows(storage) -> None:
    settings, session_factory = storage
    normal_id = _add_inspection(storage, BASE_TIME, INSIDE)
    violation_id = _add_inspection(storage, BASE_TIME, OUTSIDE)
    policy = RetentionPolicy(raw_days=7, result_days=30, violation_result_days=180)

    # 10일 경과: 원본만 삭제, 결과 이미지는 유지
    with session_factory() as db:
        report = prune_images(db, settings, policy, now=BASE_TIME + timedelta(days=10))

    assert report.inspected == 2
    assert report.raw_deleted == 2
    assert report.result_deleted == 0
    assert report.already_missing == 0
    assert report.bytes_freed > 0
    for inspection_id in (normal_id, violation_id):
        inspection = _get(storage, inspection_id)
        assert inspection.raw_image_path is None
        assert not (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{inspection_id:06d}_raw.jpg").exists()
        assert (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{inspection_id:06d}_result.jpg").exists()


def test_prune_keeps_violation_result_longer(storage) -> None:
    settings, session_factory = storage
    normal_id = _add_inspection(storage, BASE_TIME, INSIDE)
    violation_id = _add_inspection(storage, BASE_TIME, OUTSIDE)
    policy = RetentionPolicy(raw_days=7, result_days=30, violation_result_days=180)

    # 31일 경과: 정상 결과는 삭제, 위반 결과는 유지
    with session_factory() as db:
        report = prune_images(db, settings, policy, now=BASE_TIME + timedelta(days=31))

    assert report.result_deleted == 1
    assert report.already_missing == 0
    assert _get(storage, normal_id).result_image_path  # DB 행은 유지
    assert not (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{normal_id:06d}_result.jpg").exists()
    assert (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{violation_id:06d}_result.jpg").exists()

    # 181일 경과: 위반 결과도 삭제, 이력 행은 그대로
    with session_factory() as db:
        report = prune_images(db, settings, policy, now=BASE_TIME + timedelta(days=181))

    assert report.result_deleted == 1
    assert report.already_missing == 1  # 앞서 삭제된 정상 결과는 '이미 없음'으로만 센다
    assert _get(storage, violation_id) is not None
    assert _get(storage, violation_id).overall_status == "VIOLATION"


def test_prune_ignores_recent_inspections(storage) -> None:
    settings, session_factory = storage
    _add_inspection(storage, BASE_TIME, INSIDE)

    with session_factory() as db:
        report = prune_images(db, settings, RetentionPolicy(), now=BASE_TIME + timedelta(days=3))

    assert report.inspected == 0
    assert report.raw_deleted == 0
    assert report.result_deleted == 0


def test_dry_run_changes_nothing(storage) -> None:
    settings, session_factory = storage
    inspection_id = _add_inspection(storage, BASE_TIME, INSIDE)

    with session_factory() as db:
        report = prune_images(db, settings, RetentionPolicy(), now=BASE_TIME + timedelta(days=400), dry_run=True)

    assert report.raw_deleted == 1
    assert report.result_deleted == 1
    assert report.bytes_freed > 0
    assert _get(storage, inspection_id).raw_image_path is not None
    assert (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{inspection_id:06d}_raw.jpg").exists()
    assert (settings.storage_dir / f"inspections/{BASE_TIME:%Y-%m-%d}/insp_{inspection_id:06d}_result.jpg").exists()


def test_prune_refuses_paths_outside_storage(storage, tmp_path) -> None:
    settings, session_factory = storage
    inspection_id = _add_inspection(storage, BASE_TIME, INSIDE)
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("keep me", encoding="utf-8")

    with session_factory() as db:
        inspection = db.get(Inspection, inspection_id)
        inspection.raw_image_path = "../outside.txt"
        db.commit()
        report = prune_images(db, settings, RetentionPolicy(), now=BASE_TIME + timedelta(days=400))

    assert report.errors
    assert outside_file.exists()
    assert _get(storage, inspection_id).raw_image_path == "../outside.txt"


def test_prune_removes_empty_day_directories(storage) -> None:
    settings, session_factory = storage
    _add_inspection(storage, BASE_TIME, INSIDE)

    with session_factory() as db:
        prune_images(db, settings, RetentionPolicy(), now=BASE_TIME + timedelta(days=400))

    assert not (settings.storage_dir / "inspections" / f"{BASE_TIME:%Y-%m-%d}").exists()


def test_invalid_policy() -> None:
    with pytest.raises(ValueError):
        RetentionPolicy(raw_days=0)
