# Phiên bản Supervisor từ 2026.04 không còn đọc build.yaml, nên ảnh nền ghim ngay tại đây.
FROM python:3.13.17-alpine3.24@sha256:fa0bb0d0cd7c7d6cef30a69094d32ac2b71c7304c87c6107fec100e1ee4eda02

ARG BUILD_VERSION=dev
ARG BUILD_ARCH=amd64

ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /opt/tsb

# Khóa phiên bản và mã băm; chỉ nhận gói dựng sẵn nên không cần trình biên dịch.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock

COPY app ./app
RUN python -m compileall -q app

EXPOSE 8099
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8099/health', timeout=8)"]

LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="app" io.hass.arch="${BUILD_ARCH}"

CMD ["python", "-m", "app.main"]
