# Go-live morning: first trial with the client

One page for the person at the keyboard. Work through it top to bottom and tick each box. It assumes
a **Linux server (VPS) with Docker Compose**, the way `deploy/bootstrap.sh` sets it up. For
background and anything not covered here, see [DEPLOYMENT.md](DEPLOYMENT.md).

> **This session uses test documents only:** the synthetic Hebrew samples in `fixtures/he/` and files
> the office is free to use for testing. No real client documents go into the system today (see
> "What this trial proves" at the end).

Total time: about 45 minutes before the client arrives, then the session itself.

## Before you start (have these ready)

- [ ] **A server**: Ubuntu 24.04, at least **2 vCPU, 4 GB RAM, 40 GB SSD**, with a public IPv4
      address and SSH access as a user that can use `sudo`. Ports 80 and 443 must not be blocked by
      the provider's own firewall (check the provider's control panel).
- [ ] **A DNS name pointing at it**: an `A` record such as `tik.example.co.il` → the server's
      address, created at least 15 minutes earlier. Check from your laptop:
      `nslookup tik.example.co.il` shows the server's address. (No domain? See the appendix.)
- [ ] **The Anthropic API key**, in a password manager, not in a chat or an e-mail.
- [ ] **An e-mail address** for certificate notices.
- [ ] On your laptop: the samples from `fixtures/he/` (download the repository from GitHub as a ZIP,
      branch `deploy-readiness`, or `git clone`).
- [ ] The latest CI run of branch `deploy-readiness` is green, including the job
      **"Staging stack end to end"**. If it is red, stop: the image may not build.

## The checklist

1. **Connect to the server** (1 min)

   ```bash
   ssh YOUR-USER@tik.example.co.il
   ```

2. **Get the code** (1 min)

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   sudo git clone --branch deploy-readiness https://github.com/danieltinker/amos.git /srv/tik
   ```

3. **Run the bootstrap** (10–20 min, most of it the first image build)

   ```bash
   sudo bash /srv/tik/deploy/bootstrap.sh --ref deploy-readiness
   ```

   It installs Docker from Docker's repository (only if it is missing), opens only SSH, 80 and 443
   in the firewall, creates `/srv/tik/.env.staging` with fresh random passwords, and builds and
   starts the stack. It asks you:
   - the server name (`tik.example.co.il`) and the public address (press Enter for the suggestion);
   - the e-mail for certificate notices;
   - whether to turn on the Claude reader with the trial settings: answer **yes**;
   - whether the office has approved sending test documents to Anthropic: type **yes** only if that
     decision has been made (the owner's own key, test documents only); otherwise **no**, and
     nothing is sent until you change it;
   - whether to type the API key now: you can, it is not shown; or answer **no** and do step 5.

   At the end it checks three things, on the server itself (so the answer does not depend on whether
   the server can reach its own public address): **a.** the app is ready (database, schema, disk,
   worker); **b.** Caddy answers for your name; **c.** Caddy has a valid HTTPS certificate for it.
   Then it prints the next steps and one of three endings:
   - **"Done"**: all three are fine.
   - **"NOT DONE YET"** (exit status 3): the app and Caddy are fine, but the certificate has not
     arrived yet. Nothing is wrong with Tik. Check the two things it lists (the DNS record points at
     this server; ports 80 and 443 are open in the provider's own firewall), and **carry on with
     steps 4 to 6** meanwhile: Caddy keeps asking for the certificate by itself, and there is no
     need to run the script again. Before step 7, open `https://tik.example.co.il` on your laptop:
     when the padlock shows with no certificate warning, HTTPS works.
   - **"STOPPED"**: something else failed. It names the service that is not healthy and shows its
     last health check and log lines. Fix what it says and run the script again; that is safe.

   After "Done" or "NOT DONE YET", **log out and in again** so the `tik` shortcut exists. `tik ps`
   should list `db`, `app`, `worker` and `caddy` as running, with `db`, `app` and `worker`
   "(healthy)". With "Done", the padlock on your laptop is still the final proof that HTTPS works
   from outside.

4. **Create the first administrator** (1 min)

   ```bash
   tik exec app python -m app.manage create-admin --username YOUR.NAME --display-name "Your name"
   ```

   Type a password of at least 12 characters twice (not shown). Keep it in the password manager.

5. **Put in the API key and restart** (2 min; skip if you typed it in step 3)

   ```bash
   sudo nano /srv/tik/.env.staging
   ```

   Find the line `ANTHROPIC_API_KEY=` and paste the key right after the `=` (no spaces, no quotes).
   Check that `TIK_PROVIDER_PRIVACY_APPROVED=yes` if the approval exists. Save (Ctrl+O, Enter,
   Ctrl+X), then:

   ```bash
   tik up -d
   ```

6. **Run the reader self-test** (1 min)

   ```bash
   tik exec app python -m app.manage check-reader
   ```

   It must end with **PASS** (exit status 0). `NOT CONFIGURED` (exit 2) lists the settings still
   missing (key, model, approval, channels); `FAIL` (exit 1) says what went wrong with the call. The system still works without Claude: documents are then read on the server
   only.

