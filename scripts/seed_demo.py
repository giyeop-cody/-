#!/usr/bin/env python3
"""데모 데이터 시드 (발표·시연용).

- 기본 모드: RTSP 데모 카메라·구역 2개와 최근 7일간의 점검 이력을 등록한다.
- 빠른 테스트 모드: RTSP 없이 업로드 카메라·구역 2개·참조 이미지까지만 준비한다.

사용:
    python scripts/seed_demo.py                # 전체 데모 (RTSP/YOLO 필요)
    python scripts/seed_demo.py --quick         # 빠른 업로드 테스트 (RTSP 불필요)
    python scripts/seed_demo.py --quick --reset # 빠른 테스트 카메라 재생성
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import cv2
from sqlalchemy import select

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.database import Base, make_engine, make_session_factory  # noqa: E402
from backend.models import Camera, Violation, Zone  # noqa: E402
from backend.schemas import CameraStatus, SourceType, TriggerType  # noqa: E402
from backend.services.inspection_service import run_inspection  # noqa: E402
from core.detector import YoloDetector  # noqa: E402
from edge.pipeline import EdgePipeline  # noqa: E402
from edge.preprocess import PreprocessOptions  # noqa: E402

CAMERA_NAME = "작업장_01_데모"
QUICK_CAMERA_NAME = "작업장_01_빠른테스트"
RTSP_URL = "rtsp://127.0.0.1:8555/cam1"
POLL_INTERVAL_SEC = 10
HISTORY_DAYS = 7
MEMOS = ["작업자에게 이동 요청", "구역 내 재적재 완료", "관리자 확인 완료", "일시 적치물, 당일 조치"]
BACKGROUND = ROOT / "data" / "assets" / "backgrounds" / "floor_zone_1280x720.jpg"
ZONES_JSON = BACKGROUND.with_suffix(".json")
SAMPLES_DIR = ROOT / "data" / "samples"


def main() -> int:
    parser = argparse.ArgumentParser(description="데모 데이터 시드")
    parser.add_argument("--reset", action="store_true", help="같은 이름의 카메라가 있으면 삭제 후 다시 만든다")
    parser.add_argument("--quick", action="store_true", help="RTSP/이력 생성 없이 업로드 카메라·구역·참조 이미지까지만 준비")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    camera_name = QUICK_CAMERA_NAME if args.quick else CAMERA_NAME

    settings = Settings.from_env()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)
    rng = random.Random(args.seed)

    with session_factory() as db:
        existing = db.scalar(select(Camera).where(Camera.name == camera_name))
        if existing is not None:
            if not args.reset:
                print(f"이미 등록되어 있습니다: {camera_name} (id={existing.id}). --reset 으로 다시 만들 수 있습니다.")
                return 0
            old_reference = settings.storage_dir / "references" / f"camera_{existing.id}.jpg"
            db.delete(existing)
            db.commit()
            if old_reference.is_file():
                old_reference.unlink()
            print(f"기존 데모 카메라 삭제: id={existing.id}")

        camera = Camera(
            name=camera_name,
            source_type=SourceType.UPLOAD.value if args.quick else SourceType.RTSP.value,
            rtsp_url=None if args.quick else RTSP_URL,
            poll_interval_sec=POLL_INTERVAL_SEC,
            status=CameraStatus.ACTIVE.value,
            created_at=datetime.now(),
        )
        db.add(camera)
        db.flush()

        for zone in json.loads(ZONES_JSON.read_text(encoding="utf-8"))["zones"]:
            db.add(
                Zone(
                    camera_id=camera.id,
                    name=zone["name"],
                    zone_type=zone["zone_type"],
                    polygon_json=json.dumps(zone["polygon"]),
                    target_classes_json=json.dumps(zone["target_classes"]),
                    buffer_px=8,
                    is_active=True,
                    created_at=datetime.now(),
                )
            )
        db.commit()

        # 구역 편집기용 참조 이미지 (깨끗한 바닥 배경)
        reference = settings.storage_dir / "references" / f"camera_{camera.id}.jpg"
        reference.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BACKGROUND, reference)

        if args.quick:
            print(f"빠른 테스트 준비 완료: 카메라 id={camera.id}, 구역 2개, 참조 이미지 저장. RTSP 없이 대시보드에서 샘플 이미지를 업로드하세요.")
            return 0

        pipeline = EdgePipeline(
            YoloDetector(settings.model_path, conf_floor=settings.detector_conf_floor),
            conf_threshold=settings.conf_threshold,
            options=PreprocessOptions(target_size=settings.target_size, clahe=settings.enable_clahe),
        )

        sample_paths = sorted(SAMPLES_DIR.glob("sample_*.jpg"))
        if not sample_paths:
            print("샘플 이미지가 없습니다. python scripts/synth_copy_paste.py --preset demo 를 먼저 실행하세요.")
            return 1

        created = 0
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        for day_offset in range(HISTORY_DAYS - 1, -1, -1):
            day = today - timedelta(days=day_offset)
            for path in sample_paths:
                image = cv2.imread(str(path), cv2.IMREAD_COLOR)
                for _ in range(rng.randint(1, 3)):
                    inspected_at = day + timedelta(hours=rng.randint(8, 19), minutes=rng.randint(0, 59), seconds=rng.randint(0, 59))
                    if inspected_at > datetime.now():
                        inspected_at = datetime.now() - timedelta(minutes=rng.randint(1, 30))
                    run_inspection(db, settings, pipeline, camera, image, TriggerType.SCHEDULED.value, inspected_at)
                    created += 1
            print(f"[seed] {day.date()} 누적 {created}건")

        # 일부 위반에 조치 완료 + 메모
        violations = db.scalars(select(Violation).order_by(Violation.id)).all()
        for violation in violations:
            if rng.random() < 0.45:
                violation.resolved = True
                violation.memo = rng.choice(MEMOS)
        db.commit()

        print(f"완료: 카메라 id={camera.id}, 구역 2개, 점검 이력 {created}건, 위반 {len(violations)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
