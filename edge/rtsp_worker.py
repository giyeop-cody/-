"""RTSP 스냅샷 수집기.

설계 원칙 (기획서 6장)
- 지능적 폴링: 점검 주기마다 연결 → 최신 프레임 1장 → 해제 (상시 디코딩하지 않음)
- 버퍼 지연 방지: grab()을 연속 호출해 오래된 프레임을 버리고 마지막 프레임만 retrieve()
- 단계적 백오프 재연결: 1초 → 2초 → 5초 → 10초, 3회 연속 실패 시 호출자가 OFFLINE 처리

단독 실행(사이드카 엣지 모드):
    python -m edge.rtsp_worker --api-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Callable

import cv2
import numpy as np

# FFmpeg 백엔드 옵션은 첫 VideoCapture 생성 전에 설정되어야 한다.
# RTSP over TCP + 소켓 타임아웃(마이크로초), 디코더 경고 로그 억제
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "error")

BACKOFF_SECONDS = (1, 2, 5, 10)
MAX_CONSECUTIVE_FAILURES = 3
DEFAULT_DRAIN_FRAMES = 5

logger = logging.getLogger(__name__)


class CaptureError(RuntimeError):
    """프레임 캡처 실패."""


def grab_latest_frame(
    source: str,
    drain_frames: int = DEFAULT_DRAIN_FRAMES,
    open_timeout_ms: int = 5000,
    read_timeout_ms: int = 5000,
) -> np.ndarray:
    """스트림에 연결해 최신 프레임 1장만 가져오고 연결을 해제한다."""
    capture = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
    if not capture.isOpened():
        capture.release()
        raise CaptureError(f"스트림에 연결할 수 없습니다: {source}")
    try:
        for prop, value in (
            (cv2.CAP_PROP_BUFFERSIZE, 1),
            (cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, open_timeout_ms),
            (cv2.CAP_PROP_READ_TIMEOUT_MSEC, read_timeout_ms),
        ):
            try:
                capture.set(prop, value)
            except cv2.error:  # 백엔드가 지원하지 않는 속성은 무시
                pass

        grabbed = False
        for _ in range(max(1, drain_frames)):
            if not capture.grab():
                break
            grabbed = True
        ok, frame = capture.retrieve() if grabbed else capture.read()
        if not ok or frame is None:
            raise CaptureError(f"최신 프레임을 읽지 못했습니다: {source}")
        return frame
    finally:
        capture.release()


class RtspPoller:
    """소스별 연속 실패 횟수를 관리하며 재시도 간격을 단계적으로 늘린다.

    - 한 번의 snapshot() 호출에서 최대 3회 시도 (실패 사이 1초 → 2초 대기)
    - 3회 연속 실패하면 CaptureError를 발생 → 호출자가 카메라를 OFFLINE으로 변경
    - 이미 OFFLINE 상태인 소스는 다음 주기에서 5초 → 10초 간격으로 재시도
    """

    def __init__(
        self,
        capture_fn: Callable[[str], np.ndarray] = grab_latest_frame,
        sleep_fn: Callable[[float], None] = time.sleep,
        backoff: tuple[float, ...] = BACKOFF_SECONDS,
        max_failures: int = MAX_CONSECUTIVE_FAILURES,
    ) -> None:
        self._capture = capture_fn
        self._sleep = sleep_fn
        self._backoff = tuple(backoff)
        self._max_failures = max_failures
        self._failures: dict[str, int] = {}

    def failures(self, source: str) -> int:
        """소스의 현재 연속 실패 횟수."""
        return self._failures.get(source, 0)

    @property
    def max_failures(self) -> int:
        """OFFLINE으로 전환하는 연속 실패 한도."""
        return self._max_failures

    def reset(self, source: str) -> None:
        self._failures.pop(source, None)

    def snapshot(self, source: str) -> np.ndarray:
        """최신 프레임 1장을 반환한다. 연속 실패가 한도에 도달하면 CaptureError."""
        failures = self._failures.get(source, 0)
        if failures >= self._max_failures:
            # 이미 OFFLINE: 재시도 간격을 더 늘려 스트림 서버 부하를 줄인다 (5초 → 10초)
            self._sleep(self._backoff[min(failures, len(self._backoff)) - 1])

        while True:
            try:
                frame = self._capture(source)
            except CaptureError as exc:
                failures += 1
                self._failures[source] = failures
                if failures >= self._max_failures:
                    raise
                delay = self._backoff[failures - 1]
                logger.warning("캡처 실패 (%d회 연속) → %.0f초 후 재시도: %s", failures, delay, exc)
                self._sleep(delay)
            else:
                self._failures[source] = 0
                return frame


def main(argv: list[str] | None = None) -> int:
    """사이드카 엣지 워커 단독 실행."""
    from core.detector import DEFAULT_MODEL_PATH, YoloDetector
    from edge.api_client import EdgeApiClient
    from edge.buffer import DEFAULT_BUFFER_PATH, EdgeBuffer
    from edge.pipeline import EdgePipeline
    from edge.worker import EdgeWorker

    parser = argparse.ArgumentParser(description="엣지 RTSP 수집 워커 (사이드카 모드)")
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--model", default=os.getenv("YOLO_MODEL", DEFAULT_MODEL_PATH))
    parser.add_argument("--conf", type=float, default=float(os.getenv("CONF_THRESHOLD", "0.40")))
    parser.add_argument("--buffer-path", default=os.getenv("EDGE_BUFFER_PATH", DEFAULT_BUFFER_PATH))
    parser.add_argument("--tick", type=int, default=5, help="폴링 루프 주기(초)")
    parser.add_argument("--once", action="store_true", help="한 주기만 실행하고 종료")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    pipeline = EdgePipeline(YoloDetector(args.model), conf_threshold=args.conf)
    client = EdgeApiClient(args.api_url)
    worker = EdgeWorker(
        pipeline=pipeline,
        poller=RtspPoller(),
        buffer=EdgeBuffer(args.buffer_path),
        list_sources=lambda: client.list_sources(pipeline.frame_size),
        deliver=client.deliver,
        update_status=client.update_status,
    )
    if args.once:
        worker.run_cycle()
        return 0
    worker.run_forever(args.tick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
