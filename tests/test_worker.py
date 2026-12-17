"""엣지 파이프라인·워커 테스트."""

from __future__ import annotations

import base64

import cv2
import numpy as np
import pytest

from backend.schemas import InspectionEdgePayload
from core.detector import MockDetector
from core.types import Detection, Status, Zone, ZoneType
from edge.buffer import EdgeBuffer
from edge.pipeline import EdgePipeline, build_edge_payload, encode_jpeg
from edge.rtsp_worker import CaptureError, RtspPoller
from edge.worker import DeliveryError, EdgeWorker, SourceSpec

SQUARE = [(200, 150), (800, 150), (800, 600), (200, 600)]
INSIDE = Detection("suitcase", 0.9, (400, 200, 520, 420))
OUTSIDE = Detection("suitcase", 0.9, (1000, 200, 1120, 420))
FRAME = np.full((720, 1280, 3), 100, np.uint8)


def _zone() -> Zone:
    return Zone(ZoneType.KEEP_IN, SQUARE, name="적재구역", zone_id=1, target_classes=("box",))


def _pipeline(detections: list[Detection]) -> EdgePipeline:
    return EdgePipeline(MockDetector(detections))


# ---------------------------------------------------------------------------
# 파이프라인
# ---------------------------------------------------------------------------


def test_pipeline_runs_end_to_end() -> None:
    result = _pipeline([INSIDE, OUTSIDE]).run(FRAME, [_zone()])

    assert result.processed_image.shape == (720, 1280, 3)
    assert result.result_image.shape == (720, 1280, 3)
    assert result.raw_image is FRAME
    assert len(result.detections) == 2
    assert result.judgement.overall_status is Status.VIOLATION
    assert result.inference_ms >= 0
    assert result.preprocess_ms >= 0
    assert result.render_ms >= 0
    assert result.total_ms == result.preprocess_ms + result.inference_ms + result.render_ms


def test_pipeline_normal_when_no_detections() -> None:
    result = _pipeline([]).run(FRAME, [_zone()])

    assert result.judgement.overall_status is Status.NORMAL
    assert result.detections == []


def test_build_edge_payload_is_valid_for_api_schema() -> None:
    result = _pipeline([OUTSIDE]).run(FRAME, [_zone()])

    payload = build_edge_payload(7, result, trigger_type="SCHEDULED")

    validated = InspectionEdgePayload.model_validate(payload)
    assert validated.camera_id == 7
    assert validated.overall_status is Status.VIOLATION
    assert validated.detections[0].foot_point == [1060.0, 420.0]
    assert validated.violations[0].zone_id == 1
    assert validated.violations[0].detection_index == 0
    assert validated.violations[0].violation_type.value == "OUTSIDE_ALLOWED_ZONE"

    for key in ("raw_image_b64", "result_image_b64"):
        image = cv2.imdecode(np.frombuffer(base64.b64decode(payload[key]), np.uint8), cv2.IMREAD_COLOR)
        assert image is not None and image.shape == (720, 1280, 3)


def test_encode_jpeg_rejects_invalid_image() -> None:
    with pytest.raises((ValueError, cv2.error)):
        encode_jpeg(np.zeros((0, 0, 3), np.uint8))


# ---------------------------------------------------------------------------
# 워커
# ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _worker(tmp_path, *, sources, deliver=None, statuses=None, capture_fn=None):
    statuses = statuses if statuses is not None else []
    clock = FakeClock()

    def update_status(camera_id: int, status: str) -> None:
        statuses.append((camera_id, status))
        for spec in sources:  # 실제 환경에서는 다음 주기에 다시 조회되므로 목록에도 반영
            if spec.camera_id == camera_id:
                spec.status = status

    worker = EdgeWorker(
        pipeline=_pipeline([OUTSIDE]),
        poller=RtspPoller(capture_fn=capture_fn or (lambda source: FRAME), sleep_fn=lambda _seconds: None),
        buffer=EdgeBuffer(tmp_path / "edge_queue.db"),
        list_sources=lambda: sources,
        deliver=deliver or (lambda payload: None),
        update_status=update_status,
        clock=clock,
    )
    return worker, clock, statuses


