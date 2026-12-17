#!/usr/bin/env python3
"""모의 RTSP 데모 영상 생성 (기획서 6.2 개발 시뮬레이션 환경).

바닥 배경 위에 캐리어를 움직여 합성한 40초 루프 영상을 만든다.
MediaMTX + FFmpeg로 이 영상을 RTSP로 송출하면 실제 CCTV 없이도
엣지 수집 파이프라인을 엔드투엔드로 검증할 수 있다.

사용:
    python scripts/make_mock_video.py
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.synth_copy_paste import (  # noqa: E402
    CANONICAL_SIZE,
    Cutout,
    Placement,
    load_backgrounds,
    load_cutouts,
    paste_object,
)

FPS = 10
DURATION_SEC = 40
#: (시각(초), 캐리어 접지점) — 40초 루프
TIMELINE = [
    (0, (520, 400)),  # 적재 구역 내부 (정상)
    (10, (520, 400)),
    (14, (330, 600)),  # 구역 밖으로 이동 → OUTSIDE_ALLOWED_ZONE
    (24, (330, 600)),
    (28, (1040, 640)),  # 소화전 전면 금지 구역 침범 → INSIDE_FORBIDDEN_ZONE
    (36, (1040, 640)),
    (40, (520, 400)),  # 복귀
]
STATIC_OBJECTS = [Placement("bottle", (660, 430))]


def position_at(t: float) -> tuple[float, float]:
    for (t0, p0), (t1, p1) in zip(TIMELINE, TIMELINE[1:]):
        if t0 <= t <= t1:
            ratio = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            # 부드러운 가감속
            ratio = ratio * ratio * (3 - 2 * ratio)
            return (p0[0] + (p1[0] - p0[0]) * ratio, p0[1] + (p1[1] - p0[1]) * ratio)
    return TIMELINE[-1][1]


def main() -> int:
    parser = argparse.ArgumentParser(description="모의 RTSP 데모 영상 생성")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "samples" / "mock_factory.mp4")
    args = parser.parse_args()

    cutouts: dict[str, Cutout] = load_cutouts()
    _name, background, _zones = load_backgrounds()[0]
    rng = random.Random(7)
    args.out.parent.mkdir(parents=True, exist_ok=True)

    width, height = CANONICAL_SIZE
    command = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "23",
        # 키프레임 간격을 2초로 줄여 RTSP 재접속 시 대기 시간을 줄인다
        "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-sc_threshold", "0",
        "-movflags", "+faststart", str(args.out),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE)
    assert process.stdin is not None

    total_frames = FPS * DURATION_SEC
    for frame_index in range(total_frames):
        t = frame_index / FPS
        canvas = background.copy()
        for placement in STATIC_OBJECTS:
            paste_object(canvas, cutouts[placement.class_name], placement, rng, jitter=False)
        x, y = position_at(t)
        paste_object(canvas, cutouts["suitcase"], Placement("suitcase", (x, y)), rng, jitter=False)
        # 센서 노이즈를 흉내 내 프레임마다 미세한 차이를 준다
        noise = np.random.default_rng(frame_index).normal(0, 1.5, canvas.shape).astype(np.float32)
        canvas = np.clip(canvas.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        process.stdin.write(canvas.tobytes())

    process.stdin.close()
    if process.wait() != 0:
        raise SystemExit("ffmpeg 인코딩 실패")

    print(f"생성 완료: {args.out.relative_to(ROOT)} ({total_frames}프레임, {DURATION_SEC}초 루프)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
