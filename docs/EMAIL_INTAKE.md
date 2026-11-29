# Email intake

Status in this release (v0.2): **implemented and tested against synthetic messages and a simulated
IMAP server. No real mailbox has been connected.** The connector ships switched off; it runs only
when the IMAP settings below are present.

Code: `app/connectors/email.py` (parsing, storage, polling, status) and `app/api/email.py` (the
saved-message upload). Tests: `tests/test_email_parse.py`, `tests/test_email_ingest.py`,
`tests/test_email_poll.py`. Samples: `fixtures/email/`.

## 1. What it does

Clients send tax documents by email. There are two ways those documents reach Tik, and both end in
the same intake pipeline as every other upload (`pipeline.ingest`, spec §6):

1. **By hand, now.** A staff member saves the message as a `.eml` file and adds it to Tik
   (`POST /api/intake/email-file`). Use this until the mailbox is connected, or for a message that
   reached someone's personal mailbox.
2. **Automatically, once connected.** The background worker checks one mailbox over IMAP every
   `TIK_IMAP_POLL_SECONDS` (default 60) and takes in new messages.

For each message Tik:

- reads the sender, subject, date and Message-ID, and keeps the first 500 characters of the text as
  a preview for staff (HTML is reduced to plain text);
- stores every attachment that **is** a PDF, JPEG or PNG. The type is decided by the file's
  content, not by its name or declared type: a PDF called `scan.docx` is accepted (and stored as
  `scan.docx.pdf`), a Word file called `form.pdf` is not;
- opens forwarded messages that carry the original as an attachment, up to three levels deep;
- skips everything else and says why, in Hebrew, so staff know what to ask the client for;
- quietly skips small images in the message body (signature logos, icons: under ~15 kB, or under
  300 px on a side) and digital-signature parts;
- passes each stored file to the normal processing: local reading, then automatic filing or a
  suggestion (spec §6.4).

Every attachment goes through the virus scanner first when one is configured (`TIK_CLAMAV_HOST`),
before any of Tik's parsers read it. If the configured scanner cannot be reached, the whole message
is kept for later: an IMAP message stays unread and is retried (this does not count toward the
three failures below), and a saved `.eml` upload answers `503 scanner_unavailable` so staff can
try again.

When the server has less free space than `TIK_MIN_FREE_MB`, nothing is stored either: a saved `.eml`
answers `507 storage_full` (not worth retrying until space is freed) and IMAP mail stays unread
(the `.eml` answer is tested in `tests/test_integration_round4.py::test_storage_full_is_not_retriable_and_says_who_frees_space`;
the IMAP behaviour is read from `app/connectors/email.py`, not tested).

It never sends email, never deletes or moves mail, never chooses a case itself, and never acts on
anything written in a message.

### What staff see

- **Inbox, "מחכים לך" / review tabs:** each stored attachment is a document with channel "מייל".
  Each document carries the sender, subject, date and text preview in its staff-only `meta`
  (shown in the document panel where the UI package displays it).
- **Inbox, problems list:** anything from email that needs a person:
  - a message with no usable attachment ("ההודעה לא כללה קובץ מצורף…", or a list of the files and
    what was wrong with each);
  - an unusable attachment beside documents that were stored (for example `notes.docx: קובץ Word:
    יש לבקש מהלקוח לשמור אותו כ־PDF ולשלוח שוב`);
  - a file that looked like a PDF but could not be stored (damaged, password-protected, active
    content);
  - a message larger than the limit, which stays in the mailbox and is not downloaded;
  - a message that failed three times in a row, which stays in the mailbox (unread).
  Signature logos are never listed.
- **Settings → connections, "מייל" card:** `manual_only` (not connected), `connected` (with the
  mailbox and folder), or `error` (with the last error in plain words). Counts, with the same meaning on the WhatsApp card: `today` and `week` (documents that
  arrived by email through any entry, manual `.eml` or connector, since Israel midnight and in the
  last 7 days), `pending` (email documents still waiting in "מחכים לך"), and `failed` (open,
  unacknowledged email problems of the last 14 days).
- Each problem carries a `reason` code (`email_no_attachments`, `email_nothing_usable`,
  `email_too_large`, `email_not_stored`, `attachment_refused`, `attachment_unsupported`) and a Hebrew
  `reason_text`. Once handled, staff acknowledge it (`POST /api/intake/{id}/acknowledge`) and it
  leaves the list and the counts; the office UI shows this as **טופל**. Problems also carry
  `retriable`: only `email_not_stored` is worth retrying.

