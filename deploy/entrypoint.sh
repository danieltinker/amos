#!/bin/sh
# Entry point of the Tik image. The first argument picks what this container does:
#
#   web       apply database migrations, then serve the application with uvicorn (default)
#   worker    run the background worker (document analysis, email polling, WhatsApp media)
#   migrate   apply database migrations and exit
#   manage    run `python -m app.manage ...` (for example: manage create-admin --username dana)
#   backup    run scripts/backup.py (for example: backup backup /backups/tik.tar)
#   anything else is executed as given (for example: sh)
set -eu

# The application's own default for TIK_ENV is `test`, which enables test-only sign-in helpers.
# A deployed container must never land there by accident, so the environment is required here.
if [ -z "${TIK_ENV:-}" ]; then
    echo "tik: TIK_ENV is not set. Use TIK_ENV=staging for a deployment (TIK_ENV=test only for the isolated test stack)." >&2
    exit 64
fi

mode="${1:-web}"
if [ "$#" -gt 0 ]; then
    shift
fi

case "$mode" in
    web)
        # Migrations run here, in the single web container, and nowhere else: two processes
        # migrating at the same time could race. The worker starts only after web is healthy.
        python -m app.manage migrate
        # --proxy-headers: trust X-Forwarded-For/-Proto only from FORWARDED_ALLOW_IPS (read by
        # uvicorn itself; compose.staging.yaml sets it to the private network Caddy sits on).
        # Without it the app would think every request is plain http from the proxy's address.
        # One uvicorn process: the in-process worker thread and login throttling assume it.
        exec uvicorn app.main:app \
            --host 0.0.0.0 \
            --port "${PORT:-8000}" \
            --proxy-headers \
            --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
            --workers 1 \
            --no-access-log \
            --no-server-header \
            --timeout-graceful-shutdown 20
        ;;
    worker)
        exec python -m app.worker "$@"
        ;;
    migrate)
        exec python -m app.manage migrate
        ;;
    manage)
        exec python -m app.manage "$@"
        ;;
    backup)
        exec python /app/scripts/backup.py "$@"
        ;;
    *)
        exec "$mode" "$@"
        ;;
esac
