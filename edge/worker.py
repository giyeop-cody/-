"""엣지 워커: 폴링 주기마다 [캡처 → 판정 → 전송]을 수행한다.

전송 실패(네트워크 단절) 시 결과를 로컬 버퍼에 적재하고, 다음 주기에 재전송한다.
전송 방식(HTTP / 로컬 DB)과 소스 조회 방식은 호출자가 주입한다.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from core.types import Zone
from edge.buffer import EdgeBuffer
from edge.pipeline import EdgePipeline, build_edge_payload
from edge.rtsp_worker import CaptureError, RtspPoller

logger = logging.getLogger(__name__)


class DeliveryError(RuntimeError):
    """백엔드 전송 실패 (재시도 가능)."""


@dataclass
class SourceSpec:
    """엣지가 점검할 카메라 1대와 그 구역 목록."""

    camera_id: int
    name: str
    source: str  # RTSP URL 또는 동영상 파일 경로
    poll_interval_sec: int = 30
    status: str = "ACTIVE"
    homography: np.ndarray | None = None
    zones: list[Zone] = field(default_factory=list)


class EdgeWorker:
    """카메라별 폴링 주기를 지키며 점검을 수행하는 워커."""

    def __init__(
        self,
        pipeline: EdgePipeline,
        poller: RtspPoller,
        buffer: EdgeBuffer,
        list_sources: Callable[[], list[SourceSpec]],
        deliver: Callable[[dict], None],
        update_status: Callable[[int, str], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pipeline = pipeline
        self._poller = poller
        self._buffer = buffer
        self._list_sources = list_sources
        self._deliver = deliver
        self._update_status = update_status
        self._clock = clock
        self._next_due: dict[int, float] = {}

    def run_cycle(self) -> int:
        """주기가 도래한 카메라를 순차(라운드 로빈) 점검하고 버퍼를 재전송한다.

        Returns:
            이번 주기에 백엔드로 정상 전송된 점검 건수.
        """
        delivered = 0
        for spec in self._list_sources():
            if spec.status == "INACTIVE" or not spec.source:
                continue
            if self._clock() < self._next_due.get(spec.camera_id, 0.0):
                continue
            self._next_due[spec.camera_id] = self._clock() + max(5, spec.poll_interval_sec)

            try:
                frame = self._poller.snapshot(spec.source)
            except CaptureError as exc:
                self._on_capture_failure(spec, exc)
                continue
            self._on_capture_success(spec)

            result = self._pipeline.run(frame, spec.zones, spec.homography)
            payload = build_edge_payload(spec.camera_id, result)
            try:
                self._deliver(payload)
                delivered += 1
                logger.info(
                    "점검 전송 완료: camera=%s status=%s violations=%d",
                    spec.name,
                    result.judgement.overall_status.value,
                    len(result.judgement.violations),
                )
            except DeliveryError as exc:
                item_id = self._buffer.enqueue(payload)
                logger.warning("전송 실패 → 로컬 버퍼 적재 (id=%d): %s", item_id, exc)

        delivered += self.flush_buffer()
        return delivered

    def flush_buffer(self, limit: int = 50) -> int:
        """버퍼에 적재된 항목을 순서대로 재전송한다. 실패하면 이번 주기는 중단한다."""
        sent = 0
        for item in self._buffer.pending(limit):
            try:
                self._deliver(item.payload)
            except DeliveryError as exc:
                self._buffer.mark_failed(item.id, str(exc))
                logger.warning("버퍼 재전송 실패 (id=%d, attempts=%d): %s", item.id, item.attempts + 1, exc)
                break
            self._buffer.mark_done(item.id)
            sent += 1
        return sent

    def run_forever(self, tick_seconds: float = 5, stop_event: threading.Event | None = None) -> None:
        """주기적으로 run_cycle을 반복한다."""
        logger.info("엣지 워커 시작 (tick=%.1fs)", tick_seconds)
        while stop_event is None or not stop_event.is_set():
            try:
                self.run_cycle()
            except Exception:  # 한 주기의 오류로 워커 전체가 죽지 않게 한다
                logger.exception("주기 처리 중 오류")
            if stop_event is not None:
                stop_event.wait(tick_seconds)
            else:
                time.sleep(tick_seconds)

    def _on_capture_failure(self, spec: SourceSpec, exc: CaptureError) -> None:
        failures = self._poller.failures(spec.source)
        logger.warning("캡처 실패: camera=%s (%d회 연속) %s", spec.name, failures, exc)
        if failures >= self._poller.max_failures and spec.status != "OFFLINE":
            self._safe_update_status(spec.camera_id, "OFFLINE")

    def _on_capture_success(self, spec: SourceSpec) -> None:
        if spec.status == "OFFLINE":
            self._safe_update_status(spec.camera_id, "ACTIVE")

    def _safe_update_status(self, camera_id: int, status: str) -> None:
        try:
            self._update_status(camera_id, status)
            logger.info("카메라 상태 변경: id=%d → %s", camera_id, status)
        except Exception:
            logger.exception("카메라 상태 변경 실패: id=%d → %s", camera_id, status)
