#!/usr/bin/env bash
# From a fresh Ubuntu 24.04 server to a running Tik staging stack. Safe to run again: a second run
# updates the code to the requested branch or tag, takes a backup first, rebuilds and restarts.
#
#   sudo apt-get update && sudo apt-get install -y git
#   sudo git clone --branch main https://github.com/danieltinker/amos.git /srv/tik
#   sudo bash /srv/tik/deploy/bootstrap.sh --ref main --commit <exact commit from docs/GO_LIVE.md>
#
# Options:
#   --ref NAME        branch or tag to run (default: main)
#   --commit SHA      pin an exact commit (must be on --ref); the checkout is then detached at it
#   --dir PATH        where the repository lives (default: /srv/tik)
#   --repo URL        repository to clone when --dir does not exist yet
#   --backups PATH    where the pre-update backup goes (default: /srv/tik-backups)
#   --skip-firewall   leave the firewall alone (for a server that already has its own rules)
#   --no-update       use the code in --dir as it is (no clone, fetch or checkout)
#
# What it does, in order (see docs/GO_LIVE.md):
#   1. checks the machine (Ubuntu, memory, disk);
#   2. installs Docker Engine and the Compose plugin from Docker's own apt repository (skipped when
#      `docker compose` already works);
#   3. firewall (ufw): allows SSH, 80 and 443 only, then enables it;
#   4. clones or fast-forwards the repository to --ref; it stops if the checkout has local changes;
#   5. creates .env.staging with scripts/make_env.py if there is none (asks for the server name);
#   6. backs up the running stack (only when one is running), then builds and starts it;
#   7. checks, on the loopback address, the app, the proxy and the certificate separately, and
#      prints the next steps. Exit 3: everything runs but the public certificate is not there yet.
#   It also creates /etc/tik/caddy (for the optional trial restriction), /etc/profile.d/tik.sh
#   (the `tik` shortcut), /etc/tik/backup.env (off-server copy settings, from
#   deploy/backup.env.example, never overwritten), the tik-backup.service/.timer systemd units
#   (the timer is enabled only once a destination is configured) and a login message that warns
#   when backups or their off-server copies are missing (deploy/backup-status.sh).
#
# It never deletes data, volumes, files or users, never prints a secret, and never overwrites
# .env.staging.
set -euo pipefail

invocation="$0 $*"
ref="main"
commit=""
dir="/srv/tik"
repo="https://github.com/danieltinker/amos.git"
backups="/srv/tik-backups"
firewall=1
update=1

while [ "$#" -gt 0 ]; do
    case "$1" in
        --ref) ref="${2:?--ref needs a value}"; shift 2 ;;
        --commit) commit="${2:?--commit needs a value}"; shift 2 ;;
        --dir) dir="${2:?--dir needs a value}"; shift 2 ;;
        --repo) repo="${2:?--repo needs a value}"; shift 2 ;;
        --backups) backups="${2:?--backups needs a value}"; shift 2 ;;
        --skip-firewall) firewall=0; shift ;;
        --no-update) update=0; shift ;;
        -h|--help) sed -n '2,36p' "$0"; exit 0 ;;
        *) echo "unknown option: $1 (see --help)" >&2; exit 64 ;;
    esac
done

say() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run it with sudo: sudo bash $invocation"

# ------------------------------------------------------------------------------ 1. the machine
say "Checking the machine"
# shellcheck source=/dev/null
. /etc/os-release
if [ "${ID:-}" != "ubuntu" ] || [ "${VERSION_ID:-}" != "24.04" ]; then
    warn "this script is written for Ubuntu 24.04; found ${PRETTY_NAME:-unknown}. Continuing."
