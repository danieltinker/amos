# syntax=docker/dockerfile:1
#
# Tik image. Three stages:
#   frontend  builds dist/ from frontend/ source (the checked-in dist/ is not used in images)
#   staging   the deployable runtime: no synthetic fixtures, TIK_ENV must be given explicitly
#   test      staging + the synthetic fixtures + TIK_ENV=test, for compose.yaml (isolated test stack)
#
# `docker build .` builds the LAST stage. That is deliberately `staging`, so an image built without
# --target never contains test fixtures and never defaults to the test environment.
#
# Run modes (first argument, see deploy/entrypoint.sh): web (default), worker, migrate, manage ...

########################################################################################
FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY tsconfig.json ./
COPY frontend ./frontend
COPY scripts/build.mjs ./scripts/build.mjs
RUN npm run build

########################################################################################
# Debian trixie is pinned on purpose: its postgresql-client is version 17, matching the PostgreSQL 17
# server in compose.staging.yaml. pg_dump refuses to dump a server newer than itself, so an older
# client would make scripts/backup.py fail.
FROM python:3.12-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
# tesseract + Hebrew/English data and the orientation (osd) model: local OCR of scanned documents,
# including pages scanned sideways or upside down (TIK_OCR=auto finds the binary).
# postgresql-client-17: pg_dump/pg_restore for scripts/backup.py.
# tini: PID 1 that forwards signals and reaps OCR / analysis child processes.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-heb tesseract-ocr-eng tesseract-ocr-osd \
      postgresql-client-17 \
      tini \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# The Alembic configuration is migrations/alembic.ini (copied with migrations/ below); the
# application runs migrations through app.db.run_migrations, which reads it from there.
COPY requirements.txt ./
RUN pip install -r requirements.txt \
 && useradd --uid 10001 --user-group --home-dir /home/tik --create-home --shell /usr/sbin/nologin tik \
 && mkdir -p /data /backups \
 && chown tik:tik /data /backups \
 && chmod 0700 /data /backups
COPY app ./app
COPY migrations ./migrations
COPY scripts/backup.py ./scripts/backup.py
COPY deploy/entrypoint.sh deploy/healthcheck.py ./deploy/
COPY --from=frontend /build/dist ./dist
RUN chmod 0755 deploy/entrypoint.sh
ENV TIK_DATA_DIR=/data \
    PORT=8000
USER tik
EXPOSE 8000
# Liveness only. Readiness (database, migrations, worker heartbeat) is GET /api/ready.
# The worker container does not serve HTTP; compose.staging.yaml disables this check for it.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "/app/deploy/healthcheck.py"]
ENTRYPOINT ["/usr/bin/tini", "--", "/app/deploy/entrypoint.sh"]
CMD ["web"]

########################################################################################
FROM base AS test
# The isolated test environment needs the hash-pinned synthetic fixtures (fixture extractor and
# /api/test/* helpers). They never go into the staging image.
COPY --chown=root:root fixtures ./fixtures
ENV TIK_ENV=test

########################################################################################
FROM base AS staging
# No TIK_ENV here on purpose: the entrypoint refuses to start until the operator sets it, so the
# image can never fall back to the application's built-in default (`test`) by accident.
