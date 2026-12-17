"""SQLAlchemy ORM 모델 (기획서 7장)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class Camera(Base):
    """카메라 및 모의 소스."""

    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False, default="UPLOAD")  # UPLOAD, RTSP, VIDEO_FILE
    rtsp_url: Mapped[str | None] = mapped_column(String(255), nullable=True)  # VIDEO_FILE은 파일 경로
    poll_interval_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    homography_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # 3×3 투영 행렬
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE, INACTIVE, OFFLINE
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)

    zones: Mapped[list[Zone]] = relationship(back_populates="camera", cascade="all, delete-orphan")
    inspections: Mapped[list[Inspection]] = relationship(back_populates="camera", cascade="all, delete-orphan")


class Zone(Base):
    """다각형 안전 구역."""

    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(20), nullable=False)  # KEEP_IN, KEEP_OUT
    polygon_json: Mapped[str] = mapped_column(Text, nullable=False)  # 정규화 꼭짓점 [[x, y], ...] (0.0~1.0)
    target_classes_json: Mapped[str] = mapped_column(Text, nullable=False)  # 감시 대상 클래스 목록
    buffer_px: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)

    camera: Mapped[Camera] = relationship(back_populates="zones")
    violations: Mapped[list[Violation]] = relationship(back_populates="zone", cascade="all, delete-orphan")


class Inspection(Base):
    """점검 수행 이력."""

    __tablename__ = "inspections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id"), nullable=False, index=True)
    inspected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False)  # MANUAL, SCHEDULED
    overall_status: Mapped[str] = mapped_column(String(20), nullable=False)  # NORMAL, BOUNDARY, VIOLATION
    raw_image_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    result_image_path: Mapped[str] = mapped_column(String(255), nullable=False)
    inference_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    violation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # BOUNDARY 제외

    camera: Mapped[Camera] = relationship(back_populates="inspections")
    detections: Mapped[list[Detection]] = relationship(back_populates="inspection", cascade="all, delete-orphan")
    violations: Mapped[list[Violation]] = relationship(back_populates="inspection", cascade="all, delete-orphan")


class Detection(Base):
    """개별 객체 탐지 로그."""

    __tablename__ = "detections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"), nullable=False, index=True)
    class_name: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    bbox_json: Mapped[str] = mapped_column(Text, nullable=False)  # [x1, y1, x2, y2]
    foot_point_json: Mapped[str] = mapped_column(Text, nullable=False)  # [xc, y2]

    inspection: Mapped[Inspection] = relationship(back_populates="detections")
    violations: Mapped[list[Violation]] = relationship(back_populates="detection", cascade="all, delete-orphan")


class Violation(Base):
    """위반 상세 기록 (BOUNDARY 경고 포함)."""

    __tablename__ = "violations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"), nullable=False, index=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id"), nullable=False, index=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("detections.id"), nullable=False, index=True)
    violation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    memo: Mapped[str | None] = mapped_column(Text, nullable=True)  # 운영자 조치 메모 (향후 NLP 분석 대상)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)

    inspection: Mapped[Inspection] = relationship(back_populates="violations")
    zone: Mapped[Zone] = relationship(back_populates="violations")
    detection: Mapped[Detection] = relationship(back_populates="violations")
