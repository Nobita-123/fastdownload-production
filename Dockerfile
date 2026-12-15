FROM node:22-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/
COPY --from=frontend-builder /frontend/dist/ frontend/dist/

ENV HOST=0.0.0.0 \
    FASTDOWNLOAD_DATA_DIR=/tmp/fastdownload-data \
    FASTDOWNLOAD_MAX_FILE_SIZE=524288000 \
    FASTDOWNLOAD_MAX_CONCURRENT=2

EXPOSE 8000
WORKDIR /app/backend
CMD ["python", "run.py"]
