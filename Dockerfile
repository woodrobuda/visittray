# Copyright 2026 Roy Woods. Base image pinned by digest (python:3.12-slim as resolved 2026-11-13).
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY src /app/src
RUN useradd --system --uid 10003 appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

USER appuser
VOLUME ["/data"]
EXPOSE 8082
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8082/health', timeout=2)"
# Plain HTTP inside the container only; publish to loopback and terminate TLS at a trusted proxy.
CMD ["python", "-m", "visittray", "--database", "/data/visittray.sqlite3", "serve", "--host", "0.0.0.0", \
     "--port", "8082", "--behind-tls-proxy"]
