# safety-zone-inspector 컨테이너 이미지 (초안)
#
# 빌드 (저장소 루트에서):
#   docker build -f deploy/Dockerfile -t safety-zone-inspector:0.1.0 .
#
# 모델 가중치(models/yolov8n.pt)는 이미지에 넣지 않는다.
# 폐쇄망에서는 models/ 를 마운트하거나 빌드 전에 복사해 둔다.
#
# 주의: 이 Dockerfile은 개발 환경에 Docker가 없어 빌드 검증을 하지 못했다.
#       실제 배포 전 `docker build` 로 확인해야 한다.

FROM node:20-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip \
 && pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt \
 # Ultralytics가 함께 끌어오는 opencv-python(화면 라이브러리 필요)을 headless 빌드로 교체
 && pip install --force-reinstall --no-deps opencv-python-headless

COPY core/ core/
COPY edge/ edge/
COPY backend/ backend/
COPY scripts/ scripts/
COPY assets/ assets/
COPY data/assets/ data/assets/
COPY .env.example ./
COPY --from=frontend /app/frontend/dist frontend/dist

RUN mkdir -p storage models
EXPOSE 8000

CMD ["python", "-m", "backend.main"]
