#!/bin/sh
# Nightly backup of the staging stack, run on the server (for example from cron).
#
#   deploy/backup-staging.sh /srv/tik-backups        # destination folder on the server
#
# 1. scripts/backup.py runs inside the app container and writes one verified tar file
#    (database + every original document) into the container's /backups volume.
# 2. The file is copied out to the destination folder on the server, readable only by its owner.
# 3. The copy inside the volume is removed, and server copies older than KEEP_DAYS are deleted.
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

# shellcheck disable=SC2086  # $compose is deliberately split into words
$compose exec -T app python /app/scripts/backup.py backup "/backups/$name"
# shellcheck disable=SC2086
$compose cp "app:/backups/$name" "$destination/$name"
# shellcheck disable=SC2086
$compose exec -T app rm -f "/backups/$name"
chmod 600 "$destination/$name"

# Only files this script made (tik-*.tar) are ever pruned.
find "$destination" -maxdepth 1 -type f -name 'tik-*.tar' -mtime +"$keep_days" -print -delete

echo "backup stored: $destination/$name"
