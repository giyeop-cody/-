"""백엔드 설정. 모든 값은 환경 변수로 재정의할 수 있다."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _load_dotenv() -> None:
    """프로젝트 루트의 .env 를 읽는다 (이미 설정된 환경 변수는 덮어쓰지 않는다)."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    """애플리케이션 설정."""

    database_url: str
    storage_dir: Path
    model_path: str = "models/yolov8n.pt"
    conf_threshold: float = 0.40
    detector_conf_floor: float = 0.40
    target_size: tuple[int, int] = (1280, 720)
    enable_clahe: bool = True
    enable_scheduler: bool = True
    scheduler_tick_sec: int = 5
    frontend_dist: Path = ROOT / "frontend" / "dist"
    max_upload_bytes: int = 20 * 1024 * 1024

    @classmethod
    def from_env(cls) -> Settings:
        _load_dotenv()
        storage_dir = Path(os.getenv("STORAGE_DIR", ROOT / "storage")).resolve()
        return cls(
            database_url=os.getenv("DATABASE_URL", f"sqlite:///{storage_dir / 'safety_zone.db'}"),
            storage_dir=storage_dir,
            model_path=os.getenv("YOLO_MODEL", "models/yolov8n.pt"),
            conf_threshold=float(os.getenv("CONF_THRESHOLD", "0.40")),
            detector_conf_floor=float(os.getenv("DETECTOR_CONF_FLOOR", "0.40")),
            target_size=(
                int(os.getenv("TARGET_WIDTH", "1280")),
                int(os.getenv("TARGET_HEIGHT", "720")),
            ),
            enable_clahe=_env_bool("ENABLE_CLAHE", True),
            enable_scheduler=_env_bool("ENABLE_SCHEDULER", True),
            scheduler_tick_sec=int(os.getenv("SCHEDULER_TICK_SEC", "5")),
            frontend_dist=Path(os.getenv("FRONTEND_DIST", ROOT / "frontend" / "dist")).resolve(),
        )