Skip reasons (`skipped[].reason` in the upload response, and the problem detail):

| Code | Meaning, and what to do |
| --- | --- |
| `word_document`, `spreadsheet`, `office_legacy` | Word / Excel / old Office file: ask for a PDF |
| `archive` | zip / rar / 7z: extract and add the files by hand, or ask for them separately |
| `heic` | iPhone HEIC photo: convert to JPG or ask for a new photo as JPG |
| `image_unsupported` | GIF / TIFF / BMP / WEBP and similar: ask for PDF, JPG or PNG |
| `pdf_encrypted` | password-protected PDF: ask for a copy without a password |
| `corrupt_pdf`, `encrypted_pdf`, `active_content`, `too_many_pages`, `too_many_pixels`, `unsupported_type`, `empty` | the attachment looked like a PDF or image but the shared upload check (`storage.inspect`) refused it; the code names the cause, as for any upload |
| `invalid_file` | refused by that check without a more specific cause |
| `too_large` | a single attachment over `TIK_MAX_UPLOAD_MB` (default 20 MiB) |
| `empty`, `unsupported`, `unreadable` | nothing usable in that part |
| `nested_too_deep`, `too_many_parts` | a forward of a forward of a forward…, or more than 200 parts |
| `store_failed` | an unexpected error while saving; the other attachments were still stored |
| `malware` | the virus scanner (ClamAV, when configured) rejected the file, or could not scan it; shown as a problem with the scanner's Hebrew detail |
| `inline_image`, `signature` | logo / icon / signature part: skipped quietly, never a problem |

## 2. Recommended setup

