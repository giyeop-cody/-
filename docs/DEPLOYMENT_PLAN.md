# 배포 계획 (GitHub 외)

코드를 GitHub에 올리는 것과 "현장에서 실제로 돌아가게 하는 것"은 별개입니다.
이 문서는 MVP를 실제 작업장에 올리기 위한 **배포물 → 설치 → 운영 → 인수** 절차와, 아직 정해야 할 사항을 정리합니다.

> 먼저 정해야 할 것: **첫 배포 대상(파일럿 현장)과 일정**, **엣지 PC 사양/OS**, **NVR 모델과 읽기 전용 계정 발급 가능 여부**.
> 이 세 가지가 정해져야 Phase 1의 조사표와 장비 구매가 진행됩니다. (11장 참고)

---

## 1. 배포 채널 (GitHub 대신)

| 채널 | 방법 | 적합한 상황 |
| --- | --- | --- |
| **오프라인 릴리스 번들** | `scripts/build_release.sh` → `release/*.tar.gz` + `SHA256SUMS` → USB / 사내 파일 서버 | 폐쇄망 현장 설치 (기본안) |
| 사내 Git 서버 | GitLab / Gitea에 push, 태그로 버전 관리 | 코드 리뷰·이력 관리가 필요할 때 |
| 컨테이너 이미지 | `deploy/Dockerfile` → 사내 레지스트리(Harbor 등) | 클라우드·다지점 확대 단계 |

- 번들에는 소스, 대시보드 빌드 결과, 모델 가중치, (선택) 파이썬 휠이 들어갑니다. 데모 샘플은 제외됩니다.
- `build_release.sh`는 번들을 만들기 전에 **pytest와 대시보드 빌드를 게이트로 실행**합니다.
  GitHub Actions를 쓰지 않는 환경에서는 이 스크립트가 CI 역할을 합니다. (GitLab CI를 쓴다면 같은 단계를 그대로 옮기면 됩니다.)

---

## 2. 배포 토폴로지

기획서 2.3의 세 가지 옵션을 단계로 나눠 적용합니다.

| 단계 | 구성 | 장점 | 주의 |
| --- | --- | --- | --- |
| **A. 단일 머신 통합** | PC 1대에 백엔드 + 엣지 워커 + 대시보드 | 설정이 가장 단순 | 네트워크 분리 환경 미반영 |
| **B1. 엣지 박스 1대 통합** (파일럿 권장) | NVR → 엣지 박스(RTSP 읽기 전용). 박스 안에서 백엔드·엣지 워커·대시보드 모두 실행 | NVR 무변경, 추가 서버 불필요, 네트워크 변경 최소 | 박스 장애 시 전체 중단 |
| **B2. 엣지 박스 + 온프렘 서버** | 엣지 박스(수집·추론) 여러 대 → 사내 서버(백엔드·DB·대시보드) | 카메라·박스 증가에 유리, 데이터 한곳에 모임 | 서버 운영·포트 개방 필요 |
| **C. 엣지-클라우드 분리** | 엣지(수집·추론) + 클라우드(DB·대시보드) | 다지점 관제, NLP 리포트 확장 | 영상 반출 보안 승인 필요 |

**파일럿은 B1을 권장합니다.** 카메라 1~2대라면 서버를 따로 두는 이점이 작고, 폐쇄망에서 서버·방화벽 승인을 받는 기간이 가장 오래 걸리기 때문입니다.
B1에서 `python -m backend.main` 하나만 띄우면 스케줄러가 엣지 워커까지 실행합니다(`ENABLE_SCHEDULER=1`).

---

## 3. 단계별 로드맵

일정은 현장 준비 속도에 따라 달라지므로 상대 기간으로 적습니다.

