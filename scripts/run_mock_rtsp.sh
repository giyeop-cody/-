#!/usr/bin/env bash
# 모의 RTSP 스트림 송출: MediaMTX(127.0.0.1:8554) + FFmpeg(루프 송출)
#
#   ./scripts/run_mock_rtsp.sh [영상파일]
#
# 기본 영상: data/samples/mock_factory.mp4 (python scripts/make_mock_video.py 로 생성)
# MediaMTX나 FFmpeg가 예기치 않게 종료되면 자동으로 다시 띄운다 (개발 시뮬레이션용 자기 회복).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VIDEO="${1:-$ROOT/data/samples/mock_factory.mp4}"
URL="${RTSP_URL:-rtsp://127.0.0.1:8554/cam1}"

"$ROOT/scripts/setup_mediamtx.sh"

if [[ ! -f "$VIDEO" ]]; then
  echo "영상이 없습니다: $VIDEO"
  echo "먼저 실행: python scripts/make_mock_video.py"
  exit 1
fi

MEDIAMTX_PID=""
FFMPEG_PID=""

cleanup() {
  for pid in "$FFMPEG_PID" "$MEDIAMTX_PID"; do
    if [[ -n "$pid" ]]; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

while true; do
  echo "[$(date '+%F %T')] MediaMTX 시작"
  "$ROOT/tools/mediamtx" "$ROOT/scripts/mediamtx.yml" &
  MEDIAMTX_PID=$!
  sleep 2

  echo "[$(date '+%F %T')] 송출 시작: $URL"
  ffmpeg -loglevel warning -re -stream_loop -1 -i "$VIDEO" -c copy -f rtsp "$URL" &
  FFMPEG_PID=$!

  # 둘 중 하나라도 먼저 끝나면 나머지를 정리하고 다시 시작한다
  wait -n "$MEDIAMTX_PID" "$FFMPEG_PID" || true
  echo "[$(date '+%F %T')] 스트림 프로세스가 종료됨 — 2초 후 재시작"
  kill "$FFMPEG_PID" "$MEDIAMTX_PID" 2>/dev/null || true
  wait "$FFMPEG_PID" "$MEDIAMTX_PID" 2>/dev/null || true
  MEDIAMTX_PID=""
  FFMPEG_PID=""
  sleep 2
done
