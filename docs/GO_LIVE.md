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
- [ ] **An Anthropic API key created only for this trial** (in the Anthropic console, a new key with
      a name such as "tik-trial"), kept in a password manager, not in a chat or an e-mail. A key of
      its own can be revoked after the session without touching anything else. The owner pastes it
      on the server himself (step 3 or 5); nobody else needs to see it.
- [ ] **An e-mail address** for certificate notices.
- [ ] On your laptop: the samples from `fixtures/he/` (download the repository from GitHub as a ZIP,
      branch `main`, or `git clone`).
- [ ] **The exact commit to deploy** (a hash such as `0cfd251`, from the latest commit of `main`
      on GitHub), written down. The CI run for that commit (under the repository's "Actions" tab) is green in all five jobs, including
      **"Staging stack end to end"**. The workflow runs on every push. If it is red, or there is no
      run for that commit yet, stop: the image may not build. (For reference: the first green run
      with the container stack was 46328935088; run 46334697593 is green on `e8695bd` and run
      46338659100 on `98cbc90`.)

## The checklist

1. **Connect to the server** (1 min)

   ```bash
   ssh YOUR-USER@tik.example.co.il
   ```

2. **Get the code** (1 min)

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   sudo git clone --branch main https://github.com/danieltinker/amos.git /srv/tik
   ```

3. **Run the bootstrap** (10–20 min, most of it the first image build)

   ```bash
   sudo bash /srv/tik/deploy/bootstrap.sh --ref main --commit COMMIT-HASH-YOU-WROTE-DOWN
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
   missing (key, model, approval, channels). `FAIL` (exit 1) says what went wrong; when the API
   refused the call it also prints a line **`API said: …`**. Copy that line and the `FAIL` line to
   the developer: they carry no document text, and a key would be shown as `[key]` (glance at the
   line before you send it). A 404 means the model name is wrong (`TIK_CLAUDE_MODEL`). A timeout on
   the very first run can happen (the reply format is prepared on the API's side): run it once
   more. The system still works without Claude: documents are then read on the server only.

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

    **For this walkthrough, switch the judge's enforcement off.** The demo clients' ID numbers are
    invented and fail the Israeli check digit on purpose, and `make_env.py` writes the wet-test
    setting `TIK_JUDGE_ENFORCE=yes`. With it, every demo sample waits in "מחכים לך" with
    **"מספר הזהות במסמך לא עובר את ספרת הביקורת"** instead of filing itself (correct behaviour, but
    not what the walkthrough below shows). So, for the first trial with test documents only:

    ```bash
    sudo sed -i 's/^TIK_JUDGE_ENFORCE=yes$/TIK_JUDGE_ENFORCE=no/' /srv/tik/.env.staging
    tik up -d
    ```

    Set it back to `yes` before any real document (wet test, W2). CI checks both: with `no` a demo
    sample files itself, with `yes` it is held with exactly that reason.

12. **Rehearsal, before the client arrives** (2 min). Sign in as a staff user, open
    **הוספת מסמכים**, choose **נמסרו במשרד** and drop `fixtures/he/arnona-noam-2025.pdf` (it is not
    used in the walkthrough). Within about a minute it should **file itself** to Noam's case: that
    shows the server and Claude agree on a clean sample. If instead it waits in "מחכים לך" with
    **"הקריאה הנוספת לא התאימה לקריאה בשרת"**, expect the same in steps 1 and 2 of the walkthrough:
    each then needs one click to file, with no typing. "העיבוד נכשל" or a red card under
    הגדרות וכלים → חיבורים means something is wrong: look at "During the session" below. The
    verifier checked that steps 1 to 3 still behave as written after this file.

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
   document on that line, or add a second line). This depends on step 2 having been filed. If step 2
   waited (see below) and is still unfiled, the line is free, so the scan is offered that line
   instead of saying it is taken. To see step 3 as described, file step 2 first with one click,
   then drop the scan.
4. `106-unknown-person-2025.pdf`: an ID that matches no client. The suggestion is "new client"; it
   stays "new client" even when, with the reader on, the explanation above it mentions that the
   additional reading did not match.
5. `867-joint-maya-noam-2025.pdf`: two known IDs; the system does not file it and asks which client.
   With the Claude reader on, the one-click suggestion may already be filled in with the client the
   additional reading named, marked "נמצא בקריאה הנוספת ולא נמצא בשרת עצמו". That is only a
   suggestion: the clerk still chooses.
6. `irrelevant-flyer.pdf`: not a tax document, so the system does not recognise it (with the reader
   on it may show reasons marked as coming from the additional reading); mark it "לא רלוונטי" (it
   can be undone).
7. Show the client page (לקוחות → מאיה לוי): what was received, what is still missing.
8. Then **the office's own test files**, one at a time, and talk through what the system understood.
   For those, the office first creates the test client (לקוחות → new client) with the ID number
   that appears in the file.

**What the Claude reader changes on screen.** Whether a document files itself is decided by the
server's own reading only; Claude's reading can add to what staff see, or stop a filing, but never
file anything by itself. In practice:
- a suggestion can carry a reason saying a value **"נמצא בקריאה הנוספת ולא נמצא בשרת עצמו"** (found
  in the additional reading, not by the server itself). Such a suggestion is always marked low
  confidence, and Claude's client is put into it only when nobody chose another client (at upload,
  through the portal, or as the sender) and the server's reading names no one else; otherwise the
  suggestion stays as it would be without Claude, with one extra reason. Look at the document and
  decide;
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
as "יש תקלה", and the bootstrap checks on the server itself. A fifth pass compared 1,808 runs of the
same 30 samples with the reader off and on: no document filed with the reader on that did not file
with it off, and none filed elsewhere. It found that an honest "I don't know what this is" reply
made the flyer in step 6 show "העיבוד נכשל", and that Claude's client could override a person's
choice in a pre-filled suggestion; both are fixed (a reply can no longer leave a document worse off
than the server's own reading), and the verifier's re-check confirmed it in 1,748 more runs with
these trial settings. A last check on the final code confirmed the remaining fix and that the
self-test's error text stays on your terminal. The small issues still open from these passes (the
wording of two notes on screen, and how the self-test's `API said:` line is cleaned) are listed in
[NEXT_STEPS.md](NEXT_STEPS.md).

What still stands in the way of real documents ([NEXT_STEPS.md](NEXT_STEPS.md) §2):

- software: an independent check of the changes no verifier has confirmed yet (the last fix round
  and UI touches, and the bootstrap and readiness changes), a green CI run on the commit you deploy, a
  small note after filing (an ID that only Claude found shows as "no ID found"), and one server-side
  rule (a completion request on a document filed under an identity override is warned about in the
  screen but not yet blocked by the server);
- owner decisions and tests: a real mailbox test, a Meta WhatsApp test number, outgoing mail for
  codes if the portal is wanted, this server build with a real backup-and-restore drill, the first
  `check-reader` PASS with the real key, the accountant's review on authorised real samples, the
  portal visibility policy, a trial with all four staff on their own devices, the written privacy
  decision about the external reader for real documents, `TIK_EXTERNAL_ALLOW_UNCLASSIFIED` set back
  to `no`, and the rest of the checklist in [DEPLOYMENT.md](DEPLOYMENT.md) §13.

Until all of that is done and written down, staging holds test documents only.

## Wet test with real documents

This part is for the owner at the keyboard, for the first test with **real documents and the
Claude reader on**, on a server he runs himself. Everything above (the first trial with test
documents) still applies and comes first. The previous section lists the gates the independent
verifier set before real documents; running this wet test before all of them are closed is the
owner's decision, and the steps below are what must be true before the first real document.

### W1. Before the first real document

- [ ] **A written approval from the office** (an e-mail or a signed note is enough), kept by you,
      that says: which documents and which clients may go into the test; that documents may be sent
      to Anthropic's API under its data-handling terms (in the `verify` mode below, **every**
      document of the allowed channels that the server recognised, except ID cards, is sent); who on the office side may use the system; for how long; and that you
      will delete everything at the end (W6). Without it, do not put a real document in.
