"""RTSP 수집기 테스트 (재연결 정책·버퍼 지연 제거)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from edge.rtsp_worker import (
    BACKOFF_SECONDS,
    MAX_CONSECUTIVE_FAILURES,
    CaptureError,
    RtspPoller,
    grab_latest_frame,
)


class FakeCapture:
    """미리 정해진 결과(프레임 또는 예외)를 순서대로 반환하는 캡처 대역."""

    def __init__(self, results: list) -> None:
        self.results = list(results)
        self.calls = 0

    def __call__(self, source: str) -> np.ndarray:
        self.calls += 1
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


FRAME = np.zeros((10, 10, 3), np.uint8)


def test_backoff_sequence_matches_spec() -> None:
    assert BACKOFF_SECONDS == (1, 2, 5, 10)
    assert MAX_CONSECUTIVE_FAILURES == 3


def test_snapshot_returns_first_frame() -> None:
    capture, sleep = FakeCapture([FRAME]), FakeSleep()
    poller = RtspPoller(capture_fn=capture, sleep_fn=sleep)

    assert poller.snapshot("rtsp://cam") is FRAME
    assert capture.calls == 1
    assert sleep.delays == []
    assert poller.failures("rtsp://cam") == 0


def test_retries_then_succeeds() -> None:
    capture = FakeCapture([CaptureError("끊김"), FRAME])
    sleep = FakeSleep()
    poller = RtspPoller(capture_fn=capture, sleep_fn=sleep)

    assert poller.snapshot("rtsp://cam") is FRAME
    assert sleep.delays == [1]
    assert poller.failures("rtsp://cam") == 0  # 성공하면 초기화


def test_three_consecutive_failures_raise() -> None:
    capture = FakeCapture([CaptureError("e")] * 3)
    sleep = FakeSleep()
    poller = RtspPoller(capture_fn=capture, sleep_fn=sleep)

    with pytest.raises(CaptureError):
        poller.snapshot("rtsp://cam")

    assert capture.calls == 3
    assert sleep.delays == [1, 2]
    assert poller.failures("rtsp://cam") == 3


def test_offline_source_waits_longer_before_retry() -> None:
    capture = FakeCapture([CaptureError("e")] * 3 + [FRAME])
    sleep = FakeSleep()
    poller = RtspPoller(capture_fn=capture, sleep_fn=sleep)

    with pytest.raises(CaptureError):
        poller.snapshot("rtsp://cam")
    assert poller.snapshot("rtsp://cam") is FRAME  # 복구

    assert sleep.delays == [1, 2, 5]
    assert poller.failures("rtsp://cam") == 0


def test_offline_backoff_is_capped_at_ten_seconds() -> None:
    capture = FakeCapture([CaptureError("e")] * 5)
    sleep = FakeSleep()
    poller = RtspPoller(capture_fn=capture, sleep_fn=sleep)

    for _ in range(3):
        with pytest.raises(CaptureError):
            poller.snapshot("rtsp://cam")

    assert sleep.delays == [1, 2, 5, 10]
    assert capture.calls == 5


def test_failures_are_tracked_per_source() -> None:
    capture = FakeCapture([CaptureError("e")] * 3 + [FRAME])
    poller = RtspPoller(capture_fn=capture, sleep_fn=FakeSleep())

    with pytest.raises(CaptureError):
        poller.snapshot("rtsp://down")

    assert poller.failures("rtsp://down") == 3
    assert poller.failures("rtsp://other") == 0
    assert poller.snapshot("rtsp://other") is FRAME


def test_grab_latest_frame_reads_video_file(tmp_path) -> None:
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (320, 240))
    for index in range(10):
        writer.write(np.full((240, 320, 3), index * 20, np.uint8))
    writer.release()

    frame = grab_latest_frame(str(path))

    assert frame.shape == (240, 320, 3)


def test_grab_latest_frame_raises_for_missing_source(tmp_path) -> None:
    with pytest.raises(CaptureError):
        grab_latest_frame(str(tmp_path / "missing.mp4"))
