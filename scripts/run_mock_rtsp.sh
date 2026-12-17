#!/usr/bin/env bash
# 모의 RTSP 스트림 송출: MediaMTX(RTSP 127.0.0.1:8555, HLS 127.0.0.1:8888) + FFmpeg(루프 송출)
# 브라우저 미리보기는 scripts/hls_preview.py 가 8554 포트에서 HLS 플레이어 페이지를 제공한다.
#
#   ./scripts/run_mock_rtsp.sh [영상파일]
#
# 기본 영상: data/samples/mock_factory.mp4 (python scripts/make_mock_video.py 로 생성)
# 브라우저 미리보기: http://localhost:8554/
# MediaMTX·FFmpeg·미리보기 서버 중 하나라도 종료되면 자동으로 다시 띄운다 (개발 시뮬레이션용 자기 회복).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VIDEO="${1:-$ROOT/data/samples/mock_factory.mp4}"
URL="${RTSP_URL:-rtsp://127.0.0.1:8555/cam1}"
PYTHON="${PYTHON:-python3}"
PREVIEW_PORT="${PREVIEW_PORT:-8554}"
HLS_UPSTREAM="${HLS_UPSTREAM:-http://127.0.0.1:8888}"
STREAM="${URL##*/}"

"$ROOT/scripts/setup_mediamtx.sh"

if [[ ! -f "$VIDEO" ]]; then
  echo "영상이 없습니다: $VIDEO"
  echo "먼저 실행: python scripts/make_mock_video.py"
  exit 1
fi

MEDIAMTX_PID=""
FFMPEG_PID=""
PREVIEW_PID=""

cleanup() {
  for pid in "$FFMPEG_PID" "$MEDIAMTX_PID" "$PREVIEW_PID"; do
    if [[ -n "$pid" ]]; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  wait 2>/dev/null || true
}
# 신호를 받으면 루프를 끝내고(→ EXIT 트랩) 자식 프로세스를 정리한다
trap cleanup EXIT
trap 'exit 0' INT TERM

"$PYTHON" "$ROOT/scripts/hls_preview.py" --port "$PREVIEW_PORT" --upstream "$HLS_UPSTREAM" --stream "$STREAM" &
PREVIEW_PID=$!

while true; do
  echo "[$(date '+%F %T')] MediaMTX 시작"
  "$ROOT/tools/mediamtx" "$ROOT/scripts/mediamtx.yml" &
  MEDIAMTX_PID=$!
  sleep 2

  echo "[$(date '+%F %T')] 송출 시작: $URL  (HLS 미리보기: http://localhost:${PREVIEW_PORT}/)"
  ffmpeg -loglevel warning -re -stream_loop -1 -i "$VIDEO" -c copy -f rtsp "$URL" &
  FFMPEG_PID=$!

  # 하나라도 먼저 끝나면 나머지를 정리하고 다시 시작한다
  wait -n "$MEDIAMTX_PID" "$FFMPEG_PID" "$PREVIEW_PID" || true
  echo "[$(date '+%F %T')] 스트림 프로세스가 종료됨 — 2초 후 재시작"
  kill "$FFMPEG_PID" "$MEDIAMTX_PID" "$PREVIEW_PID" 2>/dev/null || true
  wait "$FFMPEG_PID" "$MEDIAMTX_PID" "$PREVIEW_PID" 2>/dev/null || true
  MEDIAMTX_PID=""
  FFMPEG_PID=""
  PREVIEW_PID=""
  "$PYTHON" "$ROOT/scripts/hls_preview.py" --port "$PREVIEW_PORT" --upstream "$HLS_UPSTREAM" --stream "$STREAM" &
  PREVIEW_PID=$!
  sleep 2
done
