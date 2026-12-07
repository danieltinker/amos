# Deploying Tik to a protected staging server

This guide is for the person who sets up and looks after the server. It assumes you can copy
commands into a Linux terminal and edit a text file; it does not assume you have run servers before.
Read it once from start to end before you begin.

Placeholders used throughout: `tik-staging.example.invalid` is your server's name, `dana` a staff
user name. Replace them with your own values. Nothing in this repository contains real addresses,
passwords or tokens, and nothing you fill in should ever be committed back to it.

## 1. What "staging" is and what it is not

**Staging** (`TIK_ENV=staging`) is a real, internet-reachable installation for the office to try the
system with its own staff accounts:

- staff sign in with a user name and password (optionally an authenticator app);
- the test shortcuts of the developer build are switched off: no test sign-in buttons, no sign-in
  codes shown on screen, no `/api/test/...` addresses, no API documentation pages;
- data lives in PostgreSQL and in a private file volume, behind HTTPS, with backups.

Staging is **not production**. The application refuses to start with `TIK_ENV=production`; that
label is unlocked only after the client has formally accepted the system. Until then:

- do not move the office's own WhatsApp number to it; use a separate test number;
- connecting a mailbox, a WhatsApp number or the Claude reading service, and which documents may be
  put in, are the office owner's decisions, made at deploy time and written down;
- nothing is posted to Liram, filed or paid. The Liram part is a simulator.

Before the first real client document goes in, complete the checklist in section 13.

## 2. What you need

| Item | Notes |
| --- | --- |
| A Linux server | Ubuntu 24.04 LTS or Debian 12/13, 2 CPU cores, 4 GB RAM (8 GB with virus scanning), 40 GB disk or more. Located where the office's privacy rules allow client data to be stored. |
| A domain name you control | For example `tik-staging.example.invalid`. You will add one DNS record. |
| Ports 80 and 443 open to the internet | Needed for HTTPS and for the automatic certificate. Port 22 (SSH) only for administrators. |
| Docker Engine with the Compose plugin | Install from Docker's official instructions for your distribution (`docs.docker.com/engine/install/`). Check with `docker compose version`. |
| Git | `sudo apt-get install git` |
| An e-mail address for certificate notices | Goes into `TIK_ACME_EMAIL`. |
| Somewhere off the server for backups | Another machine, or encrypted cloud storage. |

Optional, only if you will connect them: an office mailbox that allows IMAP, a Meta (Facebook)
business account with a WhatsApp Business test number, an Anthropic API account, an SMTP account for
client sign-in codes.

## 3. Step by step on a plain Linux server

All commands run on the server, as a normal user that is allowed to use Docker.

