# shellcheck shell=bash
# Shared by deploy/backup-staging.sh, deploy/restore-drill.sh and deploy/backup-status.sh.
# Sourced, not run. Off-server copies of backups, and the backup status file.
#
# Configuration lives on the server only, in /etc/tik/backup.env (mode 600, owned by root; see
# deploy/backup.env.example). It is deliberately NOT in .env.staging: the application containers
# never see the destination or its credentials.
#
#   TIK_BACKUP_COPY_TO   where every backup is copied. One of:
#                          ssh:USER@HOST:/absolute/folder     another machine, over SSH
#                          rclone:REMOTE:folder               any rclone remote (S3, B2, crypt, ...)
#                          dir:/absolute/folder               a mounted disk (also used by CI)
#   TIK_BACKUP_SSH_KEY          private key for ssh:   (default /etc/tik/backup_ssh_key)
#   TIK_BACKUP_SSH_KNOWN_HOSTS  host key of HOST      (default /etc/tik/backup_known_hosts)
#   TIK_BACKUP_SSH_PORT         (default 22)
#   TIK_BACKUP_RCLONE_CONFIG    rclone configuration  (default /etc/tik/rclone.conf)

TIK_BACKUP_CONFIG="${TIK_BACKUP_CONFIG:-/etc/tik/backup.env}"
TIK_BACKUP_STATUS="${TIK_BACKUP_STATUS:-/var/lib/tik/backup-status}"
SAFE_PATH='^[A-Za-z0-9._/@:+-]+$'

load_backup_config() {
    TIK_BACKUP_COPY_TO=""
    if [ -f "$TIK_BACKUP_CONFIG" ]; then
        if [ ! -r "$TIK_BACKUP_CONFIG" ]; then
            echo "cannot read $TIK_BACKUP_CONFIG: run this with sudo" >&2
            return 1
        fi
        # The file holds paths to credentials; refuse it when others could change it.
        if [ -n "$(find "$TIK_BACKUP_CONFIG" -perm /022 2>/dev/null)" ]; then
            echo "refusing $TIK_BACKUP_CONFIG: group or others can write it (chmod 600)" >&2
            return 1
        fi
        # shellcheck source=/dev/null
        . "$TIK_BACKUP_CONFIG"
    fi
    TIK_BACKUP_SSH_KEY="${TIK_BACKUP_SSH_KEY:-/etc/tik/backup_ssh_key}"
    TIK_BACKUP_SSH_KNOWN_HOSTS="${TIK_BACKUP_SSH_KNOWN_HOSTS:-/etc/tik/backup_known_hosts}"
    TIK_BACKUP_SSH_PORT="${TIK_BACKUP_SSH_PORT:-22}"
    TIK_BACKUP_RCLONE_CONFIG="${TIK_BACKUP_RCLONE_CONFIG:-/etc/tik/rclone.conf}"
    offsite_parse
}

offsite_configured() { [ -n "${TIK_BACKUP_COPY_TO:-}" ]; }

# Splits TIK_BACKUP_COPY_TO into offsite_kind and offsite_target.
offsite_parse() {
    offsite_kind=""
    offsite_target=""
    offsite_configured || return 0
    case "$TIK_BACKUP_COPY_TO" in
        ssh:*) offsite_kind=ssh; offsite_target="${TIK_BACKUP_COPY_TO#ssh:}" ;;
        rclone:*) offsite_kind=rclone; offsite_target="${TIK_BACKUP_COPY_TO#rclone:}" ;;
        dir:*) offsite_kind=dir; offsite_target="${TIK_BACKUP_COPY_TO#dir:}" ;;
        *) echo "TIK_BACKUP_COPY_TO must start with ssh:, rclone: or dir: (see deploy/backup.env.example)" >&2; return 1 ;;
    esac
    if ! [[ "$offsite_target" =~ $SAFE_PATH ]]; then
        echo "TIK_BACKUP_COPY_TO contains characters this script does not accept (spaces, quotes ...)" >&2
        return 1
    fi
    if [ "$offsite_kind" = ssh ]; then
        offsite_host="${offsite_target%%:*}"
        offsite_dir="${offsite_target#*:}"
        if [ "$offsite_host" = "$offsite_target" ] || [ "${offsite_dir#/}" = "$offsite_dir" ]; then
            echo "ssh destination must look like ssh:USER@HOST:/absolute/folder" >&2
            return 1
        fi
    fi
}

