"""FastAPI 엔트리포인트.

실행:
    python -m backend.main
    # 또는
    uvicorn backend.main:app --host 0.0.0.0 --port 8000

환경 변수 (backend/config.py 참고)
    DATABASE_URL, STORAGE_DIR, YOLO_MODEL, CONF_THRESHOLD, ENABLE_SCHEDULER 등
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.api import cameras, inspections, samples, stats, violations, zones
from backend.config import Settings
from backend.database import Base, make_engine, make_session_factory
from backend.deps import ensure_pipeline
from backend.models import Camera
from backend.scheduler import InspectionScheduler
from backend.schemas import CameraStatus, InspectionEdgePayload, SourceType
from backend.services.inspection_service import homography_from_json, ingest_edge_payload, zones_for_camera
from core.detector import Detector
from edge.buffer import EdgeBuffer
from edge.rtsp_worker import RtspPoller
from edge.worker import DeliveryError, EdgeWorker, SourceSpec

logger = logging.getLogger(__name__)


def build_local_worker(app: FastAPI) -> EdgeWorker:
    """단일 머신 통합 모드용 EdgeWorker.

    카메라·구역은 DB에서 읽고, 판정 결과는 HTTP 대신 서비스 함수를 직접 호출해 적재한다.
    (사이드카 모드에서는 edge.rtsp_worker가 HTTP로 같은 일을 한다.)
    """
    settings: Settings = app.state.settings
    session_factory = app.state.session_factory
    pipeline = ensure_pipeline(app)

    def list_sources() -> list[SourceSpec]:
        with session_factory() as db:
            rows = db.scalars(
                select(Camera)
                .where(
                    Camera.source_type.in_([SourceType.RTSP.value, SourceType.VIDEO_FILE.value]),
                    Camera.status != CameraStatus.INACTIVE.value,
                )
                .order_by(Camera.id)
            ).all()
            return [
                SourceSpec(
                    camera_id=camera.id,
                    name=camera.name,
                    source=camera.rtsp_url or "",
                    poll_interval_sec=camera.poll_interval_sec,
                    status=camera.status,
                    homography=homography_from_json(camera.homography_json),
                    zones=zones_for_camera(db, camera.id, pipeline.frame_size),
                )
                for camera in rows
            ]

    def deliver(payload: dict) -> None:
        try:
            with session_factory() as db:
                ingest_edge_payload(db, settings, InspectionEdgePayload.model_validate(payload))
        except (SQLAlchemyError, OSError) as exc:
            raise DeliveryError(f"DB 적재 실패: {exc}") from exc

    def update_status(camera_id: int, status: str) -> None:
        with session_factory() as db:
            camera = db.get(Camera, camera_id)
            if camera is not None and camera.status != status:
                camera.status = status
                db.commit()

    return EdgeWorker(
        pipeline=pipeline,
        poller=RtspPoller(),
        buffer=EdgeBuffer(settings.storage_dir / "edge_queue.db"),
        list_sources=list_sources,
        deliver=deliver,
        update_status=update_status,
    )


def create_app(settings: Settings | None = None, detector: Detector | None = None) -> FastAPI:
    """애플리케이션을 생성한다.

    Args:
        settings: 설정 (없으면 환경 변수에서 로드).
        detector: 탐지기 (없으면 첫 사용 시 YOLO 모델을 지연 로딩. 테스트에서는 Mock 주입).
    """
    settings = settings or Settings.from_env()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not logging.getLogger().handlers:
            logging.basicConfig(
                level=os.getenv("LOG_LEVEL", "INFO"),
                format="%(asctime)s %(levelname)s %(name)s: %(message)s",
            )
        if settings.enable_scheduler:
            try:
                worker = build_local_worker(app)
                app.state.scheduler = InspectionScheduler(worker, settings.scheduler_tick_sec)
                app.state.scheduler.start()
                logger.info("자동 점검 스케줄러 시작 (tick=%d초)", settings.scheduler_tick_sec)
            except Exception:
                logger.exception("스케줄러 초기화 실패 — 자동 점검이 비활성화됩니다.")
        try:
            yield
        finally:
            if app.state.scheduler is not None:
                app.state.scheduler.shutdown()

    app = FastAPI(
        title="작업장 안전 구역 자동 점검 API",
        description="3정 5S 정위치·정품·정리 점검을 위한 다각형 안전 구역 판정 MVP",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.detector = detector
    app.state.pipeline = None
    app.state.pipeline_lock = threading.Lock()
    app.state.scheduler = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["health"])
    def health(request: Request) -> dict:
        return {
            "status": "ok",
            "model_loaded": request.app.state.pipeline is not None,
            "scheduler": request.app.state.scheduler is not None,
            "database": settings.database_url.split("://", 1)[0],
        }

    app.include_router(cameras.router)
    app.include_router(zones.router)
    app.include_router(inspections.router)
    app.include_router(violations.router)
    app.include_router(stats.router)
    app.include_router(samples.router)
    _mount_frontend(app, settings)
    return app


def _mount_frontend(app: FastAPI, settings: Settings) -> None:
    """빌드된 React 대시보드(frontend/dist)를 같은 포트에서 서빙한다 (SPA fallback 포함)."""
    dist = settings.frontend_dist.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API 경로를 찾을 수 없습니다.")
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_relative_to(dist) and candidate.is_file():
                return FileResponse(candidate)
        index = dist / "index.html"
        if index.is_file():
            return FileResponse(index)
        raise HTTPException(
            status_code=404,
            detail="프론트엔드 빌드가 없습니다. frontend/ 에서 `npm run build` 후 다시 시도하세요.",
        )


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