For a first trial, [GO_LIVE.md](GO_LIVE.md) does sections 3.1 to 3.6 with one script
(`deploy/bootstrap.sh`: Docker from Docker's repository, firewall, code, settings, start, readiness).
The steps below are what it does, for doing them by hand or understanding them.

The script's last step checks three things on the server's own loopback address, so the answer does
not depend on whether the provider lets a server reach its own public address: **a.** the app is
ready (`/api/ready` inside the app container: database, schema, disk, worker); **b.** Caddy answers
for the name over plain http; **c.** Caddy serves a valid certificate for the name (https,
verified; for a `*.localhost` name, Caddy's own local certificate is accepted). Exit status: **0**
when all three pass ("Done"); **3** when a and b pass but no valid certificate arrived within about
3 minutes ("NOT DONE YET": check the DNS record and ports 80 and 443 in the provider's firewall;
Caddy keeps retrying and the script need not be run again); **1** for any other failure
("STOPPED", with the failing service's health checks and log lines).

### 3.1 Point the name at the server

At your DNS provider, create an **A record** for `tik-staging.example.invalid` with the server's
public IPv4 address (and an AAAA record if the server has IPv6). Wait until

```bash
getent hosts tik-staging.example.invalid
```

prints the server's address. The certificate cannot be issued before that.

### 3.2 Get the code

```bash
sudo mkdir -p /srv/tik && sudo chown "$USER" /srv/tik
git clone https://github.com/danieltinker/amos.git /srv/tik
cd /srv/tik
git checkout <the release tag or commit you were told to deploy>
```

### 3.3 Write the settings file

The quickest way is `python3 scripts/make_env.py` (run by `deploy/bootstrap.sh` when no file exists):
it asks for the server name and an e-mail address, fills in fresh random secrets, refuses to
overwrite an existing file and makes it readable only by you. By hand instead:

```bash
cp .env.staging.example .env.staging
chmod 600 .env.staging
nano .env.staging
```

The file explains every setting in plain language; the complete settings table with defaults is in
[RUNBOOK.md](RUNBOOK.md) §4. At minimum replace:

- `TIK_DOMAIN` and `TIK_PUBLIC_URL` (same name, the second with `https://`);
- `TIK_ACME_EMAIL`;
- `POSTGRES_PASSWORD`: output of `openssl rand -hex 24`;
- `TIK_SECRET_KEY`: output of `openssl rand -hex 32`.

Leave everything else as it is for the first start. Mailbox, WhatsApp, Claude and virus scanning are
added later (sections 5 to 8).

> **Important.** `.env.staging` holds passwords. The repository's `.gitignore` ignores `.env` and
> `.env.*` (except the `.example` files), but still never run `git add .` in `/srv/tik`; check
> `git status` shows nothing to commit after editing. Keep a copy of this file in the office's
> password manager: without `TIK_SECRET_KEY` and `POSTGRES_PASSWORD` a backup is much harder to use.

To save typing, define a shortcut for this terminal session (repeat it after every new login):

```bash
alias tik='docker compose --env-file /srv/tik/.env.staging -f /srv/tik/compose.staging.yaml'
```

### 3.4 First start

```bash
cd /srv/tik
tik build            # builds the image: a few minutes the first time
tik up -d            # starts database, app, worker and Caddy in the background
tik ps               # all four "running"; db, app and worker "healthy" within a minute or two
```

What happens on start:

1. `db` (PostgreSQL 17) starts and creates an empty database the first time.
2. `app` waits for the database, runs `python -m app.manage migrate` (creates or updates the tables),
   then starts serving. It does **not** do background work (`TIK_WORKERS=0`).
3. `worker` starts once the app is healthy, and does the background work: reading documents,
   polling the mailbox, downloading WhatsApp media. Its health check (`python -m app.worker check`)
   is healthy only while its own heartbeat is recent and the schema is at head; a worker that runs
   but is stuck turns "unhealthy" in `tik ps` (Docker does not restart it by itself: look at
   `tik logs worker`, then `tik restart worker`). The health checks use `start_interval`, which
   needs Docker Engine 25 or newer (bootstrap installs a current one).
4. `caddy` requests the HTTPS certificate for `TIK_DOMAIN` and starts forwarding to the app.

If something is not running, look at its log, for example `tik logs app --tail 100` (section 11).
An error that names a missing variable means a setting in `.env.staging` is missing or empty.

Migrations can also be run on their own (for example before an update): `tik run --rm app migrate`.

### 3.5 Create the first administrator

```bash
tik exec app python -m app.manage create-admin --username dana --display-name "Dana"
```

You are asked for a password (at least 12 characters; it is not shown while you type). Because you
typed it yourself, this account is **not** asked to change it at first sign-in. The other
management commands (`reset-password`, `list-users`, ...) are listed by
`tik exec app python -m app.manage --help`. Further staff
accounts are created by the administrator in the app under הגדרות וכלים → משתמשי המשרד.

(Alternative: `TIK_BOOTSTRAP_ADMIN_USERNAME`/`_PASSWORD` in `.env.staging` create the first admin
automatically at start-up. That admin must change the password at first sign-in. If you use them,
remove the password line again after the first sign-in.)

### 3.6 Check it is ready

From any computer (on the server itself, some providers do not let a machine reach its own public
address; there add `--resolve tik-staging.example.invalid:443:127.0.0.1` to each `curl`, which is
what `deploy/bootstrap.sh` does):

```bash
curl -fsS https://tik-staging.example.invalid/api/health
curl -fsS https://tik-staging.example.invalid/api/ready
```

`/api/health` only says the web process answers. `/api/ready` checks the database, that migrations
are at the latest version, that originals can be written, that the data disk has at least
`TIK_MIN_FREE_MB` free (default 1024 MiB; the `disk` part shows `free_mb`), and the worker's
heartbeat; it answers HTTP 503 with the failing part named when something is wrong. Below the same
limit, uploads are refused (`507`, "not enough free space"; nothing is stored, an e-mail stays unread
in the mailbox and a WhatsApp download is retried; the upload and `.eml` answers are tested, the connector paths are read from the code). Nothing sends an alert by itself: point your
uptime monitor at `/api/ready`, so a full disk shows up before staff see refused uploads. Then open
`https://tik-staging.example.invalid` in a browser, sign in as the administrator (a bootstrap admin is asked to change
the password first) and, ideally, set up the authenticator app under "my account".

Also check that the test shortcuts are really gone (each should say 404 or 405, never 200):

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://tik-staging.example.invalid/api/test/staff-login
curl -s -o /dev/null -w '%{http_code}\n' https://tik-staging.example.invalid/docs
curl -s -o /dev/null -w '%{http_code}\n' https://tik-staging.example.invalid/openapi.json
```

### 3.7 During the trial: let only the office in

The sign-in page is reachable from the whole internet. Lockouts are per account **and** network
address (section 3.8), so a stranger cannot lock staff out, but while the system is on trial it is
simpler to let only the office reach it. Caddy already supports this; you switch it on with one
file **outside the repository**, in `/etc/tik/caddy/` on the server (Caddy reads every `*.caddy` file
there; `deploy/bootstrap.sh` creates the folder). Use **one** of the two examples:

- **(a) Only the office's addresses** (everyone else gets 403):

  ```bash
  sudo cp /srv/tik/deploy/caddy-examples/allow-office-ips.caddy.example /etc/tik/caddy/access.caddy
  sudo nano /etc/tik/caddy/access.caddy      # put the office's public IP addresses after "not remote_ip"
  tik restart caddy
  ```

- **(b) One shared trial password** in front of the whole site (user name `office`; the browser asks
  once, then staff sign in to Tik as usual):

  ```bash
  tik exec caddy caddy hash-password          # type the password twice; copy the line starting with $2a$
  sudo cp /srv/tik/deploy/caddy-examples/trial-password.caddy.example /etc/tik/caddy/access.caddy
  sudo nano /etc/tik/caddy/access.caddy      # paste the hash in place of the placeholder
  tik restart caddy
  ```

To lift the restriction: `sudo rm /etc/tik/caddy/access.caddy && tik restart caddy`.

Both leave `/api/whatsapp/webhook` open, because Meta must reach it. Because the file is outside the
checkout, updates (`git pull`, `deploy/bootstrap.sh`) are not blocked by it. An outside uptime
monitor pointed at `/api/ready` gets 401/403 while a restriction is on; monitor from an allowed
address, or with the trial user name and password. CI loads both examples into the real Caddy and
checks 401, 403, the open webhook and the lifted state. Whether to use one, and which, is the
office's decision.

### 3.8 Sign-in lockout

Five wrong sign-ins for one user name from one network address lock that address out of that account
for 15 minutes (`423`); the same person can still sign in from another address, and other users are
unaffected. 50 failures from all addresses together lock the account itself. 20 failures from one
address within 15 minutes, for any user names, block that address for the rest of the window. An
administrator clears a lock by resetting the password (or `tik exec app python -m app.manage
reset-password --username NAME`). Details: [STAFF_ACCESS.md](STAFF_ACCESS.md).

## 4. How the pieces fit

```
internet ──443──▶ caddy ──(edge network)──▶ app ──┐
                                                  ├─(backend network, no internet)─▶ db (PostgreSQL)
                    worker ───────────────────────┤                                  clamav (optional)
                      └──(egress network)──▶ mailbox, Meta Graph API, Claude API (only if enabled)
```

- Only Caddy publishes ports. The database is never reachable from outside.
- Originals are stored in the `objects` volume, named by their SHA-256 hash, and never changed.
- Database and `objects` volume belong together: back up and restore them together (section 9).
- The image contains local OCR (tesseract with Hebrew, English and orientation data) and the PostgreSQL 17
  client tools.
  The staging image contains **no** synthetic test fixtures; those exist only in the `test` image
  built by `compose.yaml`.

## 5. Connecting a mailbox (e-mail intake)

Until a mailbox is connected, staff save e-mails as `.eml` files or download the attachments and add
them through הוספת מסמכים → במייל. Connected or not, the documents end up in the same inbox.

Which values go where (all in `.env.staging`, then `tik up -d` to apply):

| Setting | Where the value comes from |
| --- | --- |
| `TIK_IMAP_HOST`, `TIK_IMAP_PORT` | Your mail provider's IMAP server name; port 993 (TLS). |
| `TIK_IMAP_USER` | The mailbox address, for example a dedicated `documents@` mailbox. |
| `TIK_IMAP_PASSWORD` | An **app password** created in the mailbox's security settings (usually requires two-step sign-in to be on). Not the person's normal password. |
| `TIK_IMAP_FOLDER` | Usually `INBOX`. A dedicated folder works too, filled by a mail rule. |
| `TIK_IMAP_MARK_SEEN` | `1` marks a message read once it is safely stored. Mail is never deleted or moved. |

Some providers no longer accept passwords for IMAP at all and require **OAuth** sign-in (this is
the case for Microsoft 365 business mailboxes, and for Google Workspace where the administrator has
turned app passwords off). Check `docs/EMAIL_INTAKE.md` for what this release supports; if your
provider needs OAuth and it is not supported, keep using manual upload, or use a mailbox at a
provider that offers app passwords and forward client mail to it.

Remember that the sender of an e-mail can be forged. The system uses the sender only to narrow down
the candidates; filing still needs the client's own ID number in the document, and every filed
document waits for a person's approval. Details: `docs/EMAIL_INTAKE.md`.

## 6. Connecting a WhatsApp Business number

Use a **separate test number**, not the office's existing number. Full instructions and the Meta
documentation pages are in `docs/WHATSAPP_INTAKE.md`; this is the map of which value goes where.

In the Meta developer dashboard (an app of type "Business" with the WhatsApp product added):

| Meta dashboard | `.env.staging` |
| --- | --- |
| A random string you invent (`openssl rand -hex 16`), typed as the webhook **Verify token** | `WHATSAPP_VERIFY_TOKEN` |
| App settings → Basic → **App secret** | `WHATSAPP_APP_SECRET` |
| A **system user access token** with the WhatsApp messaging permission (Business settings → System users) | `WHATSAPP_ACCESS_TOKEN` |
| WhatsApp → API setup → **Phone number ID** (a long number, not the phone number itself) | `WHATSAPP_PHONE_NUMBER_ID` |
| The Graph API version shown in your Meta app, like `vNN.N` (there is **no default**; without it nothing is downloaded) | `WHATSAPP_GRAPH_VERSION` |

Then:

1. Put the five values in `.env.staging` and run `tik up -d`.
2. In the Meta dashboard, WhatsApp → Configuration → Webhook, enter the **Callback URL**
   `https://tik-staging.example.invalid/api/whatsapp/webhook` and the same verify token, and press
   verify. Meta calls the server; the app answers only if the token matches.
3. Subscribe the webhook to the `messages` field.
4. Send a test PDF from a phone to the test number and watch it appear in the inbox.

Without `WHATSAPP_APP_SECRET` the webhook answers 503 and stores nothing: every message must carry
Meta's signature. Documents that arrive by WhatsApp and are of a sensitive kind (by default form
106, bank form 867 and ID cards) or could not be recognised always wait for a person and are never
sent to an external reading service.

## 7. Optional: Claude-API document reading

By default every document is read **only on this server** (PDF text and local Hebrew OCR). The
Claude API can be added to read documents the local reader could not, but this sends document bytes
to Anthropic, so it is behind a gate that is checked **before** anything is sent:

1. The office has approved the provider's data-handling terms in writing. Only then set
   `TIK_PROVIDER_PRIVACY_APPROVED=yes`.
2. `TIK_EXTERNAL_EXTRACTOR=claude`, `ANTHROPIC_API_KEY` and `TIK_CLAUDE_MODEL` are all set (there
   is no default model; choose one deliberately).
3. The document's channel is listed in `TIK_EXTERNAL_CHANNELS` (empty by default = nothing goes out).
4. The local check allows it: ID cards never go out; unrecognised or restricted WhatsApp documents
   never go out; and a document the local reader could not classify at all never goes out unless
   `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes` (default `no`; such a file could be, for example, an ID card
   photo that was not recognised).

A document type found only by the external reader is never filed automatically; staff file it.

If any condition is not met, nothing is sent and the document is handled locally. Treat the API key
like a password.

## 8. Optional: virus scanning with ClamAV

```bash
# in .env.staging:  TIK_CLAMAV_HOST=clamav
tik --profile clamav up -d
```

The first start downloads the virus signatures and can take several minutes; the `clamav` container
needs 2 to 3 GB of memory. While `TIK_CLAMAV_HOST` is set, every incoming file is scanned before it
is stored. A detected file is refused with a Hebrew message. If the scanner cannot be reached,
uploads are **refused** too ("fail closed"), so never set `TIK_CLAMAV_HOST` without running the
`clamav` service. To stop scanning, remove the setting first, then the service.

## 9. Backups and the restore drill

A backup is one `.tar` file with the database (PostgreSQL custom-format dump) and every original
document, with SHA-256 hashes for all of it. Sign-in sessions and login codes are deliberately left
out, so after a restore everyone signs in again. The backup can be taken while the system runs: the
database dump and the list of files come from the same moment.

### 9.1 Taking backups

```bash
sudo /srv/tik/deploy/backup-staging.sh /srv/tik-backups
```

The script streams the backup straight from the app container into `tik-<date>.tar.partial` in the
folder and renames it to `tik-<date>.tar` (readable only by root) when it is complete; a failed run
leaves no `.tar` behind and prints `backup FAILED`. Only the database dump is staged inside the
container, so the server never needs room for two copies of the originals. It deletes its own files
older than 14 days (`KEEP_DAYS=30 ...` to change). It runs with `sudo` because it reads
`/etc/tik/backup.env` (section 9.4), which only root can read.

**Space.** Each backup is a full copy of every original plus the database. Fourteen of them on the
same disk need about fourteen times the size of the originals. Watch `/api/ready` (its `disk` part)
and the size of `/srv/tik-backups`; lower `KEEP_DAYS` before the disk fills.

**Every night**: `deploy/bootstrap.sh` installs a systemd timer, `tik-backup.timer` (02:17 plus up
to 15 minutes, catching up after the server was off). It is switched on only once an off-server
destination is configured (section 9.4): `sudo systemctl enable --now tik-backup.timer`. Its runs
are in `journalctl -u tik-backup`; a failed run shows in `systemctl status tik-backup`.

**A backup on the same server is not enough.** Section 9.4 copies every backup to a second place.
These files contain client documents and personal data: protect them like the server itself, and
agree with the office how long they are kept.

### 9.2 Restore drill (do this once before real data, then every few months; weekly in a wet test)

A backup you have never restored is a hope, not a backup. The drill restores into a **new, empty**
database and folder next to the live ones and checks every hash; the live system is not touched.

The script does all of it and cleans up afterwards:

```bash
sudo /srv/tik/deploy/restore-drill.sh                                  # newest backup, FROM THE OFF-SERVER COPY
sudo /srv/tik/deploy/restore-drill.sh --local /srv/tik-backups/tik-20260101T021700Z.tar
```

It ends with `RESTORE DRILL PASSED` and records the result for `deploy/backup-status.sh`. By hand,
the same steps are:

```bash
B=tik-20260101T021700Z.tar            # the backup file to test, in /srv/tik-backups
tik exec db sh -c 'createdb -U "$POSTGRES_USER" tik_restore_drill'
sudo cat "/srv/tik-backups/$B" | tik run --rm --no-deps -T app sh -c \
    'cat > /backups/drill.tar && python /app/scripts/backup.py restore /backups/drill.tar --database-url "postgresql+psycopg://$POSTGRES_USER:$POSTGRES_PASSWORD@db:5432/tik_restore_drill" --data-dir /backups/restore-drill; status=$?; rm -f /backups/drill.tar; exit $status'
```

(The single quotes matter: the database password is filled in inside the container, so it never
appears on the server's command line. The backup file is readable only by its owner on the server,
so it is streamed into the container's `backups` volume for the drill and removed afterwards; the
original in `/srv/tik-backups` is only read. For a moment the volume needs room for one more copy.) It ends with `restore verified: database + N original files`. Compare N with the number
of documents you expect. Then clean up:

```bash
tik exec db sh -c 'dropdb -U "$POSTGRES_USER" tik_restore_drill'
tik exec app rm -rf /backups/restore-drill
```

CI runs these commands, and the script, against the real stack on every push (job `staging-stack`).

Write down the date and result of each drill.

### 9.3 Real restore (the server or its data was lost)

On a new server, follow sections 3.1 to 3.3 with the **same** `.env.staging` (from the password
manager). When the old server is gone, fetch the newest backup from the off-server copy first (section
9.4): with `ssh`, `scp USER@HOST:/srv/tik-copies/tik-....tar /srv/tik-backups/`; with rclone,
`sudo rclone --config /etc/tik/rclone.conf copy REMOTE:folder/tik-....tar /srv/tik-backups/`. Then,
instead of `tik up -d`:

```bash
tik up -d db                                   # only the database: empty, freshly created
sudo cat /srv/tik-backups/tik-20260101T021700Z.tar | tik run --rm --no-deps -T app sh -c \
    'cat > /backups/restore.tar && python /app/scripts/backup.py restore /backups/restore.tar --data-dir /data; status=$?; rm -f /backups/restore.tar; exit $status'
tik up -d                                       # now the rest
```

The restore refuses to run if the database already contains tables or the `objects` volume already
contains files, so it cannot overwrite a live system by accident.

The old SQLite tool `scripts/backup_test.py` is only for the local developer build.

### 9.4 Off-server copies of every backup

The settings live in `/etc/tik/backup.env` on the server only (root, mode 600; created by
`deploy/bootstrap.sh` from `deploy/backup.env.example`, never overwritten). They are not in
`.env.staging`: the application containers never see where backups go or the credentials to get
there. One setting chooses the destination:

| `TIK_BACKUP_COPY_TO` | Destination | Credentials (server only) |
| --- | --- | --- |
| `ssh:USER@HOST:/absolute/folder` | Another machine you control | A key for backups only (`TIK_BACKUP_SSH_KEY`, default `/etc/tik/backup_ssh_key`) and the host's key in `TIK_BACKUP_SSH_KNOWN_HOSTS` (strict checking; record it after comparing the fingerprint). The file is streamed over SSH; no SFTP needed. |
| `rclone:REMOTE:folder` | A cloud bucket (S3, B2, ...) through rclone | `/etc/tik/rclone.conf` (`sudo rclone config --config /etc/tik/rclone.conf`). Use an rclone **crypt** remote so the provider stores only encrypted files. |
| `dir:/absolute/folder` | A separately mounted disk | None. Not a folder on the same disk: it would not survive losing that disk. |

After every backup, `backup-staging.sh` copies the file and compares the SHA-256 at the destination
with the local one (for rclone remotes without stored SHA-256, by reading the copy back). Then:

- success: `off-server copy verified: ...`, recorded as the last copy;
- failure: `OFF-SERVER COPY FAILED ...` on the error output, exit status **2**, the systemd unit
  fails, and the failure is recorded. The local backup stays valid.

`sudo /srv/tik/deploy/backup-status.sh` summarises: last backup, last copy, last copy failure, last
restore drill; `NEEDS ATTENTION` (exit 1) when there was no backup or no copy in 30 hours, the last
copy failed, no destination is configured, or the last drill failed. The same check runs at every
SSH login (`/etc/update-motd.d/90-tik-backup`), so a missing copy is seen the next time anyone logs
in. Point an uptime monitor or a cron mail at it if you want an alert by itself.

Set it up once:

```bash
sudo nano /etc/tik/backup.env                                   # TIK_BACKUP_COPY_TO=...
sudo /srv/tik/deploy/backup-staging.sh --check-destination      # writes and verifies a 4 KB test file
sudo /srv/tik/deploy/backup-staging.sh /srv/tik-backups         # first real copy
sudo /srv/tik/deploy/restore-drill.sh                           # restore FROM THE COPY
sudo systemctl enable --now tik-backup.timer
```

The scripts never delete anything at the destination. Set its retention there (for example a
bucket lifecycle rule, or a cleanup job on the other machine), and give the backup key or bucket
credentials no more rights than writing and reading that one folder where the destination allows it.

CI exercises the folder and rclone destinations, a restore drill from each copy, an unreachable SSH
destination (exit 2, `NEEDS ATTENTION`, the login message) and the systemd unit, against the real
stack. The SSH path was run against a real `sshd` on the build machine (same host), not against a
second machine.

## 10. Updates and rollback

Before every update, take a backup (9.1). Then:

```bash
cd /srv/tik
git fetch --tags
git checkout <new release tag>
# Build under a dated name so the previous image stays available for a rollback:
TIK_IMAGE=tik:2026-02-01 tik build
# Put the same name into .env.staging:  TIK_IMAGE=tik:2026-02-01
tik up -d                 # app migrates the database, then serves; worker restarts after it
curl -fsS https://tik-staging.example.invalid/api/ready
```

**Rollback.** Database migrations only move forward. If the new version has not changed the database
(see its release notes), going back is: set `TIK_IMAGE` to the previous name, `git checkout` the
previous tag, `tik up -d`. If it has migrated the database, the old version may not work with the new
tables: restore the backup you took just before the update (9.3) and run the old image. Anything
received after that backup would have to be added again, which is why updates are best done outside
office hours.

Base images (Python, PostgreSQL, Caddy, ClamAV) receive security fixes. Rebuild and restart
regularly (`tik build --pull && tik pull db caddy && tik up -d`; add `clamav` with `--profile clamav`), at least monthly, after a backup.

## 11. Logs, and what must never be in them

```bash
tik logs --tail 200            # all services
tik logs -f app worker         # follow the application
tik logs caddy                 # web requests (JSON)
```

Logs rotate automatically (5 files of 20 MB per container). Check `/api/ready` and `df -h` weekly
as well: the data volume, the database and `/srv/tik-backups` grow with every document.

Never put any of the following into a log, a support ticket, a chat or a screenshot, and if you see
one in a log, treat it as a security incident (rotate the secret, tell the office):

- document contents or page text, and client ID numbers attached to names;
- passwords, `TIK_SECRET_KEY`, `POSTGRES_PASSWORD`, the IMAP/SMTP passwords;
- `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, the verify token, `ANTHROPIC_API_KEY`;
- sign-in codes, session cookies, `Authorization` headers.

What the stack does about it: the app's own access log is off; Caddy's log removes the WhatsApp
verify token and challenge from addresses and drops the signature header, and Caddy redacts cookies
and authorization headers by default; the application is written not to log secrets or document
text. An unexpected error reaches the user as a Hebrew message with a short request id, and the log
gets one line, `Request <id> failed (<ExceptionType>)`, without a traceback or values; database
errors are created without bound values (`hide_parameters`). PostgreSQL's own error text can quote a
row, so outside the test environment tracebacks are not written at all. Do not turn on debug logging
on a system with real documents. When sharing a log excerpt,
read it first.

## 12. Managed platforms instead of your own server

The stack above is the tested-in-design path. Other hosting can work if it gives you the same three
things: a **long-running container**, a **persistent disk** for `/data`, and **PostgreSQL**.

- **A single-container platform with a volume** (any service that runs a Docker image continuously
  with a persistent disk): run the `staging` image with `TIK_WORKERS=1` (background work in the web
  process, no separate worker), mount the persistent disk at `/data`, run exactly **one** instance,
  let the platform terminate HTTPS, and set `FORWARDED_ALLOW_IPS` to the platform's proxy addresses
  (ask the platform). Make sure the platform cannot run two copies at once during deploys; two copies
  would both migrate and both process jobs.
- **Managed PostgreSQL, for example Supabase**: put its connection string in `DATABASE_URL` as
  `postgresql+psycopg://USER:PASSWORD@HOST:5432/DB?sslmode=require`. Use the **direct connection or
  the session-mode pooler** (port 5432), not the transaction-mode pooler, which does not suit
  migrations and long transactions. Choose the data region deliberately, and check the provider's
  data-processing terms with the office: the database holds client personal and financial data.
  Use the provider's backups **and** `scripts/backup.py`, because the provider does not back up the
  original files in `/data`.
- **Serverless platforms such as Vercel do not fit.** They run code only for the duration of a
  request, with no process that keeps running between requests and no persistent local disk.
  Tik needs a worker that keeps running (reading documents, polling the mailbox, retrying WhatsApp
  downloads), stores originals on a local volume, runs OCR binaries for many seconds per document,
  and accepts uploads of 20 MB and more, above typical serverless request-body limits. Moving it
  there would mean redesigning storage and background work, not configuration.

## 13. Security checklist before real client documents

Tick every line, and keep the list with the date and your name.

- [ ] The office owner has approved, in writing, which channels and which documents go into staging.
- [ ] `TIK_SECRET_KEY` and `POSTGRES_PASSWORD` are freshly generated and stored only in
      `.env.staging` (mode 600) and the office password manager. `git status` in `/srv/tik` is clean.
- [ ] `https://` works with a valid certificate; `http://` redirects to it.
- [ ] `/api/test/staff-login`, `/docs` and `/openapi.json` return 404/405 (section 3.6).
- [ ] The sign-in page shows no test buttons and no codes; the slim "סביבת ניסיון" strip is shown.
- [ ] Every staff member has their own account; no shared accounts; the bootstrap password is gone
      from `.env.staging`. `TIK_REQUIRE_MFA=1` once everyone has an authenticator app.
- [ ] `/api/ready` returns 200, including the `disk` check, and is watched by an uptime monitor.
- [ ] The office has decided whether the site is restricted to office addresses or a trial password
      during the trial (section 3.7), and that decision is applied.
- [ ] The server firewall allows only 22 (administrators), 80 and 443. SSH uses keys, not passwords.
      Automatic security updates are on for the operating system.
- [ ] Nightly backups run, are copied off the server encrypted, and one restore drill (9.2) passed.
- [ ] Virus scanning (section 8) is on, or the office has decided in writing to go without it.
- [ ] `TIK_EXTERNAL_EXTRACTOR=none`, unless the provider approval in section 7 exists in writing.
- [ ] WhatsApp, if connected, uses a separate test number; the app secret is set.
- [ ] Someone is named to read the certificate e-mails and to check the logs weekly.
- [ ] The office knows that the Liram part is a simulator and that every filed document still needs a
      person's approval.

## 14. What was verified when this package was written, and what was not

This deployment package was written, and the release integrated, in a build environment **without a Docker daemon** and without
internet access to most hosts. Be precise about what that means:

| Item | Status |
| --- | --- |
| Full test suite on SQLite | **Verified** (`pytest`). |
| Full test suite on a real PostgreSQL (one fresh database per test) | **Verified** with PostgreSQL **16.2** from the `pgserver` wheel (`TIK_TEST_POSTGRES=1`) locally, and with **PostgreSQL 17** in CI (job "Python tests (PostgreSQL 17)", run 46328935088 on `660588a`: 1049 passed, 3 skipped). |
| `scripts/backup.py` backup + restore, hash checks, refusal to overwrite, tamper detection, streamed backup (`backup -`) | **Verified** against PostgreSQL 16 locally and 17 in CI (`tests/test_backup_postgres.py`, `tests/test_integration_round2.py`). `deploy/backup-staging.sh` and the restore drill of §9.2 ran inside the stack in CI run 46328935088 (backup verified, restored into a fresh database). |
| `/api/ready` free-space check, per-address lockout, one HSTS value | **Verified** in the tests (`test_integration_round2.py`, `test_auth_login.py`). |
| `app/malware.py` protocol handling (clean, infected, unreachable, size limit, timeout) | **Verified** against a fake clamd in the tests. **Not verified** against a real ClamAV. |
| `compose.staging.yaml` and `compose.yaml` syntax and variable substitution | **Verified** with `docker compose config` and a throwaway env file. |
| `deploy/*.sh` | **Verified** with `sh -n`/`bash -n` and `shellcheck` 0.11.0; the entrypoint's refusal of an unset `TIK_ENV` was run. `deploy/backup-staging.sh` and `deploy/bootstrap.sh` (except Docker install and firewall) run in CI job `staging-stack`. |
| Building the image, starting the whole stack (PostgreSQL 17, app, worker, Caddy) | **Verified in CI.** The image first built in run 46323999082 (`d1a30c3`). Run 46328935088 (`660588a`) passed all five jobs: on GitHub's `ubuntu-24.04` runner the job "Staging stack end to end (Docker Compose)" built the `staging` image, ran `deploy/bootstrap.sh --skip-firewall --no-update`, and brought PostgreSQL 17.12, app, worker and Caddy up healthy; the smoke test, an automatic filing, OCR of a scan inside the container, the 404 checks, the backup, the restore drill, the trial restrictions, a second bootstrap run and a restart all passed. Runs 46334697593 (push) and 46334701523 (pull request) are green on `e8695bd`. The workflow runs on every push and pull request; read the run for the commit you deploy. Not run on the build machine (no Docker daemon). |
| Caddy configuration, headers, redirect, the trial restriction examples | **CI job `staging-stack`** (Caddy's own local certificate for `tik.localhost`). **A public Let's Encrypt certificate is only proven on the real server**, the first time it starts with a real name. Log filtering is not checked by CI. |
| Migrations (`app.manage migrate`), `create-admin`, `app.worker` and its health check, `/api/ready`, `TIK_ENV=staging` behaviour, `scripts/backup.py` round trip | **Executed inside the image** in CI run 46328935088 (migrations to head, an admin created through the CLI, worker and readiness healthy, backup and restore), and earlier outside containers in the staging rehearsals against PostgreSQL 16.2 ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §4, §9). |
| Read-only container filesystem, dropped capabilities, private networks in practice | **CI job `staging-stack`** runs the stack with them (OCR and analysis in the worker included). The firewall part of `deploy/bootstrap.sh` and Docker's installation are skipped on the runner (Docker is preinstalled there) and are first run on the real server. |
| Real mailbox, real WhatsApp number, real Claude API | **Not executed**, by design. |
| Copying backups off the server | **Not provided**: the script keeps them on the same host; copying them elsewhere, encrypted, is the operator's job (section 9.1). |
| A managed platform or Supabase | **Not executed**; section 12 is guidance. |

The first real deployment is therefore also the first full test of this recipe: do it with synthetic
documents first, run through section 3.6, a restore drill and the checklist, and only then let real
client documents in.
