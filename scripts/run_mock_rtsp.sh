#!/usr/bin/env bash
# 모의 RTSP 스트림 송출: MediaMTX(127.0.0.1:8554) + FFmpeg(루프 송출)
#
#   ./scripts/run_mock_rtsp.sh [영상파일]
#
# 기본 영상: data/samples/mock_factory.mp4 (python scripts/make_mock_video.py 로 생성)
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
cleanup() {
  if [[ -n "$MEDIAMTX_PID" ]]; then
    kill "$MEDIAMTX_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

"$ROOT/tools/mediamtx" "$ROOT/scripts/mediamtx.yml" &
MEDIAMTX_PID=$!
sleep 2

echo "송출 시작: $URL  (Ctrl+C 로 종료)"
ffmpeg -loglevel warning -re -stream_loop -1 -i "$VIDEO" -c copy -f rtsp "$URL"