| 단계 | 기간 | 목표 | 산출물 | 통과 조건 |
| --- | --- | --- | --- | --- |
| Phase 0 (완료) | — | 개발·시연 환경 | 단일 머신 통합, 모의 RTSP, 데모 데이터 | pytest 통과, 엔드투엔드 동작 |
| Phase 1 | D-14 ~ D-1 | 사전 조사·준비 | 현장 조사표, NVR 계정, 엣지 PC, 릴리스 번들, 네트워크 합의 | 조사표 항목 충족, 번들 검증 통과 |
| Phase 2 | D0 (1일) | 설치·시운전 | 서비스 등록, 카메라·구역 설정 | 헬스체크 정상, 수동 점검 1건 이상 성공 |
| Phase 3 | D+1 ~ D+14 | 파일럿 운영 | 2주 운영 로그, 실촬영 프레임, 주간 리뷰 기록 | 7일 무중단, 오탐·미탐 사례 수집 |
| Phase 4 | D+15 ~ D+21 | 평가·튜닝 | 실촬영 라벨셋, 평가 리포트, 임계값·구역 조정 | 8장 인수 기준 충족 → Go/No-Go |
| Phase 5 | 이후 | 확대 | B2/C 전환, 운영 이관 | 운영 매뉴얼·담당자 지정 |

---

## 4. 사전 조사 체크리스트 (Phase 1)

**카메라·NVR**

- [ ] NVR 모델, RTSP URL 형식, 스트림 코덱(H.264 권장), 해상도
- [ ] **읽기 전용 계정 발급 가능 여부** (가능하면 전용 계정, 최소 권한)
- [ ] 동시 세션·연결 빈도 제한 (폴링은 주기마다 연결을 새로 엽니다)
- [ ] 키프레임 간격(GOP): 길면 재접속 때 다음 키프레임까지 대기합니다. 2초 이하 권장
- [ ] 카메라 시야: 구역 테이프와 **객체의 바닥 접지점**이 가려지지 않는지, 조명(주간·야간), 반사

**네트워크**

- [ ] NVR ↔ 엣지 박스 간 VLAN/방화벽: 엣지 박스가 NVR의 RTSP 포트로 **나가는 연결**만 필요
- [ ] 엣지 박스 고정 IP, 관리 PC(대시보드 접속) IP
- [ ] 시간 동기화(NTP) 서버 유무

**장비·설치**

- [ ] 엣지 PC 사양: 4코어 이상 CPU, 16GB RAM, 512GB 이상 SSD, 기가비트 NIC (아래 용량 계산 참고)
- [ ] 전원·UPS, 설치 위치(방진·통풍), 랜 포트

**데이터·운영**

- [ ] 구역에 들어가는 물품 목록 → COCO 클래스로 잡히는지 (상자는 `suitcase`로 대체 중이라 미탐 위험)
- [ ] 점검 주기 (30~60초 권장), 이미지 보관 기간
- [ ] 영상에 작업자 얼굴이 포함될 수 있음 → 접근 권한·보관 기간·반출 절차를 개인정보 담당과 합의
- [ ] 담당자, 알림 채널(메일·메신저), 오탐 피드백 절차

---

## 5. 설치 절차 (B1, 오프라인 번들 기준)

대상 OS는 Ubuntu 22.04 / 24.04 LTS를 권장합니다. (Windows는 5.9 참고)

