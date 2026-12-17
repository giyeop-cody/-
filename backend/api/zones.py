"""안전 구역 API (/api/zones)."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.deps import get_db
from backend.models import Camera, Violation, Zone
from backend.presenters import to_zone_response
from backend.schemas import ZoneCreate, ZoneResponse
from core.zone_judge import build_zone_polygon

router = APIRouter(prefix="/api/zones", tags=["zones"])


@router.post("", response_model=ZoneResponse, status_code=201)
def upsert_zone(payload: ZoneCreate, response: Response, db: Session = Depends(get_db)) -> ZoneResponse:
    """카메라에 안전 구역 다각형을 등록한다. 같은 카메라·같은 이름이면 수정한다."""
    if db.get(Camera, payload.camera_id) is None:
        raise HTTPException(status_code=404, detail="카메라를 찾을 수 없습니다.")
    try:
        build_zone_polygon(payload.polygon_json)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    zone = db.scalar(select(Zone).where(Zone.camera_id == payload.camera_id, Zone.name == payload.name))
    if zone is None:
        zone = Zone(camera_id=payload.camera_id, name=payload.name, created_at=datetime.now())
        db.add(zone)
    else:
        response.status_code = 200

    zone.zone_type = payload.zone_type.value
    zone.polygon_json = json.dumps(payload.polygon_json)
    zone.target_classes_json = json.dumps(payload.target_classes)
    zone.buffer_px = payload.buffer_px
    zone.is_active = payload.is_active
    db.commit()
    db.refresh(zone)
    return to_zone_response(zone)


@router.get("", response_model=list[ZoneResponse])
def list_zones(
    camera_id: int | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
) -> list[ZoneResponse]:
    """구역 목록 조회."""
    stmt = select(Zone)
    if camera_id is not None:
        stmt = stmt.where(Zone.camera_id == camera_id)
    if not include_inactive:
        stmt = stmt.where(Zone.is_active.is_(True))
    zones = db.scalars(stmt.order_by(Zone.id)).all()
    return [to_zone_response(zone) for zone in zones]


@router.put("/{zone_id}", response_model=ZoneResponse)
def update_zone(zone_id: int, payload: ZoneCreate, db: Session = Depends(get_db)) -> ZoneResponse:
    """구역 수정 (이름·종류·다각형·감시 클래스·버퍼)."""
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")
    if payload.camera_id != zone.camera_id:
        raise HTTPException(status_code=422, detail="구역의 카메라는 변경할 수 없습니다.")
    try:
        build_zone_polygon(payload.polygon_json)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    duplicate = db.scalar(
        select(Zone).where(Zone.camera_id == zone.camera_id, Zone.name == payload.name, Zone.id != zone_id)
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="같은 카메라에 이미 같은 이름의 구역이 있습니다.")

    zone.name = payload.name
    zone.zone_type = payload.zone_type.value
    zone.polygon_json = json.dumps(payload.polygon_json)
    zone.target_classes_json = json.dumps(payload.target_classes)
    zone.buffer_px = payload.buffer_px
    zone.is_active = payload.is_active
    db.commit()
    db.refresh(zone)
    return to_zone_response(zone)


@router.delete("/{zone_id}")
def delete_zone(zone_id: int, db: Session = Depends(get_db)) -> dict:
    """구역 삭제. 위반 이력이 있으면 이력 보존을 위해 비활성화만 한다."""
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")

    history = db.scalar(select(func.count(Violation.id)).where(Violation.zone_id == zone_id)) or 0
    if history:
        zone.is_active = False
        db.commit()
        return {"deleted": False, "deactivated": True, "violation_history": history}

    db.delete(zone)
    db.commit()
    return {"deleted": True, "deactivated": False, "violation_history": 0}


@router.get("/{zone_id}", response_model=ZoneResponse)
def get_zone(zone_id: int, db: Session = Depends(get_db)) -> ZoneResponse:
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="구역을 찾을 수 없습니다.")
    return to_zone_response(zone)
