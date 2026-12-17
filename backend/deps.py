"""FastAPI 의존성 주입."""

from __future__ import annotations

import threading
from collections.abc import Generator

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from backend.config import Settings
from core.detector import YoloDetector
from edge.pipeline import EdgePipeline
from edge.preprocess import PreprocessOptions


def get_db(request: Request) -> Generator[Session, None, None]:
    """요청 단위 DB 세션."""
    session_factory = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def ensure_pipeline(app) -> EdgePipeline:
    """탐지 파이프라인을 지연 생성한다 (앱 상태에 캐시)."""
    if app.state.pipeline is None:
        with app.state.pipeline_lock:
            if app.state.pipeline is None:
                settings: Settings = app.state.settings
                detector = app.state.detector
                if detector is None:
                    detector = YoloDetector(settings.model_path, conf_floor=settings.detector_conf_floor)
                    app.state.detector = detector
                app.state.pipeline = EdgePipeline(
                    detector,
                    conf_threshold=settings.conf_threshold,
                    options=PreprocessOptions(
                        target_size=settings.target_size,
                        clahe=settings.enable_clahe,
                    ),
                )
    return app.state.pipeline


def get_pipeline(request: Request) -> EdgePipeline:
    """탐지 파이프라인. 모델 로드 실패 시 503."""
    try:
        return ensure_pipeline(request.app)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"탐지 모델을 사용할 수 없습니다: {exc}") from exc