- [ ] The office keeps its own copy of every document it puts in. This system is a test, not where
      the originals live.
- [ ] **Access is restricted** to the office: the address list or the shared trial password of
      [DEPLOYMENT.md](DEPLOYMENT.md) §3.7. Recommended for the whole wet test.
- [ ] **Off-server backups are working**, including one restore drill from the copy (W4).
- [ ] The API key is the one created for this test only (it can be revoked at the end).

### W2. Reader settings for the wet test (2 min)

In `/srv/tik/.env.staging` (`sudo nano /srv/tik/.env.staging`), check these lines, then `tik up -d`
and `tik exec app python -m app.manage check-reader` (it must end with PASS):

```
TIK_EXTERNAL_EXTRACTOR=claude
TIK_EXTERNAL_MODE=verify
TIK_EXTERNAL_ALLOW_UNCLASSIFIED=no
TIK_JUDGE_ENFORCE=yes
TIK_PROVIDER_PRIVACY_APPROVED=yes
ANTHROPIC_API_KEY=<the key for this test>
```

- `verify` (the default since the sixth verification): every document is read on the server first,
  and every one the gate allows is then also read by Claude as a second opinion. Filing is still
  decided by the server's own reading; Claude's answer can only stop a filing (the document then
  waits for staff with "הקריאה הנוספת לא התאימה לקריאה בשרת"), never cause one.
  **Why not `fallback`:** in `fallback` Claude is asked only when the server's reading looks
  insufficient. The independent verifier built documents the server misreads *confidently* (a
  pension report whose text names form 106; a non-client's 106 that prints a client's ID as the
  spouse): they looked sufficient, so in `fallback` they would have filed with no second look. The
  checks were tightened for those two patterns, but real documents will have patterns nobody has
  seen yet. So the wet test starts in `verify`, and every run row records whether `fallback` would
  have asked (`local.sufficient`). Switch to `fallback` only on that evidence (W5, "when can
  fallback be switched on").
- **When Claude is not available** (a timeout, the service overloaded or down, a rejected or
  exhausted key, the reader paused, an answer that could not be used): with `verify` and
  enforcement on, a document that would have filed itself **does not**. It waits in **מחכים לך**
  with the sentence "הקריאה הנוספת לא הייתה זמינה הפעם, ולכן המסמך לא שויך מעצמו; כדאי לבדוק את
  ההצעה ולשייך." The server's own suggestion is still there, one click away; staff check the
  document against the original and file it. Nothing is lost and nothing files without the
  second reading. If many documents wait with this sentence, check `check-reader` and the
  key's balance in the Anthropic console.
- Updating a 0.2.0 server that had the reader on: 0.2.0 sent every allowed document; with
  `TIK_EXTERNAL_MODE` unset, 0.3 does the same (`verify`). Setting `fallback` is a deliberate
  choice, never a default.
- `TIK_EXTERNAL_ALLOW_UNCLASSIFIED=no`: a document the server could not recognise at all (it could be
  an ID card photo) is **not** sent; staff handle it by hand.
- **WhatsApp is not part of this wet test.** WhatsApp is not connected (no Meta account, no
  webhook), and with these settings (`TIK_EXTERNAL_CHANNELS=paper,email,portal`) a WhatsApp
  document is never sent for a second reading: if one were added by hand as "בוואטסאפ", a 106, an
  867 or an ID card would wait for staff (restricted kinds), but any other kind from an authorised
  contact (for example a pension or reserve-duty certificate) would file on the server's reading
  and the judge alone, with no second look. Do not add WhatsApp documents during the wet test; if
  the office wants to, add those kinds to `TIK_WHATSAPP_RESTRICTED_KINDS` first.
- ID cards are never sent, and WhatsApp restrictions are unchanged. Automatic filing is still
  decided by the server's own reading only; Claude's answer can only fill in what staff see or stop
  a filing.
- `TIK_JUDGE_ENFORCE=yes`: when one of the server's own checks fails (an ID number that fails the
  check digit, an implausible year, a second client's ID on a one-person form, the same file twice,
  another issuer than the line's), a document that would have filed itself waits for staff instead.
  The judge can only hold; it never files.
- These are exactly the `#trial` lines `scripts/make_env.py` writes.
- Leave `TIK_EXTERNAL_CHANNELS` as `make_env.py` set it unless the office decided otherwise.

### W3a. Start from the office's client list, not the demo clients (15 min)

The `fixtures/he/` samples and the demo clients (`seed-demo`) belong to the first-trial path with
enforcement off. On the wet-test server, with `TIK_JUDGE_ENFORCE=yes`, every demo sample waits with
"מספר הזהות במסמך לא עובר את ספרת הביקורת", because the demo ID numbers are invented. So:

1. Do **not** run `seed-demo` on the wet-test server (if you did for a rehearsal, start the wet test
   on a fresh server or ask for help removing the demo clients; they are marked "דוגמה").
2. Import the office's real client list: הגדרות וכלים → **ייבוא רשימת לקוחות**. The import shows a
   preview first and never deletes a client that is missing from the file. A row whose ID number
   fails the check digit is flagged ("כנראה יש בו טעות הקלדה"): fix it in the office's list and
   import again.
3. Open the tax year's case for each client taking part (לקוחות → the client → שנה חדשה), then add
   the first real documents.

### W3. Staff users and the link (10 min)

1. Sign in as the administrator, open הגדרות וכלים → משתמשי המשרד, and create **one account per
   person** (no shared accounts). Each person must change the first password at the first sign-in.
2. Send each person **the link** (`https://tik.example.co.il`) and **their user name** in one
   message, and the first password **in a different channel** (for example by phone or in person).
   If you use the trial password (§3.7), give that the same way.
3. Recommended for real documents: once everyone has an authenticator app, set `TIK_REQUIRE_MFA=1`
   in `.env.staging` and `tik up -d`.
4. Tell them how to report a problem: the "דיווח על בעיה" button on every document and in the header.

### W4. Off-server backups and the restore drill from the copy (20 min, once)

Every night the server backs up the database and every document, and copies the file to a second
place you control. Settings live in `/etc/tik/backup.env` (on the server only; the application
never sees them). The simplest destination is another machine you own with SSH:

```bash
sudo ssh-keygen -t ed25519 -N "" -f /etc/tik/backup_ssh_key        # a key for backups only
sudo cat /etc/tik/backup_ssh_key.pub     # add this line to ~/.ssh/authorized_keys of USER on HOST
ssh-keyscan HOST | sudo tee /etc/tik/backup_known_hosts            # then compare the fingerprint
sudo nano /etc/tik/backup.env            # TIK_BACKUP_COPY_TO=ssh:USER@HOST:/srv/tik-copies
```

(A cloud bucket through rclone, or a separately mounted disk, work too: see the comments in
`/etc/tik/backup.env` and [DEPLOYMENT.md](DEPLOYMENT.md) §9.4.) Then:

```bash
sudo /srv/tik/deploy/backup-staging.sh --check-destination   # "destination OK"
sudo /srv/tik/deploy/backup-staging.sh /srv/tik-backups      # "off-server copy verified"
sudo /srv/tik/deploy/restore-drill.sh                        # "RESTORE DRILL PASSED"
sudo systemctl enable --now tik-backup.timer                 # every night from now on
sudo /srv/tik/deploy/backup-status.sh                        # "OK"
```

The drill fetches the newest backup **from the copy**, restores it into a scratch database next to
the live one, checks every hash, and cleans up; the live system is not touched. If a nightly copy
fails, the job fails, `backup-status.sh` says **NEEDS ATTENTION**, and every SSH login to the server
shows "Tik backups need attention". Repeat the drill every week of the test.

### W4a. What the office is told to watch (say it at the start, and once a week)

1. **Automatically filed forms whose employee or person is not the client.** Open every document
   in **לבדיקה ואישור** before approving it, and check that the person the form was issued *to*
   (the employee on a 106, the account holder on an 867, the insured person) is the client whose
   case it is in. The known gap: a form the client issued *as an employer* (for example a 106 for
   a caregiver), where the client's number appears without a readable label (in a table, alone
   on a later page, as a bare number), passes the server's own checks; only Claude's second
   reading stops it. When that reading is missing, the document now waits
   (`reader_unavailable`); when Claude does not report the number, it can still file. If you find
   one, move it out and press **דיווח על בעיה**.
