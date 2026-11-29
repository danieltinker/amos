#!/bin/sh
# Nightly backup of the staging stack, run on the server (for example from cron).
#
#   deploy/backup-staging.sh /srv/tik-backups        # destination folder on the server
#
# 1. scripts/backup.py runs inside the app container and STREAMS one tar file (database + every
#    original document, every original hash-checked first) straight to the destination folder on
#    the server. Only the database dump is staged inside the container, so the server never needs
#    room for two copies of the originals.
# 2. The file gets its final name only when the stream finished; it is readable only by its owner.
# 3. Server copies older than KEEP_DAYS are deleted. Restoring re-checks every hash.
#
# The destination folder is still on the same server. Copy it off the server (encrypted) as well:
# a backup on the machine it protects does not survive losing that machine. See docs/DEPLOYMENT.md.
set -eu

destination="${1:?usage: deploy/backup-staging.sh DESTINATION_FOLDER}"
keep_days="${KEEP_DAYS:-14}"
here="$(cd "$(dirname "$0")/.." && pwd)"
compose="docker compose --env-file $here/.env.staging -f $here/compose.staging.yaml"
name="tik-$(date -u +%Y%m%dT%H%M%SZ).tar"

umask 077
mkdir -p "$destination"

partial="$destination/$name.partial"
# shellcheck disable=SC2086  # $compose is deliberately split into words
if ! $compose exec -T app python /app/scripts/backup.py backup - --work-dir /backups > "$partial"; then
    rm -f "$partial"
    echo "backup FAILED" >&2
    exit 1
fi
chmod 600 "$partial"
mv "$partial" "$destination/$name"

# Only files this script made (tik-*.tar) are ever pruned.
find "$destination" -maxdepth 1 -type f -name 'tik-*.tar' -mtime +"$keep_days" -print -delete

echo "backup stored: $destination/$name"