Use a **dedicated mailbox for documents** (for example `docs@` the office's domain), not the main
office mailbox:

- the office forwards document emails to it, and/or gives that address to clients;
- Tik reads only that mailbox and only one folder (`INBOX` by default);
- personal and unrelated mail of the office never passes through Tik;
- the mailbox's own retention, backup and spam filtering stay with the mail provider.

Tik does not remove anything from the mailbox. With `TIK_IMAP_MARK_SEEN=1` (the default) it marks a
message as read once it is safely stored, so a person looking at the mailbox can tell what was taken
in. With `TIK_IMAP_MARK_SEEN=0` the folder is opened read-only and nothing is changed at all.

## 3. Connecting a mailbox

1. Create the dedicated mailbox at the mail provider and make sure IMAP access is allowed for it.
2. Create an app password for it (see the provider notes below). Do not use the mailbox's normal
   password, and never put either in the repository.
3. Set these environment variables for the worker (the web process reads them too, to show the
   status card). They are declared in `app/config.py`; the full settings table is in
   [RUNBOOK.md](RUNBOOK.md) §4:

   | Variable | Example | Default |
   | --- | --- | --- |
   | `TIK_IMAP_HOST` | `imap.gmail.com` | (empty: not connected) |
   | `TIK_IMAP_PORT` | `993` | `993` (IMAP over TLS; plain IMAP is not supported) |
   | `TIK_IMAP_USER` | `docs@office.example` | (empty) |
   | `TIK_IMAP_PASSWORD` | the app password | (empty) |
   | `TIK_IMAP_FOLDER` | `INBOX` | `INBOX` (Hebrew folder names work) |
   | `TIK_IMAP_POLL_SECONDS` | `60` | `60` (minimum 5) |
   | `TIK_IMAP_MARK_SEEN` | `1` | `1` |
   | `TIK_EMAIL_MAX_MB` | `25` | `25` MiB per message |

   The connector is active only when host, user and password are all set.
4. Restart the worker (`python -m app.worker`, or the app with `TIK_WORKERS=1`).
5. Open settings → connections. Within one poll interval the "מייל" card should show `connected`
   with a last-success time. Send a test message with a synthetic PDF from `fixtures/` to the
   mailbox and check that it appears in the inbox.

The first poll reads the whole folder, oldest first, 20 messages per poll. A mailbox that already
holds many messages is therefore taken in over several minutes; earlier messages are not skipped.

### Provider notes (checked on 29 November 2026)

- **Gmail / Google Workspace** — server `imap.gmail.com`, port 993 with SSL. App passwords can only be
  used with accounts that have 2-Step Verification turned on, and Google recommends "Sign in with
  Google" (OAuth) where an app offers it
  ([Google: Sign in with app passwords](https://support.google.com/accounts/answer/185833);
  [Google: IMAP settings](https://support.google.com/mail/answer/78892)). If the option to create an
  app password is missing, the account may have 2-Step Verification set up only with security keys,
  or (Workspace) the administrator may not allow it. Tik v0.2 does not implement OAuth, so it needs
  an app password.
- **Microsoft 365 / Exchange Online / Outlook.com work accounts** — Microsoft removed Basic
  authentication (username and password) for IMAP in Exchange Online; IMAP now needs OAuth 2.0
  (`AUTHENTICATE XOAUTH2`)
  ([Microsoft: Deprecation of Basic authentication in Exchange Online](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online);
  [Microsoft: Authenticate an IMAP connection using OAuth](https://learn.microsoft.com/en-us/exchange/client-developer/legacy-protocols/how-to-authenticate-an-imap-pop-smtp-application-by-using-oauth)).
  **This release does not implement OAuth, so it cannot connect to a Microsoft 365 mailbox.**
  Options: use a dedicated mailbox at a provider that allows app passwords and forward document
  mail to it, or keep adding saved messages by hand. OAuth for Microsoft 365 is a later work item
  (it needs an Entra app registration and token refresh).
- **Other providers** (Israeli hosting providers, Fastmail, Zoho and so on) — any server that offers
  IMAP over TLS on port 993 with a username and (app) password should work. None was tried.

### Saving a message as `.eml` (for the manual upload)

- **Outlook on the web, Outlook.com, new Outlook for Windows:** open the message, then More actions
  (…) → **Download**
  ([Microsoft: Save an Outlook message as a .eml file](https://support.microsoft.com/en-us/outlook/mail/save-an-outlook-message-as-a-eml-file-a-pdf-file-or-as-a-draft)).
  Microsoft notes the download can be EML or MSG; Tik needs EML.
- **Classic Outlook for Windows** saves messages as `.msg`, which Tik does not read. Tik answers such
  a file with a Hebrew message explaining the two alternatives: download the message from Outlook on
  the web / new Outlook as `.eml`, or save the attachments and add them directly under "add
  documents".
- **Gmail:** open the message, ⋮ (More) → "Download message" saves a `.eml` file. (Not checked
  against Google's help pages for this release.)

## 4. Limits

| Limit | Value | Where |
| --- | --- | --- |
| Message size | `TIK_EMAIL_MAX_MB`, 25 MiB | checked with `RFC822.SIZE` before download; manual upload answers 413 |
| Attachment size | `TIK_MAX_UPLOAD_MB`, 20 MiB | larger ones skipped as `too_large` |
| Supported types | PDF, JPEG, PNG (by content) | others skipped with a reason |
| PDF | ≤ 50 pages, not encrypted, no active content | the shared `storage.inspect` check |
| Forward depth | 3 attached messages deep | deeper: `nested_too_deep` |
| MIME parts | 200 per message; 20 nested multipart levels | beyond: `too_many_parts` / `nested_too_deep` |
| Body preview | 500 characters, text only | |
| Messages per poll | 20 | the rest on the next poll |
| Retry of a failing message | 3 attempts, then a visible problem | the message stays in the mailbox |
| Back-off after a failed poll | poll interval × 2ⁿ⁻¹, at most 1 hour | reset by the next success |
| Connection timeout | 30 s | |

Not supported in v0.2: OAuth (Microsoft 365, Google "Sign in with Google"), POP3, plain IMAP without
TLS, IMAP IDLE (push), several mailboxes or folders, `.msg` files, links to files in the body
(for example a shared-drive link), calendar invitations, and replying to the sender.

## 5. Privacy and trust

- **What is stored:** each supported attachment (the original bytes, unchanged, like any upload);
  for each document the normalised From address and, in `meta`, the subject, sender name, date,
  Message-ID and the first 500 characters of the text; one intake row per message and per
  attachment with its outcome. The full message, its other parts and its headers are **not** kept.
  Skipped files are not stored, only their names and the reason.
- **Who sees it:** staff only. `meta`, `sender`, `analysis` and `suggestion` are never sent to a
  client portal session.
- **Message text is a preview for staff and is never acted on.** Nothing in a subject or body is
  interpreted as an instruction, a client, a case or a year; HTML is reduced to text without loading
  images or running scripts; control and direction-override characters are removed.
- **The From address can be forged.** Tik treats it as a hint:
  - if it belongs to an active authorised contact, the document is matched only against the cases
    granted to that contact, and it is still filed automatically only when the document's own
    content identifies the owner (an ID number in the document), kind and year (spec §6.4);
  - a client's own email address, or an unknown address, never allows automatic filing from the
    connector: the document waits for staff with a suggestion;
  - automatic filing sets the requirement to `received` only; a person still reviews and approves.
- **Duplicates:** a message is taken in once (keyed by its Message-ID, or by a hash of the message
  when it has none); the same attachment arriving in several messages is one document.
- **Credentials:** the IMAP password is read from the environment only. It is never written to the
  database, logs, the API, the UI or error messages; errors are recorded as fixed Hebrew sentences
  plus, at most, an exception type name. Logs never contain message or document text.
- **Mail stays with the provider.** Tik does not delete, move or archive mail; retention of the
  mailbox itself is the office's and the provider's.

## 6. Troubleshooting

| What you see on the "מייל" card | Likely cause | What to do |
| --- | --- | --- |
| `manual_only` | `TIK_IMAP_HOST`, `TIK_IMAP_USER` or `TIK_IMAP_PASSWORD` not set for the process | set all three and restart |
| "שרת הדואר דחה את ההתחברות…" | wrong user or password; normal password used instead of an app password; Microsoft 365 (needs OAuth) | create a new app password; for Microsoft 365 see §3 |
| "כתובת שרת הדואר לא נמצאה…" | typo in `TIK_IMAP_HOST`, or no DNS from the server | check the host name |
| "שרת הדואר סירב לחיבור…" / "לא ענה בזמן" | wrong port, firewall blocks outgoing 993 | use 993; allow outbound TCP 993 |
| "החיבור המאובטח (TLS)… נכשל" | the server does not offer TLS on that port, or its certificate is invalid | use the provider's IMAPS host and port 993 |
| `התיקייה "…" לא נמצאה` | `TIK_IMAP_FOLDER` does not exist | use `INBOX` or the exact folder name |
| `connected` but nothing arrives | mail goes to another folder, or the worker is not running | check the folder; check `/api/ready` (worker heartbeat) |
| An oversize problem in the inbox | the message is over `TIK_EMAIL_MAX_MB` | open it in the mailbox, save the attachments, add them by hand |

After a failure the connector waits longer before each new attempt (up to an hour). Restarting the
worker does not clear the wait; it ends at the time stored in `connector_state` (`next_attempt_at`).
The worker log shows `Email poll failed (<ExceptionType>); next attempt in N s`.

## 7. Verified here / not verified here

Verified in this repository (Python 3.12, Linux, offline; SQLite and PostgreSQL via `pgserver`):

- parsing of the six synthetic samples and of hostile input: malformed MIME, garbage bytes, 300
  nested multiparts, forwards four deep, 220 parts, a 2 MiB attachment against a 1 MiB cap, a
  wrong declared content type, CR/LF and path separators and a right-to-left override in file
  names, encoded header injection, over-long Message-IDs;
- Hebrew subjects, sender names and file names (RFC 2047 and RFC 2231);
- idempotency per message (with and without Message-ID), the same attachment in two messages,
  a crash half-way through a message, an unexpected storage error in one attachment;
- sender resolution (authorised contact, inactive contact, a client's own address, unknown,
  unparseable);
- the end-to-end path into the pipeline: a manual `.eml` is filed like any office upload, a
  connector message from a client's own address only gets a suggestion, a forged contact address
  does not file another client's form;
- the upload endpoint: success, duplicate, `.msg` and non-email files (422 with instructions), size
  cap (413), CSRF (403), no session (401), a client session (403);
- IMAP polling against a simulated `imaplib.IMAP4_SSL`: TLS context and timeout passed, read-only
  select when not marking seen, `BODY.PEEK[]` only, size check before download, 20 per poll,
  UIDVALIDITY change, a connection lost mid-poll, a crash after storing but before saving progress,
  `\Seen` only after the documents are committed, a message that keeps failing, an oversize message,
  login failure, connection errors, a missing folder, back-off growth and cap, Hebrew folder names
  (modified UTF-7), the worker's poll interval, and that the password never reaches `last_error`,
  logs or the API.

Not verified here:

- **any real IMAP server** (Gmail, Workspace, Israeli hosting, others): real servers' responses
  can differ from the simulation (for example literal framing, `UIDVALIDITY` reporting, throttling);
- real mail produced by real clients (Outlook, Apple Mail, Android and iOS mail apps, scanners that
  email PDFs), including charset oddities beyond the tested ones;
- TLS certificate validation against a real server (the default `ssl` context is used);
- long-running behaviour: a large existing mailbox, days of polling, provider rate limits;
- a real ClamAV scanning attachments (the scanner was a fake or monkeypatched in the tests).

The `.eml` upload in the office UI was walked through in headless Chrome against the real backend
with `fixtures/email/several-with-unsupported.eml` ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md) §5).