2. **Stay in `verify`.** Do not switch `TIK_EXTERNAL_MODE` to `fallback` during the wet test,
   even to save tokens. The report (W5) shows per form kind when that could become safe; the
   decision is taken with the developers after the test, together with a code change that makes
   an unlabelled owner number count as "not sufficient".

### W5. During the test: the learning page, the report and the CSV

- The admin page **בקרה ולמידה** shows, in plain words:
  - how many documents came in, filed themselves, waited for a person, failed (and how many have no
    record yet: received before the update or still queued);
  - why documents waited (the most frequent reason first), what failed and at which stage;
  - what staff corrected, by form kind;
  - the check before filing: how many documents it held, and which checks did not pass;
  - the documents held because Claude was not available (`reader_unavailable`, under "why
    documents waited");
  - Claude: how often it was asked, how its calls ended, the tokens, and **per form kind, when the
    server's own reading was already enough: how many times Claude only confirmed it, how many
    times it found a difference, how many of the confirmed ones staff corrected anyway, and the
    tokens `fallback` would have saved**;
  - documents to look at (failed, held, corrected, Claude asked), each opening the document panel;
  - the CSV (codes and counts only, no document text) and the staff's "דיווח על בעיה" notes.
  See [MONITORING.md](MONITORING.md) for what each number means.
- **The learning report** (anonymised: counts, rates and codes; no names, ID numbers, issuers, file
  names or text) is made on the server and copied to your laptop:

  ```bash
  tik exec app python -m app.manage learning-report --out /backups/learning-report/
  tik cp app:/backups/learning-report ./learning-report
  sudo chown -R "$USER" learning-report
  # on your laptop:  scp -r YOUR-USER@tik.example.co.il:learning-report .
  ```

  Read it before you pass it on. Only the report and the CSV leave the server for the developers;
  never a document, a backup or a screenshot of a document. Per-kind counts below 3 are written as "<3" (one maternity certificate in a small office can point to one person); still read the report before you send it.

- **When can `fallback` be switched on for a kind?** The report's section "When can `fallback` be
  switched on for a kind" answers it from the run rows. For each form kind it counts the Claude
  calls made while the server's reading was already sufficient (calls `fallback` would not make):
  how many only confirmed the server's reading (the tokens a switch would save), how many caught a
  difference (filings `fallback` would have let through), and how many confirmed documents staff
  corrected anyway (both readings wrong). A kind is a **candidate** only with no caught difference,
  no such correction, and at least 30 checked calls; with 30 clean calls the miss rate is below
  10% (rule of three, about 95% confidence), with 100 below 3%. Today the mode is one setting for
  the whole reader. A candidate is evidence, not permission: switching also needs the code change
  that makes an unlabelled owner number "not sufficient" (verification 6, W17), because in
  `fallback` such a document is never read twice. Until then, stay in `verify` (W4a). A per-kind
  setting is future work. Calls that ended without an answer (`no answer`) are the documents that
  waited as `reader_unavailable`.

### W6. Ending the test and deleting the data (30 min)

Agree the date with the office in advance; do it on that date.

1. Take the last learning report and CSV (W5). Confirm with the office that it has its own copies of
   every document it put in.
2. Stop the nightly job: `sudo systemctl disable --now tik-backup.timer`.
3. Delete the system and all its data on the server (database, documents, internal backups,
   certificates): `tik down -v`. This cannot be undone.
4. Delete the backups on the server and at the destination:
   `sudo rm -rf /srv/tik-backups`, then on the destination its folder (for SSH:
   `ssh USER@HOST rm -rf /srv/tik-copies`; for rclone: `sudo rclone --config /etc/tik/rclone.conf purge REMOTE:folder`).
   Remove the backup key's line from `authorized_keys` on the destination.
5. Revoke the API key in the Anthropic console. Documents already sent to the API are covered by
   the provider's data-handling terms the office approved; nothing on this server can recall them.
6. Delete the secrets on the server: `sudo rm -f /srv/tik/.env.staging /etc/tik/backup.env
   /etc/tik/backup_ssh_key /etc/tik/backup_ssh_key.pub /etc/tik/rclone.conf`.
7. If the server was rented for the test only, delete it at the provider (that also wipes its disk).
8. Write to the office that the data was deleted, with the date.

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
