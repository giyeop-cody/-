#!/usr/bin/env bash
# MediaMTX 바이너리 다운로드 (개발 시뮬레이션용 모의 RTSP 서버)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$ROOT/tools"
mkdir -p "$TOOLS"

if [[ -x "$TOOLS/mediamtx" ]]; then
  echo "이미 설치됨: $TOOLS/mediamtx ($("$TOOLS/mediamtx" --version 2>/dev/null | head -1))"
  exit 0
fi

VERSION="${MEDIAMTX_VERSION:-$(curl -fsSL https://api.github.com/repos/bluenviron/mediamtx/releases/latest \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])')}"
ARCHIVE="/tmp/mediamtx_${VERSION}.tar.gz"

echo "MediaMTX $VERSION 다운로드 중…"
curl -fsSL -o "$ARCHIVE" \
  "https://github.com/bluenviron/mediamtx/releases/download/${VERSION}/mediamtx_${VERSION}_linux_amd64.tar.gz"
tar -xzf "$ARCHIVE" -C "$TOOLS" mediamtx mediamtx.yml LICENSE
chmod +x "$TOOLS/mediamtx"
echo "설치 완료: $TOOLS/mediamtx"
