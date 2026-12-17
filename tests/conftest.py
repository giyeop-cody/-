"""pytest 공통 설정.

프로젝트 루트를 import 경로에 추가해 `core`, `edge`, `backend` 패키지를
설치 없이 바로 임포트할 수 있게 한다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 테스트 출력에서 HTTP 클라이언트의 요청 로그 숨기기
for _name in ("httpx", "httpx2", "httpcore", "urllib3"):
    logging.getLogger(_name).setLevel(logging.WARNING)
