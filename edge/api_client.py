"""엣지 → 백엔드 REST 클라이언트 (사이드카 모드).

카메라·구역 조회, 판정 결과 전송, 카메라 상태 변경을 HTTP로 수행한다.
"""

from __future__ import annotations

import logging
from collections import defaultdict

import numpy as np
import requests

from core.zone_judge import zone_from_normalized
from edge.worker import DeliveryError, SourceSpec

logger = logging.getLogger(__name__)


class EdgeApiClient:
    """백엔드 API 래퍼."""

    def __init__(self, base_url: str, timeout: float = 15.0, session: requests.Session | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _request(self, method: str, path: str, **kwargs) -> object:
        try:
            response = self.session.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise DeliveryError(f"백엔드 연결 실패: {exc}") from exc
        if response.status_code >= 500:
            raise DeliveryError(f"백엔드 오류 {response.status_code}: {response.text[:200]}")
        if response.status_code >= 400:
            raise ValueError(f"{method} {path} 실패 ({response.status_code}): {response.text[:300]}")
        return response.json() if response.content else None

    def list_sources(self, frame_size: tuple[int, int]) -> list[SourceSpec]:
        """백엔드에 등록된 자동 점검 대상 카메라(RTSP/VIDEO_FILE)와 구역을 조회한다."""
        try:
            cameras = self._request("GET", "/api/cameras") or []
            zones = self._request("GET", "/api/zones") or []
        except DeliveryError as exc:
            logger.warning("카메라 목록 조회 실패: %s", exc)
            return []

        width, height = frame_size
        zones_by_camera: dict[int, list] = defaultdict(list)
        for zone in zones:
            zones_by_camera[zone["camera_id"]].append(
                zone_from_normalized(
                    zone["zone_type"],
                    zone["polygon_json"],
                    width,
                    height,
                    name=zone["name"],
                    zone_id=zone["id"],
                    target_classes=zone["target_classes"],
                    buffer_px=zone["buffer_px"],
                )
            )

        specs: list[SourceSpec] = []
        for camera in cameras:
            if camera["source_type"] not in ("RTSP", "VIDEO_FILE"):
                continue
            if camera["status"] == "INACTIVE" or not camera["rtsp_url"]:
                continue
            homography = camera.get("homography")
            specs.append(
                SourceSpec(
                    camera_id=camera["id"],
                    name=camera["name"],
                    source=camera["rtsp_url"],
                    poll_interval_sec=camera["poll_interval_sec"],
                    status=camera["status"],
                    homography=np.asarray(homography, dtype=np.float64) if homography else None,
                    zones=zones_by_camera[camera["id"]],
                )
            )
        return specs

    def deliver(self, payload: dict) -> None:
        """판정 결과를 전송한다. 네트워크·서버 오류는 DeliveryError로 버퍼에 적재된다."""
        try:
            self._request("POST", "/api/inspections/edge", json=payload)
        except ValueError as exc:
            # 4xx: 페이로드 자체가 거부됨 → 재시도해도 성공할 수 없으므로 버리지 않고 로그만 남긴다
            logger.error("판정 결과가 거부되었습니다: %s", exc)

    def update_status(self, camera_id: int, status: str) -> None:
        try:
            self._request("PATCH", f"/api/cameras/{camera_id}", json={"status": status})
        except (DeliveryError, ValueError) as exc:
            logger.warning("카메라 상태 변경 요청 실패: %s", exc)