fi
memory_mb=$(( $(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 ))
disk_free_gb=$(( $(df --output=avail -k / | tail -1) / 1024 / 1024 ))
echo "memory: ${memory_mb} MB, free disk: ${disk_free_gb} GB"
[ "$memory_mb" -ge 3500 ] || warn "less than 4 GB of memory; document reading may be slow or fail."
[ "$disk_free_gb" -ge 20 ] || warn "less than 20 GB free disk; the build and the documents need room."

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q ca-certificates curl git openssl openssh-client python3 rclone ufw

# ------------------------------------------------------------------------------ 2. Docker
if docker compose version >/dev/null 2>&1; then
    say "Docker with the Compose plugin is already installed: $(docker compose version --short)"
else
    if dpkg -s docker.io >/dev/null 2>&1; then
        die "Ubuntu's own docker.io package is installed without the Compose plugin. Remove it yourself (sudo apt-get remove docker.io) or install the plugin, then run this again."
    fi
    say "Installing Docker Engine and the Compose plugin from Docker's repository"
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    codename="${UBUNTU_CODENAME:-$VERSION_CODENAME}"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -q
    apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker
    docker compose version
fi

# ------------------------------------------------------------------------------ 3. firewall
if [ "$firewall" -eq 1 ]; then
    say "Firewall: allowing only SSH, 80 and 443"
    # Keep the SSH port that is actually in use, so enabling the firewall cannot lock you out.
    ssh_port="$(sshd -T 2>/dev/null | awk '/^port / {print $2; exit}' || true)"
    ssh_port="${ssh_port:-22}"
    ufw allow "${ssh_port}/tcp" comment 'SSH'
    ufw allow 80/tcp comment 'HTTP (certificate and redirect)'
    ufw allow 443/tcp comment 'HTTPS'
    ufw allow 443/udp comment 'HTTPS (HTTP/3)'
    ufw default deny incoming
    ufw default allow outgoing
    ufw --force enable
    ufw status verbose
    # Docker publishes container ports through its own iptables rules, outside ufw. In this stack
    # only Caddy publishes ports (80 and 443), so that matches the rules above.
else
    say "Firewall: skipped (--skip-firewall)"
fi

# ------------------------------------------------------------------------------ 4. the code
if [ "$update" -eq 0 ]; then
    say "Using the code in $dir as it is (--no-update)"
    [ -f "$dir/compose.staging.yaml" ] || die "$dir does not contain compose.staging.yaml"
    cd "$dir"
elif [ -d "$dir/.git" ]; then
    say "Updating $dir to $ref"
    cd "$dir"
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        die "$dir has local changes to tracked files (git status). Keep or undo them yourself, then run this again."
    fi
    git fetch --tags --prune origin
    if git rev-parse -q --verify "refs/remotes/origin/$ref" >/dev/null; then
        if git rev-parse -q --verify "refs/heads/$ref" >/dev/null; then
            git checkout -q "$ref"
            git merge -q --ff-only "origin/$ref" || die "$ref has local commits that are not on GitHub; not touching them."
        else
            git checkout -q -b "$ref" "origin/$ref"
        fi
    elif git rev-parse -q --verify "refs/tags/$ref" >/dev/null; then
        git checkout -q --detach "refs/tags/$ref"
    else
        die "no branch or tag named $ref on $repo"
    fi
else
    [ ! -e "$dir" ] || die "$dir exists but is not a git checkout; choose another --dir."
    say "Cloning $repo ($ref) into $dir"
    git clone -q --branch "$ref" "$repo" "$dir"
    cd "$dir"
fi
if [ -n "$commit" ] && [ "$update" -eq 1 ]; then
    [[ "$commit" =~ ^[0-9a-f]{7,40}$ ]] || die "--commit must be a commit hash (7 to 40 hex characters)"
    git cat-file -e "${commit}^{commit}" 2>/dev/null || die "commit $commit is not in $repo (check the hash)"
    git merge-base --is-ancestor "$commit" HEAD || die "commit $commit is not on $ref; not checking it out"
    git checkout -q --detach "$commit"
fi
echo "code at $(git rev-parse --short HEAD 2>/dev/null || echo unknown)"

compose=(docker compose --env-file "$dir/.env.staging" -f "$dir/compose.staging.yaml")

# Name every service that is not running or not healthy, with its last health-check output and
# its last log lines, instead of a general "something failed".
explain_unhealthy() {
    local service state health container
    printf '\n%-8s %-10s %s\n' SERVICE STATE HEALTH
    "${compose[@]}" ps -a --format '{{.Service}} {{.State}} {{.Health}}' | while read -r service state health; do
        printf '%-8s %-10s %s\n' "$service" "$state" "${health:--}"
    done
    "${compose[@]}" ps -a --format '{{.Service}} {{.State}} {{.Health}}' | while read -r service state health; do
        if [ "$state" = running ] && { [ -z "$health" ] || [ "$health" = healthy ]; }; then
            continue
        fi
        printf '\n---- %s is %s%s ----\n' "$service" "$state" "${health:+ ($health)}"
        container="$("${compose[@]}" ps -a -q "$service" | head -1)"
        if [ -n "$container" ]; then
            echo "last health checks:"
            docker inspect --format '{{if .State.Health}}{{range .State.Health.Log}}  exit {{.ExitCode}}: {{.Output}}{{end}}{{else}}  (no health check){{end}}' "$container" | tail -5
        fi
        echo "last log lines:"
        "${compose[@]}" logs --no-color --tail 40 "$service" || true
    done
}

# Server-local Caddy additions (the trial access restriction) live outside the checkout.
install -d -m 0755 /etc/tik/caddy
# A `tik` shortcut for every login shell: `tik ps`, `tik logs app`, `tik exec app ...`.
cat > /etc/profile.d/tik.sh <<ALIAS
# Written by $dir/deploy/bootstrap.sh
alias tik='sudo docker compose --env-file $dir/.env.staging -f $dir/compose.staging.yaml'
ALIAS

# Off-server backup copies: settings file, systemd units, login warning (docs/DEPLOYMENT.md 9.4).
if [ ! -f /etc/tik/backup.env ]; then
    install -m 0600 -o root -g root deploy/backup.env.example /etc/tik/backup.env
fi
chmod 600 /etc/tik/backup.env
install -d -m 0700 "$backups"
for unit in tik-backup.service tik-backup.timer; do
    sed -e "s|@DIR@|$dir|g" -e "s|@BACKUPS@|$backups|g" "deploy/systemd/$unit" > "/etc/systemd/system/$unit"
done
systemctl daemon-reload
if [ -d /etc/update-motd.d ]; then
    cat > /etc/update-motd.d/90-tik-backup <<MOTD
#!/bin/sh
# Written by $dir/deploy/bootstrap.sh: warn at login when Tik backups need attention.
$dir/deploy/backup-status.sh --motd || true
MOTD
    chmod 755 /etc/update-motd.d/90-tik-backup
fi
if grep -qE '^TIK_BACKUP_COPY_TO=.+' /etc/tik/backup.env; then
    systemctl enable --now tik-backup.timer
    echo "nightly backup with off-server copy: on (systemctl list-timers tik-backup.timer)"
else
    echo "nightly backup with off-server copy: OFF until TIK_BACKUP_COPY_TO is set in /etc/tik/backup.env"
fi

# ------------------------------------------------------------------------------ 5. settings
if [ -f .env.staging ]; then
    say "Using the existing .env.staging (not changed)"
    chmod 600 .env.staging
else
    say "Creating .env.staging (fresh random secrets)"
    [ -t 0 ] || die "no .env.staging yet and no terminal to ask questions; run this from an interactive SSH session."
    python3 scripts/make_env.py
fi
domain="$(grep -E '^TIK_DOMAIN=' .env.staging | tail -1 | cut -d= -f2)"
[ -n "$domain" ] || die "TIK_DOMAIN is empty in .env.staging"

# The certificate can only be issued when the name points at this server.
resolved="$(getent ahostsv4 "$domain" 2>/dev/null | awk 'NR==1 {print $1}' || true)"
if [ -z "$resolved" ]; then
    warn "$domain does not resolve yet. HTTPS will start working a few minutes after its DNS record points here."
elif ! hostname -I | tr ' ' '\n' | grep -qx "$resolved"; then
    warn "$domain points to $resolved, which is not an address of this machine (fine behind a provider's NAT; otherwise fix the DNS record)."
fi

# ------------------------------------------------------------------------------ 6. backup, build, start
if [ -n "$("${compose[@]}" ps -q app 2>/dev/null)" ]; then
    say "A stack is running: backing it up before the update"
    backup_status=0
    deploy/backup-staging.sh "$backups" || backup_status=$?
    if [ "$backup_status" -eq 2 ]; then
        warn "the local backup is done but its OFF-SERVER COPY FAILED; fix it after the update (deploy/backup-staging.sh --check-destination)."
    elif [ "$backup_status" -ne 0 ]; then
        die "the pre-update backup failed; nothing was changed. See the lines above."
    fi
fi
say "Building and starting the stack (the first build takes several minutes)"
if ! "${compose[@]}" up -d --build --wait --wait-timeout 600; then
    explain_unhealthy
    die "the stack did not become healthy: see the service(s) named above (docs/DEPLOYMENT.md section 11)."
fi
"${compose[@]}" ps

# ------------------------------------------------------------------------------ 7. readiness
# Three separate questions, all asked on this server's loopback address, so the answer does not
# depend on whether the provider lets a server reach its own public address ("hairpin NAT"):
#   a. is the app itself ready (database, schema, disk, worker)?
#   b. does Caddy answer for the name (plain http, which works before any certificate exists)?
#   c. does Caddy serve a valid certificate for the name (https, verified)?
say "Checking the app, the proxy and the certificate for $domain"

app_ready() {
    "${compose[@]}" exec -T app python -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:8000/api/ready", timeout=10)' >/dev/null 2>&1
}
ready=0
for _ in $(seq 1 24); do
    if app_ready; then ready=1; break; fi
    sleep 5
done
if [ "$ready" -ne 1 ]; then
    echo "The app says:"
    "${compose[@]}" exec -T app python -c 'import urllib.request as u
try:
    print(u.urlopen("http://127.0.0.1:8000/api/ready", timeout=5).read().decode())
except Exception as e:
    print("not ready:", getattr(e, "read", lambda: str(e).encode())().decode()[:500])' || true
    explain_unhealthy
    die "the app is not ready (the failing part is named above); see: tik logs app worker"
fi
echo "a. app ready (database, schema, disk, worker)"

# --resolve sends the request to 127.0.0.1 while keeping $domain as the host and TLS name.
local_to_caddy=(--resolve "$domain:80:127.0.0.1" --resolve "$domain:443:127.0.0.1")
http_code="$(curl -s -o /dev/null -w '%{http_code}' "${local_to_caddy[@]}" --max-time 10 "http://$domain/" || true)"
if [ "$http_code" = 000 ]; then
    "${compose[@]}" logs --tail 30 --no-color caddy || true
    die "Caddy does not answer on this server (port 80); its log lines are above."
fi
echo "b. Caddy answers for $domain (http $http_code)"

# A *.localhost name (a local rehearsal or CI) gets Caddy's own local certificate, which nothing
# trusts by default; every real name must present a valid public certificate.
curl_tls=()
case "$domain" in
    localhost|*.localhost) curl_tls=(--insecure) ;;