```bash
# 0) 번들 생성 (인터넷이 되는 PC에서, 대상과 같은 OS·Python 버전에서 휠을 받아야 한다)
PYTHON=.venv/bin/python WITH_WHEELHOUSE=1 scripts/build_release.sh 0.1.0
#    → release/safety-zone-inspector-0.1.0.tar.gz, SHA256SUMS

# 1) 현장 PC로 전달 후 무결성 검증
sha256sum -c SHA256SUMS

# 2) 전용 계정과 디렉터리
sudo useradd --system --create-home --home-dir /opt/safety-zone-inspector --shell /usr/sbin/nologin safetyzone
sudo tar -xzf safety-zone-inspector-0.1.0.tar.gz -C /opt
sudo cp -a /opt/safety-zone-inspector-0.1.0/. /opt/safety-zone-inspector/   # 숨김 파일(.env.example 등) 포함
sudo rm -rf /opt/safety-zone-inspector-0.1.0
sudo chown -R safetyzone:safetyzone /opt/safety-zone-inspector

# 3) 가상환경 + 오프라인 설치 (OS에 python3-venv, python3-pip 필요)
cd /opt/safety-zone-inspector
sudo -u safetyzone python3 -m venv .venv
sudo -u safetyzone .venv/bin/pip install --no-index --find-links wheelhouse torch torchvision
sudo -u safetyzone .venv/bin/pip install --no-index --find-links wheelhouse -r requirements.txt

# 4) 설정
sudo -u safetyzone cp .env.example .env
sudo -u safetyzone chmod 600 .env        # 값 수정: STORAGE_DIR, DATABASE_URL, ENABLE_SCHEDULER=1, LOG_LEVEL
sudo -u safetyzone mkdir -p storage

# 5) 서비스 등록
sudo cp deploy/systemd/* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now safety-zone-api
sudo systemctl enable --now safety-zone-prune.timer safety-zone-backup.timer
sudo mkdir -p /var/backups/safety-zone && sudo chown safetyzone:safetyzone /var/backups/safety-zone

# 6) 방화벽: 관리 PC에서만 대시보드 접근
sudo ufw allow from <관리PC IP> to any port 8000 proto tcp

# 7) 상태 확인
sudo -u safetyzone .venv/bin/python scripts/healthcheck.py \
  --storage-dir storage --buffer-path storage/edge_queue.db
```

이후 브라우저에서 `http://<엣지 박스 IP>:8000` 접속 → **카메라** 탭에서 RTSP 등록 → **구역 설정** 탭에서 구역 그리기.

> 운영 환경에서는 `scripts/seed_demo.py`와 데모 샘플을 실행하지 않습니다. 번들에는 데모 샘플이 포함되지 않습니다.

### 5.9 Windows를 써야 한다면

`scripts/*.sh`는 Git Bash가 필요하고, 서비스 등록은 NSSM 또는 작업 스케줄러로 대신합니다.
Python 3.11을 설치하고 venv·번들 설치 단계는 동일합니다. 검증된 절차가 아니므로 Linux를 권장합니다.

---

## 6. 네트워크·보안

| 포트 | 방향 | 용도 | 비고 |
| --- | --- | --- | --- |
| 554/TCP (NVR 설정에 따름) | 엣지 박스 → NVR | RTSP 읽기 | NVR 쪽 inbound 개방 불필요, NVR 설정 변경 없음 |
| 8000/TCP | 관리 PC → 엣지 박스 | 대시보드·API | 관리 PC IP로 제한 |
| 123/UDP | 엣지 박스 → NTP | 시간 동기화 | 점검 시각의 근거 |
| 8000/TCP (B2) | 엣지 박스 → 백엔드 서버 | 판정 결과 전송 | 서버 방화벽에서 엣지 박스만 허용 |

**보안 점검표**

- [ ] NVR 계정은 읽기 전용, 가능하면 전용 계정
- [ ] 대시보드는 관리 PC에서만 접근 (방화벽)
- [ ] `.env`, `storage/` 파일 권한 제한 (전용 계정만)
- [ ] SSH는 키 인증, 루트 로그인 차단
- [ ] 영상 보관 기간·접근 권한·반출 절차 합의 (개인정보)

**현재 구현의 한계 (파일럿 전 반드시 인지)**

- 인증·권한이 없습니다. 방화벽으로 접근을 막는 것이 유일한 통제입니다.
- RTSP URL에 비밀번호가 포함되며 DB에 평문 저장되고 API·UI에 그대로 보입니다.
- HTTPS가 아닙니다. LAN이라도 스니핑 위험이 있으므로 관리 VLAN 분리를 권장합니다.
- 2단계 과제: 로그인·권한, RTSP 자격증명 암호화/분리, nginx + 사내 CA 기반 HTTPS.

---

## 7. 운영

### 7.1 모니터링

`scripts/healthcheck.py`를 5분마다 실행해 종료 코드(0 정상 / 1 경고 / 2 심각)를 기존 모니터링(Zabbix·Nagios·cron+메일)에 연결합니다.

