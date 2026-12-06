# Multi-arch image. python:3.12-slim-bookworm publishes amd64 and arm64,
# including Raspberry Pi 5. No architecture-specific packages are installed.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOMELAB_CONFIG=/config/config.yaml \
    HOMELAB_HOST=0.0.0.0 \
    HOMELAB_DB=/data/homelab.db

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin homelab \
    && mkdir -p /config /data \
    && chown homelab:homelab /config /data

WORKDIR /app
COPY pyproject.toml README.md LICENSE /app/
COPY src /app/src
COPY deploy/docker-entrypoint.sh /entrypoint.sh

RUN pip install --no-cache-dir /app \
    && chmod 755 /entrypoint.sh \
    && chown -R homelab:homelab /app

USER homelab
EXPOSE 8787
VOLUME ["/config", "/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=3)"

ENTRYPOINT ["/entrypoint.sh"]
CMD ["serve"]
