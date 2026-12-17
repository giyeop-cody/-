#!/usr/bin/env bash
# 릴리스 번들 생성 — GitHub 등 외부 저장소 없이 배포하기 위한 오프라인 패키지
#
#   PYTHON=.venv/bin/python scripts/build_release.sh 0.1.0
#   PYTHON=.venv/bin/python WITH_WHEELHOUSE=1 scripts/build_release.sh 0.1.0   # 파이썬 휠 포함
#
# 포함 내용: 소스(git archive) + 대시보드 빌드 결과 + 모델 가중치 + (선택) 오프라인 휠
# 산출물: release/safety-zone-inspector-<버전>.tar.gz, release/SHA256SUMS
#
# 주의: git archive 는 커밋된 내용만 담는다. 번들 생성 전에 커밋이 끝나 있어야 한다.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="${1:-$(git describe --tags --always 2>/dev/null || date +%Y%m%d)}"
PYTHON="${PYTHON:-python3}"
NAME="safety-zone-inspector-${VERSION}"
OUT="$ROOT/release/$NAME"

echo "== 1/5 테스트 =="
"$PYTHON" -m pytest -q

echo "== 2/5 대시보드 빌드 =="
(cd frontend && npm ci && npm run build)

echo "== 3/5 소스 추출 =="
rm -rf "$OUT"
mkdir -p "$OUT"
git archive HEAD | tar -x -C "$OUT"
rm -rf "$OUT/frontend/dist"
cp -r frontend/dist "$OUT/frontend/dist"

# 운영 번들에는 데모 샘플을 넣지 않는다 (대시보드의 "데모 샘플" 기능이 자동으로 사라진다)
if [[ "${KEEP_DEMO:-0}" != "1" ]]; then
  rm -rf "$OUT/data/samples"
fi

echo "== 4/5 모델 가중치 =="
mkdir -p "$OUT/models"
if [[ -f models/yolov8n.pt ]]; then
  cp models/yolov8n.pt "$OUT/models/"
else
  echo "경고: models/yolov8n.pt 가 없습니다. 대상 서버에서 자동 다운로드가 필요합니다."
fi

if [[ "${WITH_WHEELHOUSE:-0}" == "1" ]]; then
  echo "== 4-1/5 오프라인 휠 (wheelhouse) =="
  mkdir -p "$OUT/wheelhouse"
  "$PYTHON" -m pip download torch torchvision --index-url https://download.pytorch.org/whl/cpu -d "$OUT/wheelhouse"
  "$PYTHON" -m pip download -r requirements.txt -d "$OUT/wheelhouse"
fi

echo "== 5/5 패키징 =="
tar -czf "$ROOT/release/$NAME.tar.gz" -C "$ROOT/release" "$NAME"
(cd "$ROOT/release" && sha256sum "$NAME.tar.gz" > SHA256SUMS)
rm -rf "$OUT"

echo "완료: release/$NAME.tar.gz ($(du -h "$ROOT/release/$NAME.tar.gz" | cut -f1))"
echo "검증: (cd release && sha256sum -c SHA256SUMS)"