7. **Sign in** (2 min): open `https://tik.example.co.il` in a browser (check the padlock), sign in as the administrator,
   and set up the authenticator app under "my account" if you want it.

8. **Optional quick check from your laptop** (1 min), if Python 3 is installed there:

   ```bash
   python3 scripts/smoke_staging.py --base-url https://tik.example.co.il --username YOUR.NAME
   ```

   It checks readiness, that the test and documentation addresses answer 404, and the sign-in. It
   ends with `SMOKE TEST PASSED`.

9. **Add the office's staff users** (5 min): הגדרות וכלים → משתמשי המשרד. One account per person,
   no shared accounts. Each person changes the first password at the first sign-in.

10. **Optional: let only the office in** (5 min). Decide with the owner; see
    [DEPLOYMENT.md](DEPLOYMENT.md) §3.7 (an address list or one shared trial password).

11. **Synthetic demo clients for the walkthrough** (1 min). The samples belong to three invented
    clients (מאיה לוי, נועם כהן, דנה רז, each marked "דוגמה"). Add them:

    ```bash
    tik exec app python -m app.manage seed-demo
    ```

## Ten-minute walkthrough with the client

On the office computer, signed in as a staff user. Use **הוספת מסמכים** (add documents), choose
"נמסרו במשרד" or "במייל", and drop the files from `fixtures/he/`:

1. `106-maya-2025-employer-a.pdf`: recognised as Maya's 2025 form 106 and **filed automatically** to
   her case. Open it: the reasons are shown ("למה?"), the status is "received", not "approved".
   Approve it after checking owner, year and pages.
   With the Claude reader on, each document takes a few seconds longer to finish being read, and
   "קוראים את המסמך…" for up to a minute on a scan is normal.
2. `provident-dana-2025.pdf`: Dana's provident statement, filed automatically.
3. `provident-dana-2025-scan.pdf`: a scan with no text layer, read by OCR on the server. Its line is
   already taken by step 2, so it waits in "מחכים לך" and the suggestion says so (replace the
   document on that line, or add a second line).
4. `106-unknown-person-2025.pdf`: an ID that matches no client. The suggestion is "new client".
5. `867-joint-maya-noam-2025.pdf`: two known IDs; the system asks which client, and does not guess.
   Nothing is filed. With the Claude reader on, the suggestion may already be filled in with the
   client the additional reading named; that is only a suggestion, and the clerk still chooses.
6. `irrelevant-flyer.pdf`: not a tax document; mark it "לא רלוונטי" (it can be undone).
7. Show the client page (לקוחות → מאיה לוי): what was received, what is still missing.
8. Then **the office's own test files**, one at a time, and talk through what the system understood.
   For those, the office first creates the test client (לקוחות → new client) with the ID number
   that appears in the file.

**What the Claude reader changes on screen.** Whether a document files itself is decided by the
server's own reading only; Claude's reading can add to what staff see, or stop a filing, but never
file anything by itself. In practice:
- a suggestion can carry a reason saying a value **"נמצא בקריאה הנוספת ולא נמצא בשרת עצמו"** (found
  in the additional reading, not by the server itself): look at the document and decide;
- a document that steps 1 or 2 describe as filing itself can instead wait in **"מחכים לך"** with
  **"הקריאה הנוספת לא התאימה לקריאה בשרת"** when Claude read a different form, year or ID number
  than the server did. Open it: the two values are shown in the reasons. Compare them with the
  document, and file it with one click.

With the Claude reader on, **every** document that arrives on an allowed channel (the ones listed in
`TIK_EXTERNAL_CHANNELS`: in the trial settings, staff uploads marked "paper" or "email", and the
portal) is also sent to Claude after the server has read it, not only the ones the server could not
read. The gate holds back a document the server recognised as an ID card, and WhatsApp files of a
restricted or unrecognised kind. The trial settings also set `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=yes`,
which sends documents the server could not classify at all; that includes an ID-card photo the
server failed to recognise, and is acceptable only because today's documents are test documents.
Set it to `no` before any real client document. The audit record of each document notes whether the
external reader was called, and הגדרות וכלים → חיבורים shows how many documents it read and the
token counts.

## During the session: what to watch

- **הגדרות וכלים → חיבורים** (connections): document reading, storage and the reader. Anything red
  says what to do.
- **The document-reading card shows "יש תקלה"** while the Claude reader is paused. It pauses for 30
  minutes after Anthropic rejects the key, refuses permission, or reports a billing problem (for
  example no credit left). Meanwhile documents are still read on the server and nothing is lost;
  they just get no additional reading. What to do: check the key line in `/srv/tik/.env.staging`
  and the balance in the Anthropic console, then `tik up -d` if you changed the file, and run
  `tik exec app python -m app.manage check-reader`. A **PASS** ends the pause at once; so does a
  different key, or the 30 minutes running out.
- On the server: `tik logs -f app worker` (Ctrl+C to stop watching). Errors show a type and a
  request id, never document text or passwords. `tik ps` should show all four running.
