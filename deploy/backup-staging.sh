#!/usr/bin/env bash
# Backup of the staging stack, run on the server: nightly by the tik-backup.timer systemd timer
# (installed by deploy/bootstrap.sh), or by hand.
#
#   sudo deploy/backup-staging.sh /srv/tik-backups          # back up, then copy off the server
#   sudo deploy/backup-staging.sh --check-destination       # only test the off-server destination
#
# 1. scripts/backup.py runs inside the app container and STREAMS one tar file (database + every
#    original document, every original hash-checked first) straight to the folder on the server.
#    The file gets its final name only when the stream finished; it is readable only by its owner.
# 2. When /etc/tik/backup.env names a destination (TIK_BACKUP_COPY_TO, see
#    deploy/backup.env.example), the same file is copied there and its SHA-256 at the destination is
#    compared with the local one. A copy that did not happen or does not match makes this script
#    fail (exit 2) with "OFF-SERVER COPY FAILED", and is recorded in /var/lib/tik/backup-status,
#    which deploy/backup-status.sh reads (also shown at every SSH login).
# 3. Server copies older than KEEP_DAYS (default 14) are deleted. Copies at the destination are
#    never deleted by this script: set the retention there (docs/DEPLOYMENT.md section 9).
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=deploy/offsite.sh
. "$here/deploy/offsite.sh"
load_backup_config

if [ "${1:-}" = "--check-destination" ]; then
    offsite_configured || { echo "no destination: set TIK_BACKUP_COPY_TO in $TIK_BACKUP_CONFIG" >&2; exit 1; }
    probe_dir="$(mktemp -d)"
    trap 'rm -rf "$probe_dir"' EXIT
    probe="$probe_dir/tik-destination-check.tmp"
    head -c 4096 /dev/urandom > "$probe"
    if offsite_put "$probe"; then
        echo "destination OK: $(offsite_describe) accepts a file and returns the same SHA-256."
        echo "(a 4 KB test file named tik-destination-check.tmp was left there; you may delete it.)"
        exit 0
    fi
    echo "destination NOT usable: $(offsite_describe); the messages above say why." >&2
    exit 1
fi

destination="${1:?usage: deploy/backup-staging.sh DESTINATION_FOLDER | --check-destination}"
keep_days="${KEEP_DAYS:-14}"
compose=(docker compose --env-file "$here/.env.staging" -f "$here/compose.staging.yaml")
name="tik-$(date -u +%Y%m%dT%H%M%SZ).tar"

umask 077
mkdir -p "$destination"

partial="$destination/$name.partial"
if ! "${compose[@]}" exec -T app python /app/scripts/backup.py backup - --work-dir /backups > "$partial"; then
    rm -f "$partial"
    status_set last_backup_failed "$(now_stamp)"
    echo "backup FAILED" >&2
    exit 1
fi
chmod 600 "$partial"
mv "$partial" "$destination/$name"
status_set last_backup_ok "$(now_stamp) $name"

# Only files this script made (tik-*.tar) are ever pruned.
find "$destination" -maxdepth 1 -type f -name 'tik-*.tar' -mtime +"$keep_days" -print -delete

echo "backup stored: $destination/$name"

if ! offsite_configured; then
    echo "NOTE: no off-server destination is configured (TIK_BACKUP_COPY_TO in $TIK_BACKUP_CONFIG);"
    echo "      this backup exists on this server only."
    exit 0
fi

if offsite_put "$destination/$name"; then
    status_set last_copy_ok "$(now_stamp) $name"
    echo "off-server copy verified: $(offsite_describe)/$name"
else
    status_set last_copy_failed "$(now_stamp) $name"
    echo "OFF-SERVER COPY FAILED for $name to $(offsite_describe). The local backup is fine;" >&2
    echo "the copy must be fixed: run  sudo $here/deploy/backup-staging.sh --check-destination" >&2
    exit 2
fi