# Where the copies go, without credentials (for messages and the status file).
offsite_describe() {
    case "$offsite_kind" in
        ssh) echo "ssh ${offsite_host}:${offsite_dir}" ;;
        rclone) echo "rclone ${offsite_target}" ;;
        dir) echo "folder ${offsite_target}" ;;
        *) echo "not configured" ;;
    esac
}

_ssh() {
    ssh -i "$TIK_BACKUP_SSH_KEY" -p "$TIK_BACKUP_SSH_PORT" -o BatchMode=yes -o IdentitiesOnly=yes \
        -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$TIK_BACKUP_SSH_KNOWN_HOSTS" \
        -o ConnectTimeout=20 "$offsite_host" "$@"
}

_rclone() { rclone --config "$TIK_BACKUP_RCLONE_CONFIG" "$@"; }

_rclone_path() { echo "${offsite_target%/}/$1"; }

# SHA-256 of one backup at the destination (downloads it for rclone remotes that keep no SHA-256).
offsite_hash() {
    local name="$1"
    case "$offsite_kind" in
        ssh) _ssh "sha256sum -- '$offsite_dir/$name'" | cut -d' ' -f1 ;;
        rclone) _rclone hashsum sha256 --download "$(_rclone_path "$name")" | cut -d' ' -f1 ;;
        dir) sha256sum -- "$offsite_target/$name" | cut -d' ' -f1 ;;
    esac
}

# Copy a local backup to the destination under the same name, then prove it arrived intact.
offsite_put() {
    local file="$1" name expected actual
    name="$(basename "$file")"
    expected="$(sha256sum -- "$file" | cut -d' ' -f1)"
    case "$offsite_kind" in
        ssh)
            _ssh "mkdir -p '$offsite_dir' && chmod 700 '$offsite_dir'" || return 1
            # Streamed over the SSH connection itself: no SFTP subsystem needed on the other side.
            _ssh "umask 077 && cat > '$offsite_dir/$name.partial'" < "$file" || return 1
            _ssh "chmod 600 '$offsite_dir/$name.partial' && mv -f '$offsite_dir/$name.partial' '$offsite_dir/$name'" || return 1
            ;;
        rclone)
            _rclone copyto "$file" "$(_rclone_path "$name")" || return 1
            ;;
        dir)
            mkdir -p "$offsite_target" || return 1
            cp -- "$file" "$offsite_target/$name.partial" || return 1
            chmod 600 "$offsite_target/$name.partial"
            mv -f "$offsite_target/$name.partial" "$offsite_target/$name" || return 1
            ;;
    esac
    actual="$(offsite_hash "$name")" || return 1
    if [ "$actual" != "$expected" ]; then
        echo "the copy of $name at the destination does not match the local file (SHA-256)" >&2
        return 1
    fi
}

# Backup names at the destination, oldest first (names carry a UTC timestamp).
offsite_list() {
    case "$offsite_kind" in
        ssh) _ssh "ls -1 '$offsite_dir'" ;;
        rclone) _rclone lsf --files-only "${offsite_target%/}/" ;;
        dir) ls -1 "$offsite_target" ;;
    esac | grep -E '^tik-[0-9]{8}T[0-9]{6}Z\.tar$' | sort
}

offsite_get() {
    local name="$1" file="$2"
    case "$offsite_kind" in
        ssh) _ssh "cat -- '$offsite_dir/$name'" > "$file" ;;
        rclone) _rclone copyto "$(_rclone_path "$name")" "$file" ;;
        dir) cp -- "$offsite_target/$name" "$file" ;;
    esac
}

# ---------------------------------------------------------------- status file (no secrets in it)

status_set() {
    local key="$1" value="$2" dir tmp
    dir="$(dirname "$TIK_BACKUP_STATUS")"
    if ! mkdir -p "$dir" 2>/dev/null || ! tmp="$(mktemp "$dir/.status.XXXXXX" 2>/dev/null)"; then
        echo "note: cannot record the backup status in $TIK_BACKUP_STATUS (run with sudo)" >&2
        return 0
    fi
    if [ -f "$TIK_BACKUP_STATUS" ]; then
        grep -v "^$key=" "$TIK_BACKUP_STATUS" > "$tmp" || true
    fi
    printf '%s=%s\n' "$key" "$value" >> "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$TIK_BACKUP_STATUS"
}

status_get() {
    [ -f "$TIK_BACKUP_STATUS" ] || return 0
    grep "^$1=" "$TIK_BACKUP_STATUS" | tail -1 | cut -d= -f2-
}

now_stamp() { echo "$(date -u +%s) $(date -u +%Y-%m-%dT%H:%M:%SZ)"; }