| 경보 | 의미 | 1차 조치 |
| --- | --- | --- |
| 카메라 `OFFLINE` | 3회 연속 캡처 실패 | NVR·네트워크·계정 확인 |
| 최근 점검 지연 | 허용 시간(기본 300초, 주기의 3배) 초과 | 서비스 상태, 스트림 확인 |
| 엣지 버퍼 적재 | 백엔드 전송 실패 | 백엔드 상태·네트워크 확인 |
| 디스크 사용률 | 80% 경고 / 90% 심각 | 보관 정책 조정, 디스크 증설 |

### 7.2 용량 계획과 보관 정책

관측값: 이미지 1장 평균 약 180KB (1280×720 JPEG). 점검 1건은 원본 + 결과 2장을 저장합니다.

```
카메라 1대 · 30초 주기 = 하루 2,880건 × 2장 × 180KB ≈ 1.0 GB/일
```

`scripts/prune_storage.py`(매일 03:30 타이머)가 기본 정책으로 **원본 7일, 정상·경계 결과 30일, 위반 결과 180일**을 적용합니다.
DB 이력(행)은 통계 원천이므로 삭제하지 않습니다. 정상 결과만 가정하면 카메라 1대당 약 20GB가 유지됩니다(위반 결과 장기 보관분 제외).
보관 기간은 사내 정책에 맞게 `.env`가 아닌 타이머의 실행 인자로 조정합니다.

### 7.3 백업

- `scripts/backup_storage.py --dest /var/backups/safety-zone --keep 14` (매일 04:00 타이머): SQLite 온라인 백업
- 이미지는 용량이 커서 기본 백업에 포함하지 않습니다. 필요하면 `--images`로 아카이브하되 별도 디스크·NAS로 복사
- **복구 절차**: 서비스 중지 → DB 파일 교체 → (이미지 복원) → 서비스 기동 → 헬스체크

### 7.4 로그

`journalctl -u safety-zone-api -f`. journald 용량 제한(`SystemMaxUse`)을 설정해 디스크 고갈을 막습니다.

### 7.5 업그레이드·롤백

1. 백업 실행 → 2. 서비스 중지 → 3. 새 번들 압축 해제(`.venv`, `storage/`, `.env`는 유지) → 4. 기동 → 5. 헬스체크

문제 발생 시 이전 번들을 같은 방식으로 되돌립니다. 구역·이력은 `storage/`에 있으므로 번들 교체와 무관하게 유지됩니다.

> **스키마 변경 주의**: 현재 테이블 생성은 `create_all`만 수행합니다. 기존 테이블에 컬럼을 추가하는 변경은 자동 반영되지 않습니다.
> 파일럿 기간에는 스키마를 동결하고, 변경이 필요해지면 Alembic을 먼저 도입합니다.

### 7.6 시간 동기화

폐쇄망에서 NTP가 없으면 RTC 오차로 `inspected_at`의 신뢰성이 떨어집니다. 사내 NTP 서버를 지정합니다.

---

## 8. 인수 기준 (Phase 4 Go/No-Go)

| 항목 | 기준 | 측정 방법 |
| --- | --- | --- |
| 판정 엔진 | pytest 100% 통과 | `pytest -q` |
| 객체 탐지 | Recall ≥ 0.80 | `data/eval_real/` (100% 실촬영, 50장 이상) 라벨링 후 `scripts/eval_batch.py` |
| 종단 판정 | 미탐률 ≤ 15% | 같은 스크립트 |
| 처리 성능 | 이미지 1장 ≤ 3초 | API `inference_ms` 통계 |
| 수집 연속성 | 7일 무중단, 단선 시 10초 내 복구 | 헬스체크 로그, 카메라 상태 이력 |
| 오탐 | 카메라 1대·1일 ≤ N건 (현장 합의) | 운영자 조치 메모 |
| 운영 | 디스크 < 80%, 버퍼 0건, 백업 성공 | 헬스체크, 백업 로그 |
| 보안 | NVR 설정 무변경, 방화벽·계정 권한 적용 | 설치 점검표 |