def _source(**kwargs) -> SourceSpec:
    defaults = {"camera_id": 1, "name": "cam", "source": "rtsp://cam", "poll_interval_sec": 30, "zones": [_zone()]}
    return SourceSpec(**{**defaults, **kwargs})


def test_run_cycle_delivers_inspection(tmp_path) -> None:
    delivered: list[dict] = []
    worker, _clock, _statuses = _worker(tmp_path, sources=[_source()], deliver=delivered.append)

    assert worker.run_cycle() == 1

    payload = delivered[0]
    assert payload["camera_id"] == 1
    assert payload["trigger_type"] == "SCHEDULED"
    assert payload["overall_status"] == "VIOLATION"
    assert len(payload["violations"]) == 1


def test_run_cycle_respects_poll_interval(tmp_path) -> None:
    delivered: list[dict] = []
    worker, clock, _statuses = _worker(tmp_path, sources=[_source(poll_interval_sec=30)], deliver=delivered.append)

    assert worker.run_cycle() == 1
    assert worker.run_cycle() == 0  # 아직 주기가 안 됨
    clock.advance(29)
    assert worker.run_cycle() == 0
    clock.advance(1)
    assert worker.run_cycle() == 1
    assert len(delivered) == 2


def test_inactive_and_sourceless_specs_are_skipped(tmp_path) -> None:
    delivered: list[dict] = []
    sources = [_source(camera_id=1, status="INACTIVE"), _source(camera_id=2, source="")]
    worker, _clock, _statuses = _worker(tmp_path, sources=sources, deliver=delivered.append)

    assert worker.run_cycle() == 0
    assert delivered == []


def test_delivery_failure_is_buffered_and_flushed_later(tmp_path) -> None:
    attempts: list[dict] = []
    fail = {"value": True}

    def deliver(payload: dict) -> None:
        if fail["value"]:
            raise DeliveryError("네트워크 단절")
        attempts.append(payload)

    worker, clock, _statuses = _worker(tmp_path, sources=[_source()], deliver=deliver)

    assert worker.run_cycle() == 0
    assert worker._buffer.count() == 1  # 로컬 버퍼에 적재

    fail["value"] = False
    clock.advance(30)
    assert worker.run_cycle() == 2  # 새 점검 1건 + 버퍼 재전송 1건
    assert len(attempts) == 2
    assert worker._buffer.count() == 0


def test_flush_buffer_stops_at_first_failure(tmp_path) -> None:
    def failing_deliver(payload: dict) -> None:
        raise DeliveryError("down")

    buffer = EdgeBuffer(tmp_path / "edge_queue.db")
    buffer.enqueue({"camera_id": 1})
    buffer.enqueue({"camera_id": 2})
    worker, _clock, _statuses = _worker(tmp_path, sources=[], deliver=failing_deliver)

    assert worker.flush_buffer() == 0
    pending = worker._buffer.pending()
    assert [item.attempts for item in pending] == [1, 0]  # 첫 항목 실패 후 중단


def test_camera_goes_offline_after_three_failures_and_recovers(tmp_path) -> None:
    frames = [CaptureError("끊김")] * 3 + [FRAME]

    def capture_fn(source: str) -> np.ndarray:
        item = frames.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    statuses: list[tuple[int, str]] = []
    sources = [_source(status="ACTIVE")]
    worker, clock, _ = _worker(tmp_path, sources=sources, statuses=statuses, capture_fn=capture_fn)

    assert worker.run_cycle() == 0
    assert statuses == [(1, "OFFLINE")]
    assert sources[0].status == "OFFLINE"

    clock.advance(30)
    assert worker.run_cycle() == 1
    assert statuses[-1] == (1, "ACTIVE")  # 복구 시 ACTIVE로 복귀


def test_run_forever_stops_on_event(tmp_path) -> None:
    import threading

    worker, _clock, _statuses = _worker(tmp_path, sources=[])
    stop_event = threading.Event()
    stop_event.set()

    worker.run_forever(tick_seconds=0.01, stop_event=stop_event)  # 즉시 종료
