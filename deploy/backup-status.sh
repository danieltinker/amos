#!/usr/bin/env bash
# Is the backup chain healthy? Reads /var/lib/tik/backup-status (written by backup-staging.sh and
# restore-drill.sh). Exit 0 when everything is in order, 1 when something needs attention.
#
#   sudo deploy/backup-status.sh           # full summary
#   deploy/backup-status.sh --motd         # short; installed as /etc/update-motd.d/90-tik-backup,
#                                          # so every SSH login shows a problem
#
# Needs attention when: no backup in the last 30 hours; an off-server destination is configured but
# the last copy failed or is older than 30 hours; no destination is configured at all; or the last
# restore drill from the copy failed. A drill older than 35 days is reported as a reminder.
set -uo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=deploy/offsite.sh
. "$here/deploy/offsite.sh"
motd=0
[ "${1:-}" = "--motd" ] && motd=1
if ! load_backup_config 2>/dev/null; then
    TIK_BACKUP_COPY_TO="${TIK_BACKUP_COPY_TO:-}"
fi

now="$(date -u +%s)"
max_age=$((30 * 3600))
problems=()
notes=()

epoch_of() { cut -d' ' -f1 <<< "${1:-0}"; }
when_of() { cut -d' ' -f2 <<< "${1:-}"; }
# "1796566499 2026-12-06T14:14:59Z tik-....tar" -> "2026-12-06T14:14:59Z tik-....tar"
shown() { if [ -n "${1:-}" ]; then cut -d' ' -f2- <<< "$1"; else echo never; fi; }

backup_ok="$(status_get last_backup_ok)"
copy_ok="$(status_get last_copy_ok)"
copy_failed="$(status_get last_copy_failed)"
drill_ok="$(status_get last_drill_ok)"
drill_failed="$(status_get last_drill_failed)"

if [ -z "$backup_ok" ]; then
    problems+=("no backup has been taken yet")
elif [ $((now - $(epoch_of "$backup_ok"))) -gt "$max_age" ]; then
    problems+=("last backup is older than 30 hours ($(when_of "$backup_ok"))")
fi

if [ -z "${TIK_BACKUP_COPY_TO:-}" ]; then
    problems+=("no off-server destination is configured: backups exist on this server only")
else
    if [ -n "$copy_failed" ] && [ "$(epoch_of "$copy_failed")" -ge "$(epoch_of "${copy_ok:-0}")" ]; then
        problems+=("OFF-SERVER COPY FAILED at $(when_of "$copy_failed") (sudo $here/deploy/backup-staging.sh --check-destination)")
    elif [ -z "$copy_ok" ]; then
        problems+=("no backup has been copied off the server yet")
    elif [ $((now - $(epoch_of "$copy_ok"))) -gt "$max_age" ]; then
        problems+=("last off-server copy is older than 30 hours ($(when_of "$copy_ok"))")
    fi
fi

if [ -n "$drill_failed" ] && [ "$(epoch_of "$drill_failed")" -ge "$(epoch_of "${drill_ok:-0}")" ]; then
    problems+=("the last restore drill FAILED at $(when_of "$drill_failed") (sudo $here/deploy/restore-drill.sh)")
elif [ -z "$drill_ok" ]; then
    notes+=("no restore drill recorded yet (sudo $here/deploy/restore-drill.sh)")
elif [ $((now - $(epoch_of "$drill_ok"))) -gt $((35 * 86400)) ]; then
    notes+=("last restore drill was more than 35 days ago ($(when_of "$drill_ok"))")
fi

if [ "$motd" -eq 1 ]; then
    if [ "${#problems[@]}" -gt 0 ]; then
        echo
        echo "*** Tik backups need attention ***"
        printf '  - %s\n' "${problems[@]}"
        echo "  (details: sudo $here/deploy/backup-status.sh)"
        echo
    fi
    [ "${#problems[@]}" -eq 0 ]
    exit
fi

echo "Tik backups"
echo "  destination:        $( [ -n "${TIK_BACKUP_COPY_TO:-}" ] && offsite_describe || echo 'none (this server only)')"
echo "  last backup:        $(shown "$backup_ok")"
echo "  last off-server:    $(shown "$copy_ok")"
[ -n "$copy_failed" ] && echo "  last copy failure:  $(shown "$copy_failed")"
echo "  last restore drill: $(shown "$drill_ok")"
[ -n "$drill_failed" ] && echo "  last drill failure: $(shown "$drill_failed")"
for note in "${notes[@]}"; do echo "  note: $note"; done
if [ "${#problems[@]}" -gt 0 ]; then
    echo "NEEDS ATTENTION:"
    printf '  - %s\n' "${problems[@]}"
    exit 1
fi
echo "OK"