실촬영 라벨셋은 파일럿 기간 동안 자동 저장된 원본 프레임에서 만들고, **연속 프레임이 평가에 몰리지 않도록 시간대·장소를 나눠 샘플링**합니다.

---

## 9. 리스크와 대응

| 리스크 | 영향 | 대응 |
| --- | --- | --- |
| COCO에 “상자” 클래스가 없어 `suitcase`로 대체 | 실제 상자 미탐 | 파일럿 첫날 50장 수집해 클래스 매핑 검증. 안 되면 감시 대상 재선정 또는 2단계 파인튜닝 |
| NVR 동시 세션·연결 빈도 제한 | 수집 실패 | 조사 단계에서 확인. 주기를 늘리거나 2단계에서 상시 연결 모드 검토 |
| GOP가 긴 스트림 | 재접속 대기 → 점검 지연 | 카메라 설정 확인. 지연이 주기보다 길면 주기 조정 |
| 시야 가림·접지점 미노출 | 오판 | 설치 시 프레이밍 확인, 구역 재설정 |
| 조명 변화 | 탐지 저하 | CLAHE 적용 중. 야간 별도 임계값은 2단계 |
| 스키마 변경 | 운영 중단 | 파일럿 기간 동결, Alembic 도입 |
| 디스크 고갈 | 중단 | 보관 정책 + 디스크 경보 |
| 작업자 영상 개인정보 | 컴플라이언스 | 보관·접근·반출 절차 합의 |
| Ultralytics AGPL-3.0 | 라이선스 | 상용·폐쇄망 배포 전 검토 |
| 작업자 수용성 | 운영 저해 | 사전 설명·교육, 오탐 피드백 창구 |

---

## 10. 역할 분담 (기획서 10.1)

| 담당 | 배포 단계 업무 |
| --- | --- |
| A (CV/AI/RTSP) | 엣지 PC 설치, 카메라 등록·프레이밍, 임계값 튜닝, 클래스 매핑 검증 |
| B (코어/BE/DB) | 서비스 등록, 방화벽, 백업·모니터링, 업그레이드·롤백, 스키마 관리 |
| C (UI/데이터/QA) | 구역 설정, 작업자 교육, 실촬영 라벨링·평가, 운영 매뉴얼, 주간 리뷰 |

---

## 11. 미결정 사항

- [ ] 첫 배포 대상 현장과 파일럿 일정
- [ ] 엣지 PC OS·사양·구매 수량
- [ ] NVR 모델, 읽기 전용 계정, 세션 제한
- [ ] 점검 주기, 이미지 보관 기간, 개인정보 처리 절차
- [ ] 관리 PC 대수와 접근 방식
- [ ] 알림 채널
- [ ] 예산 (장비·라이선스·작업 공수)

---

## 12. 부속 파일과 검증 현황

| 파일 | 설명 | 검증 |
| --- | --- | --- |
| `scripts/build_release.sh` | 릴리스 번들 생성 (pytest·대시보드 빌드 게이트 포함) | 휠 제외 실행 확인 |
| `deploy/systemd/*.service`, `*.timer` | API, 엣지 워커, 보관 정리·백업 타이머 | `systemd-analyze verify` 통과. **실제 기동은 미검증** |
| `deploy/Dockerfile`, `deploy/docker-compose.yml` | 컨테이너 초안 | **미검증** (Docker 없는 환경에서 작성) |
| `.env.example` | 환경 변수 예시 | 로딩 동작 확인 |
| `scripts/healthcheck.py` | 상태 점검 (종료 코드 0/1/2) | 실행 확인 |
| `scripts/backup_storage.py` | SQLite 온라인 백업, 이미지 아카이브 | 실행 확인 |
| `scripts/prune_storage.py`, `backend/services/maintenance.py` | 이미지 보관 정책 | pytest 7건 |
| `scripts/run_mock_rtsp.sh` | 모의 RTSP (자기 회복 루프) | 개발·시연용, 운영 불필요 |

현장 설치 시 처음 한 번은 5장 절차를 그대로 따라 하되, **6장 보안 점검표와 7.5 스키마 주의 사항을 함께 확인**합니다.