esac
# With a trial restriction in /etc/tik/caddy, Caddy answers 401/403; that still proves the
# certificate and the proxy.
accepted='^(200|401|403)$'
certificate=0
code=000
for _ in $(seq 1 36); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "${local_to_caddy[@]}" "${curl_tls[@]}" --max-time 10 "https://$domain/api/ready" || true)"
    if [[ "$code" =~ $accepted ]]; then certificate=1; break; fi
    sleep 5
done

cat <<EOF

The stack runs at https://$domain

Next steps (docs/GO_LIVE.md). Log out and in again once, so the "tik" shortcut exists
(it means: sudo docker compose --env-file $dir/.env.staging -f $dir/compose.staging.yaml).
  1. First admin:      tik exec app python -m app.manage create-admin --username YOUR.NAME --display-name "Your name"
  2. API key:          sudo nano $dir/.env.staging   (ANTHROPIC_API_KEY=...), then:  tik up -d
  3. Reader self-test: tik exec app python -m app.manage check-reader
  4. Sign in:          open https://$domain on your laptop; the padlock in the address bar is the proof
  5. Nightly backups:  see docs/DEPLOYMENT.md section 9.1
EOF

if [ "$certificate" -eq 1 ]; then
    echo
    echo "c. certificate valid for $domain (https $code). Done."
    exit 0
fi

cat >&2 <<EOF

========================================================================================
NOT DONE YET: the app and the proxy are fine, but Caddy has no valid certificate for
$domain after 3 minutes. Nothing is wrong with Tik itself. Check, in this order:
  1. DNS: on your laptop, "nslookup $domain" must show this server's public address.
  2. Ports 80 and 443 must be open in the PROVIDER's firewall / security group (its control
     panel), not only on this server: the certificate authority connects from the internet.
  3. Then wait a minute and look again:  tik logs caddy --tail 50
Caddy keeps retrying by itself; there is no need to run this script again. When the padlock
shows in a browser on your laptop, you are done. Relevant Caddy log lines:
========================================================================================
EOF
"${compose[@]}" logs --no-color --tail 200 caddy 2>/dev/null \
    | grep -iE 'acme|certificate|challenge|tls|error|obtain' | tail -15 >&2 || true
exit 3
