# Schema Stoicum: one small container, no third-party dependencies.
FROM docker.io/library/python:3.13-alpine

LABEL org.opencontainers.image.title="Schema Stoicum" \
      org.opencontainers.image.description="A Stoic, Memento Mori life schematic: static app + SQLite JSON API"

RUN adduser -D -H -u 10001 stoic \
 && mkdir -p /data \
 && chown stoic:stoic /data

WORKDIR /app
COPY server/ /app/server/
COPY web/    /app/web/

ENV SCHEMA_DATA=/data \
    SCHEMA_WEB=/app/web \
    SCHEMA_PORT=8080 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER stoic
VOLUME /data
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s \
  CMD wget -qO- http://127.0.0.1:8080/api/health >/dev/null || exit 1

CMD ["python", "/app/server/app.py"]
