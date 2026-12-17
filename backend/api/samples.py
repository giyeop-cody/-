"""데모용 샘플 이미지 API (/api/samples).

발표·시연 편의를 위한 합성 샘플 이미지 목록을 제공한다.
이 샘플은 AI 생성 배경 + Copy-Paste 합성으로 만든 데모 데이터이며, 평가 데이터셋이 아니다.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLES_DIR = ROOT / "data" / "samples"
STATUS_LABEL = {"NORMAL": "정상", "BOUNDARY": "경계", "VIOLATION": "위반"}

router = APIRouter(prefix="/api/samples", tags=["demo"])


def _expected_label(path: Path) -> str:
    """합성 시 자동 생성된 라벨(구역별 기대 판정)을 요약한다."""
    sidecar = path.with_suffix(".json")
    if not sidecar.is_file():
        return "기대 판정 정보 없음"
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    counts = Counter(zone["expected_status"] for obj in data.get("objects", []) for zone in obj.get("zones", []))
    parts = [f"{STATUS_LABEL.get(status, status)} {count}건" for status, count in counts.most_common()]
    return " · ".join(parts) if parts else "정상"


@router.get("")
def list_samples() -> list[dict]:
    """샘플 이미지 목록."""
    return [
        {"name": path.name, "label": _expected_label(path), "url": f"/api/samples/{path.name}"}
        for path in sorted(SAMPLES_DIR.glob("sample_*.jpg"))
    ]


@router.get("/{name}")
def get_sample(name: str) -> FileResponse:
    """샘플 이미지 파일."""
    path = (SAMPLES_DIR / name).resolve()
    if path.suffix.lower() != ".jpg" or not path.is_relative_to(SAMPLES_DIR) or not path.is_file():
        raise HTTPException(status_code=404, detail="샘플 이미지를 찾을 수 없습니다.")
    return FileResponse(path, media_type="image/jpeg")
