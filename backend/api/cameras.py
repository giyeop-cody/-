"""카메라 API (/api/cameras)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.deps import get_db, get_pipeline, get_settings
from backend.models import Camera, Inspection
from backend.presenters import to_camera_response
from backend.schemas import CameraCreate, CameraResponse, CameraStatus, CameraUpdate, SourceType
from backend.services.inspection_service import decode_image, homography_from_json
from core.visualizer import draw_text
from edge.pipeline import EdgePipeline, encode_jpeg
from edge.preprocess import preprocess
from edge.rtsp_worker import CaptureError, grab_latest_frame

router = APIRouter(prefix="/api/cameras", tags=["cameras"])


def _get_camera(db: Session, camera_id: int) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    return camera


def reference_path(settings: Settings, camera_id: int) -> Path:
    """수동 업로드 카메라의 구역 설정용 참조 이미지 경로."""
    return settings.storage_dir / "references" / f"camera_{camera_id}.jpg"


def _placeholder(width: int, height: int) -> np.ndarray:
    image = np.full((height, width, 3), 70, dtype=np.uint8)
    return draw_text(
        image,
        "참조 이미지가 없습니다. 이미지를 업로드하면 구역을 그릴 수 있습니다.",
        (40, height // 2),
        (220, 220, 220),
        scale=0.9,
        with_background=False,
    )


@router.post("", response_model=CameraResponse, status_code=201)
def create_camera(payload: CameraCreate, db: Session = Depends(get_db)) -> CameraResponse:
    """신규 카메라 또는 RTSP 모의 소스 등록."""
    camera = Camera(
        name=payload.name,
        source_type=payload.source_type.value,
        rtsp_url=payload.rtsp_url,
        poll_interval_sec=payload.poll_interval_sec,
        status=CameraStatus.ACTIVE.value,
        created_at=datetime.now(),
    )
    db.add(camera)
    db.commit()
    db.refresh(camera)
    return to_camera_response(db, camera)


@router.get("", response_model=list[CameraResponse])
def list_cameras(db: Session = Depends(get_db)) -> list[CameraResponse]:
    """등록된 카메라 및 스트림 활성 상태 조회."""
    cameras = db.scalars(select(Camera).order_by(Camera.id)).all()
    return [to_camera_response(db, camera) for camera in cameras]


@router.get("/{camera_id}", response_model=CameraResponse)
def get_camera(camera_id: int, db: Session = Depends(get_db)) -> CameraResponse:
    return to_camera_response(db, _get_camera(db, camera_id))


@router.patch("/{camera_id}", response_model=CameraResponse)
def update_camera(camera_id: int, payload: CameraUpdate, db: Session = Depends(get_db)) -> CameraResponse:
    """카메라 상태·폴링 주기·스트림 주소·Homography 수정."""
    camera = _get_camera(db, camera_id)
    if payload.name is not None:
        camera.name = payload.name
    if payload.status is not None:
        camera.status = payload.status.value
    if payload.rtsp_url is not None:
        camera.rtsp_url = payload.rtsp_url
    if payload.poll_interval_sec is not None:
        camera.poll_interval_sec = payload.poll_interval_sec
    if payload.homography is not None:
        matrix = np.asarray(payload.homography, dtype=np.float64)
        if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
            raise HTTPException(status_code=422, detail="homography는 유한한 3×3 행렬이어야 합니다.")
        camera.homography_json = json.dumps(payload.homography)
    db.commit()
    db.refresh(camera)
    return to_camera_response(db, camera)


@router.delete("/{camera_id}", status_code=204)
def delete_camera(camera_id: int, db: Session = Depends(get_db)) -> Response:
    """카메라와 연결된 구역·점검 이력을 함께 삭제한다."""
    camera = _get_camera(db, camera_id)
    db.delete(camera)
    db.commit()
    return Response(status_code=204)


@router.post("/{camera_id}/reference", status_code=204)
def upload_reference(
    camera_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """구역 설정용 참조 이미지 업로드 (수동 업로드 카메라)."""
    _get_camera(db, camera_id)
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="업로드 파일이 너무 큽니다.")
    try:
        image = decode_image(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="유효한 이미지 파일이 아닙니다.") from exc

    path = reference_path(settings, camera_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return Response(status_code=204)


@router.get("/{camera_id}/snapshot")
def camera_snapshot(
    camera_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    pipeline: EdgePipeline = Depends(get_pipeline),
) -> Response:
    """구역 설정용 기준 이미지(전처리 적용)를 JPEG로 반환한다.

    - RTSP/VIDEO_FILE: 현재 스트림에서 프레임 1장 캡처
    - UPLOAD: 참조 이미지 → 최근 원본 이미지 → 안내 이미지의 우선순위
    """
    camera = _get_camera(db, camera_id)
    frame: np.ndarray | None = None

    if camera.source_type in (SourceType.RTSP.value, SourceType.VIDEO_FILE.value) and camera.rtsp_url:
        try:
            frame = grab_latest_frame(camera.rtsp_url)
        except CaptureError as exc:
            raise HTTPException(status_code=503, detail=f"스트림에서 프레임을 가져오지 못했습니다: {exc}") from exc
    else:
        reference = reference_path(settings, camera_id)
        if reference.is_file():
            frame = decode_image(reference.read_bytes())
        else:
            last = db.scalar(
                select(Inspection)
                .where(Inspection.camera_id == camera_id, Inspection.raw_image_path.is_not(None))
                .order_by(Inspection.inspected_at.desc(), Inspection.id.desc())
                .limit(1)
            )
            if last is not None and last.raw_image_path:
                path = (settings.storage_dir / last.raw_image_path).resolve()
                if path.is_relative_to(settings.storage_dir) and path.is_file():
                    frame = decode_image(path.read_bytes())

    if frame is None:
        width, height = pipeline.frame_size
        frame = _placeholder(width, height)

    processed = preprocess(frame, pipeline.options, homography_from_json(camera.homography_json))
    return Response(
        content=encode_jpeg(processed),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )
