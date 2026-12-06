#!/usr/bin/env bash
# Restore drill: prove a backup can be restored, without touching the live system.
#
#   sudo deploy/restore-drill.sh                       # newest backup from the OFF-SERVER copy
#   sudo deploy/restore-drill.sh --from-copy NAME      # a given backup from the copy
#   sudo deploy/restore-drill.sh --local /srv/tik-backups/tik-...tar   # a file on this server
#
# What it does:
#   1. fetches the backup from the destination in /etc/tik/backup.env (or takes the local file),
#      and says whether it is byte-identical to the server's own copy of the same name;
#   2. creates a scratch database `tik_restore_drill` next to the live one;
#   3. streams the file into a one-off app container, where scripts/backup.py restores it into that
#      database and a scratch folder, checking every SHA-256 (database dump and each original);
#   4. removes the scratch database, folder and downloaded file, whatever happened, and records
#      the result in /var/lib/tik/backup-status (deploy/backup-status.sh shows it).
# The live database, the live documents and the backups themselves are only read.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=deploy/offsite.sh
. "$here/deploy/offsite.sh"
load_backup_config

mode="copy"
name=""
local_file=""
local_folder="${TIK_BACKUP_LOCAL_DIR:-/srv/tik-backups}"
case "${1:-}" in
    ""|--from-copy) name="${2:-}" ;;
    --local) mode="local"; local_file="${2:?--local needs a backup file}" ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 64 ;;
esac

compose=(docker compose --env-file "$here/.env.staging" -f "$here/compose.staging.yaml")
drill_db="tik_restore_drill"
work="$(mktemp -d "${TMPDIR:-/var/tmp}/tik-drill.XXXXXX")"
# Called only by the EXIT trap below, which older shellcheck releases do not follow (SC2317) and
# newer ones report as never invoked (SC2329).
# shellcheck disable=SC2317,SC2329
cleanup() {
    "${compose[@]}" exec -T db sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists $drill_db" >/dev/null 2>&1 || true
    "${compose[@]}" exec -T app rm -rf /backups/restore-drill /backups/drill.tar >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

if [ "$mode" = copy ]; then
    offsite_configured || { echo "no off-server destination configured (TIK_BACKUP_COPY_TO in $TIK_BACKUP_CONFIG); use --local FILE" >&2; exit 1; }
    if [ -z "$name" ]; then
        name="$(offsite_list | tail -1)"
        [ -n "$name" ] || { echo "no backups found at $(offsite_describe)" >&2; exit 1; }
    fi
    echo "fetching $name from $(offsite_describe)"
    offsite_get "$name" "$work/$name" || { echo "could not fetch $name from the destination" >&2; exit 1; }
    file="$work/$name"
    source_label="off-server copy ($(offsite_describe))"
    if [ -f "$local_folder/$name" ]; then
        if cmp -s "$file" "$local_folder/$name"; then
            echo "the copy is byte-identical to $local_folder/$name"
        else
            echo "WARNING: the copy differs from $local_folder/$name" >&2
        fi
    fi
else
    file="$local_file"
    name="$(basename "$file")"
    source_label="local file"
    [ -f "$file" ] || { echo "no such file: $file" >&2; exit 1; }
fi

echo "restoring $name ($source_label) into a scratch database and folder"
"${compose[@]}" exec -T db sh -c "dropdb -U \"\$POSTGRES_USER\" --if-exists $drill_db && createdb -U \"\$POSTGRES_USER\" $drill_db"
# The password is filled in inside the container (single quotes), never on this server's command line.
# shellcheck disable=SC2016
restore_script='rm -rf /backups/restore-drill && cat > /backups/drill.tar && python /app/scripts/backup.py restore /backups/drill.tar --database-url "postgresql+psycopg://$POSTGRES_USER:$POSTGRES_PASSWORD@db:5432/'"$drill_db"'" --data-dir /backups/restore-drill; status=$?; rm -f /backups/drill.tar; exit $status'
if output="$("${compose[@]}" run --rm --no-deps -T app sh -c "$restore_script" < "$file")" \
        && grep -q '^restore verified' <<< "$output"; then
    echo "$output"
    status_set last_drill_ok "$(now_stamp) $name $mode"
    echo "RESTORE DRILL PASSED: $name from the $source_label restores, every hash checked."
    exit 0
fi
echo "$output" >&2
status_set last_drill_failed "$(now_stamp) $name $mode"
echo "RESTORE DRILL FAILED for $name from the $source_label; the lines above say why." >&2
exit 1