- A document stuck on "קוראים את המסמך…" for more than two minutes: check `tik logs worker`.

## Stopping and rolling back

- **Pause everything** (data is kept): `tik stop`. Start again: `tik up -d`.
- **Turn the Claude reader off** right away: in `.env.staging` set `TIK_EXTERNAL_EXTRACTOR=none`,
  then `tik up -d`.
- **Back to an earlier version**: take a backup first (below), then follow
  [DEPLOYMENT.md](DEPLOYMENT.md) §10.
- Never use `tik down -v`: `-v` deletes the database and the documents.

## After the session

- [ ] Write down the client's feedback and what confused the staff, the same day.
- [ ] If the API key was shown on a screen, shared or typed anywhere unusual: **rotate it** in the
      Anthropic console, put the new one in `.env.staging`, `tik up -d`, and run `check-reader` again.
- [ ] Take a backup and keep a copy off the server:

  ```bash
  sudo mkdir -p /srv/tik-backups
  sudo /srv/tik/deploy/backup-staging.sh /srv/tik-backups
  ```

- [ ] Decide whether the server stays up until the next session. If it does, set up the nightly
      backup ([DEPLOYMENT.md](DEPLOYMENT.md) §9.1) and an uptime check on `/api/ready`.

## What this trial proves, and what it does not

It proves that the system runs on a real server behind HTTPS, with real staff sign-in, the database
and the worker; that the office can add documents by hand and see what the system understood and
why; and that the Claude reader works with the owner's key under the gate.

It does **not** prove accuracy on real tax documents (the samples are invented), a real mailbox or
WhatsApp number (not connected today), the client portal (off without outgoing mail), or long-term
operation (backups off the server, updates, monitoring).

The independent verifier's third pass judged this release **fit for a protected staging trial
with test documents, not yet for real client documents.** Its fourth pass looked at the Claude
reader and this checklist. It found that, with the trial settings, a reply from Claude could make a
document file itself when the server's own reading would have held it (the joint 867 above, a year
or an employer only Claude saw), that the connections page did not show a paused reader, and that
the bootstrap's final check could fail on servers that cannot reach their own public address. All
of those are fixed: filing is now decided by the server's own reading alone, the paused reader shows
as "יש תקלה", and the bootstrap checks on the server itself.

What still stands in the way of real documents ([NEXT_STEPS.md](NEXT_STEPS.md) §2):

- software: an independent check of the changes no verifier has seen yet (the last fix round and UI
  touches, and the fixes after the fourth pass), a CI run on the final commit, and one server-side
  rule (a completion request on a document filed under an identity override is warned about in the
  screen but not yet blocked by the server);
- owner decisions and tests: a real mailbox test, a Meta WhatsApp test number, outgoing mail for
  codes if the portal is wanted, this server build with a real backup-and-restore drill, the first
  `check-reader` PASS with the real key, the accountant's review on authorised real samples, the
  portal visibility policy, a trial with all four staff on their own devices, the written privacy
  decision about the external reader for real documents, `TIK_EXTERNAL_ALLOW_UNCLASSIFIED` set back
  to `no`, and the rest of the checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §13.

Until all of that is done and written down, staging holds test documents only.

## Appendix: no domain name yet

**Recommended: get a real name.** Any domain the office owns (or a cheap new one) with one `A`
record is the dependable path: Caddy gets a normal certificate automatically and nothing else
changes.

**Fallback on the same server, no configuration change: a wildcard-DNS name from the server's IP.**
Public services such as [sslip.io](https://sslip.io) answer a name like `203-0-113-10.sslip.io` with
the address written in it (`203.0.113.10`). Use that name as `TIK_DOMAIN` (and
`https://203-0-113-10.sslip.io` as `TIK_PUBLIC_URL`) when `bootstrap.sh` asks; Caddy then obtains a
normal Let's Encrypt certificate for it, exactly as for a real name. Caveats:

- you depend on a third party's DNS service: if it is down, the name stops resolving;
- the name reveals the server's IP address, and anyone can construct it;
- the certificate authority limits certificates per registered domain (see Let's Encrypt's
  [rate limits](https://letsencrypt.org/docs/rate-limits/)); a busy shared name can hit them. If
  the certificate is refused, `tik logs caddy` says so; then use a real name or a tunnel;
- moving to a real name later means changing both settings and `tik up -d`; everyone signs in again.

(Let's Encrypt also issues certificates for bare IP addresses since January 2026, but only as
short-lived certificates with a separate profile; this stack was not set up or tested for that.)

**When a tunnel from another machine is better.** If the server cannot accept connections on ports
80 and 443 at all (for example it sits behind an office router or a provider without public
addresses), a tunnel service (Cloudflare Tunnel, Tailscale Funnel) can carry the traffic from the
internet to it instead. That changes the setup: the tunnel, not Caddy, faces the internet, Caddy's
automatic certificate no longer applies, and in some products the tunnel provider decrypts the
traffic on its way through. That has to be checked against the office's privacy decision. It also
means configuration this repository does not include or test. Use it only when opening ports is
impossible, and prefer a real name on a normal VPS.
