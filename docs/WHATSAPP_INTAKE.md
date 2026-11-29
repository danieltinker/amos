# WhatsApp Business intake

Written 29 November 2026 for Tik v0.2. This covers the connector to Meta's **WhatsApp Cloud API**:
`app/api/whatsapp.py` (the webhook) and `app/connectors/whatsapp.py` (media download and the
connections card). It ships **switched off**. Nothing here connects the office's WhatsApp number.

## 1. What it does

1. A client sends a PDF or a photo to the business number on WhatsApp.
2. Meta calls our webhook (`POST /api/whatsapp/webhook`). We check Meta's signature, write one
   row per message to the `intakes` table and answer `200` at once. Nothing is downloaded yet.
3. The background worker (the same loop that reads documents) picks up the row, asks Meta for a
   short-lived download link, downloads the file, checks it and stores the original.
4. From here the file goes through the same steps as a manual upload: it is read on our own
   server, the client and form are recognised, and it is either filed as **received, awaiting
   office review** or shown in the inbox with a one-click suggestion.

The connector **never**:

- sends a WhatsApp message (no automatic replies, no confirmations, no reminders);
- opens a link written in a message, or fetches any address other than Meta's Graph API and the
  allowed media hosts;
- chooses a case or files a document itself — filing is decided later from the document's own
  contents (spec §6.4);
- sends a document to an external reader. WhatsApp documents of a sensitive or unrecognised kind
  (by default 106, 867 and ID cards, setting `TIK_WHATSAPP_RESTRICTED_KINDS`) are marked
  **restricted**: they are never filed automatically and never leave the server.

## 2. What staff see

| Situation | Where | What it says |
| --- | --- | --- |
| A file from a known contact that matches one requirement | Case, "to review" | Received; awaiting office review |
| A 106, 867, ID or unrecognised file | Inbox, "מחכים לך", marked restricted | A suggestion; staff file it by hand |
| A file from an unknown number | Inbox, "מחכים לך" | A suggestion only; nothing is filed and no case is chosen |
| A text, voice note, video, sticker, location… | Inbox, problems list | e.g. "התקבלה הודעת טקסט בלי קובץ. קישורים בהודעות אינם נפתחים…" |
| A Word / Excel / other unsupported file | Inbox, problems list | "סוג הקובץ (…) אינו נתמך, ולכן לא הורד. נקלטים PDF, JPG ו־PNG בלבד…" |
| A file too large, damaged, protected or flagged by the virus scanner | Inbox, problems list | The reason, in Hebrew; nothing is stored |
| Meta's servers did not deliver the file after 5 tries | Inbox, problems list | "הורדת הקובץ מוואטסאפ נכשלה אחרי 5 ניסיונות (…). בקשו מהשולח לשלוח שוב" |
| The access token stopped working | Settings → connections, WhatsApp card in red | "אסימון הגישה של וואטסאפ נדחה (the access token was rejected)…" |

The connections card shows: state (`manual_only` — not connected; `connected`; `error`), the time
of the last event from Meta, the last error in plain Hebrew (the connector's technical wording only
for administrators, under `technical`), and counts with the same meaning as on the email card:
`today` and `week` (documents that arrived by WhatsApp through any entry, staff uploads marked
"WhatsApp" included, since Israel midnight and in the last 7 days), `pending` (WhatsApp documents
still waiting for staff, plus files still to download), and `failed` (open, unacknowledged WhatsApp
problems of the last 14 days). Problems carry a `reason` (`whatsapp_not_a_file` for a message without a
file, `whatsapp_download_failed` for a file that could not be downloaded or stored) and a Hebrew
`reason_text`, and staff can
acknowledge them. No token or secret is ever shown.

A sender's phone number is a hint, not proof. A file from an authorised contact can be filed only
when the document itself names the client (ID number, year, form) — see spec §6.4.

## 3. Setting it up (owner's checklist)

Do this first with a **separate test number**, never the office number (see §4).

1. **Meta business portfolio and app.** In Meta's developer site create an app of type
   *Business* and add the **WhatsApp** product (use case "Connect with customers through
   WhatsApp"). This creates or links a **WhatsApp Business Account**.
2. **Phone number.** Add the *test* phone number to the WhatsApp Business Account and verify it.
   Note its **Phone number ID** (a long number shown next to the number in *WhatsApp → API
   Setup*). → `WHATSAPP_PHONE_NUMBER_ID`.
3. **Permanent token.** In *Business settings → Users → System users*, create a system user,
   give it the app and the WhatsApp Business Account as assets, and generate a token with the
   permissions `whatsapp_business_messaging` and `whatsapp_business_management` (Meta's guide also
   lists `business_management` for system users). The temporary token on the API Setup page
   expires within hours; do not use it. → `WHATSAPP_ACCESS_TOKEN`.
4. **App secret.** *App settings → Basic → App secret*. It signs every delivery.
   → `WHATSAPP_APP_SECRET`. In staging the webhook answers `503` until this is set.
5. **Verify token.** Invent a long random string (for example `python -c "import secrets;
   print(secrets.token_urlsafe(32))"`). It is only used for the handshake and signs nothing.
   → `WHATSAPP_VERIFY_TOKEN`.
6. **Graph API version.** Copy the current version shown in your Meta app (for example in the
   sample request on the API Setup page; it looks like `vNN.N`). Meta changes it several times a
   year; the connector has **no default** and stays "not configured" until it is set.
   → `WHATSAPP_GRAPH_VERSION`.
7. **Other settings** (normally left alone): `WHATSAPP_GRAPH_BASE` (default
   `https://graph.facebook.com`) and `WHATSAPP_MEDIA_HOSTS`, a comma list of hosts files may be
   downloaded from. The default is `lookaside.fbsbx.com` (and its sub-domains). A host matches exactly or as a dot-suffix (`lookaside.fbsbx.com` also allows
   `x.lookaside.fbsbx.com`).
8. **Start Tik** with these settings, with HTTPS at `TIK_PUBLIC_URL`, and the worker running
   (`TIK_WORKERS=1` or a separate `python -m app.worker`).
9. **Webhook.** In *WhatsApp → Configuration*, set the callback URL to
   `https://<TIK_PUBLIC_URL host>/api/whatsapp/webhook` and the verify token from step 5, press
   *Verify and save* (Meta sends the `GET` handshake; Tik echoes the challenge), then
   **subscribe to the `messages` field**. No other field is needed.
10. **Check.** Send a synthetic PDF from a test phone. The WhatsApp card should turn
    `connected` with a recent event time, and the file should appear in the inbox within a
    minute. Send a text message: it should appear under problems as "no file".

Summary of the settings (the full table is in [RUNBOOK.md](RUNBOOK.md) §4):

| Variable | Where it comes from | Secret |
| --- | --- | --- |
| `WHATSAPP_APP_SECRET` | App settings → Basic | yes |
| `WHATSAPP_VERIFY_TOKEN` | you invent it | yes |
| `WHATSAPP_ACCESS_TOKEN` | system user token | yes |
| `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp → API Setup | no |
| `WHATSAPP_GRAPH_VERSION` | your Meta app, `vNN.N` | no |
| `WHATSAPP_GRAPH_BASE` | default `https://graph.facebook.com` | no |
| `WHATSAPP_MEDIA_HOSTS` | default `lookaside.fbsbx.com` | no |

To switch the connector off again, remove `WHATSAPP_ACCESS_TOKEN` (downloads stop; the card
shows `manual_only`) and unsubscribe the webhook in Meta. Rows already received stay, and staff
can keep uploading WhatsApp files by hand through "add documents".

## 4. Policy position

- **Test number first.** The connector is proven with a separate test number and synthetic
  documents only. Connecting or migrating the office's own number (coexistence with the WhatsApp
  Business app, or moving the number to the Cloud API) is a separate, later decision: only after
  client acceptance, and only with a written rollback plan (how the number returns to the phone
  app, who does it, how long the office is without WhatsApp, what happens to messages in
  between). This repository does not authorise that step.
- **Sensitive documents.** 106, 867, ID cards and anything not recognised that arrive on
  WhatsApp are never filed automatically and never sent to an external reader (spec §6.2 rule 3,
  §6.4 restricted). The office may ask the client to use the portal instead.
- **No outgoing messages.** Receipt confirmations, if ever wanted, are a separate feature with
  fixed wording sent only after the file is stored, and they must follow Meta's messaging rules.
- **Meta's policies** for the WhatsApp Business Platform, and Israeli privacy rules for tax
  documents, should be reviewed by the office before going live. Nothing in this document is a
  legal opinion.

## 5. How it works (technical)

**Webhook `GET`** — answers `200` with the raw `hub.challenge` when `hub.mode=subscribe` and
`hub.verify_token` equals `WHATSAPP_VERIFY_TOKEN` (constant-time comparison); otherwise `403`.

**Webhook `POST`** — `X-Hub-Signature-256: sha256=<hex>` must equal HMAC-SHA256 of the **raw
body** keyed with the app secret (constant-time). Missing or wrong → `403`. In staging without a
secret → `503 not_configured`. In the test environment the secret falls back to the session key,
as in v0.1.0. A signed delivery always gets `200 {"received": true, "files_stored": false}`, even
when its JSON is unusable, so Meta does not retry it again and again. Per message:

- changes whose `field` is not `messages` are ignored, and so are changes for another
  `metadata.phone_number_id` when `WHATSAPP_PHONE_NUMBER_ID` is set;
- `statuses`, `errors` and unknown keys are ignored;
- key `wa:<phone_number_id>:<message id>`, unique: a repeated or concurrent delivery is a no-op,
  and each message is committed separately so one duplicate never drops the others;
- `document` / `image` → `awaiting_media`, payload `{media_id, mime_type, filename, caption,
  sender, sender_name, timestamp, sha256, url, type}`. `sender` is the normalised phone from
  `from`; `sender_name` comes from `contacts[].profile.name` (matched by `wa_id` or `user_id`);
- `text`, `audio`, `video`, `sticker`, `location`, `contacts`, `interactive`, `button`, `order`,
  `unsupported` and unknown types → `non_document`, with the Hebrew reason in `error`. Text
  bodies are not stored;
- `reaction`, `system`, `request_welcome` → `ignored` (not shown as problems);
- `connector_state['whatsapp'].last_event_at` is updated.

**Worker step `fetch_pending(factory, settings, client=None)`** — returns `False` when not
configured, when the settings are malformed, while a rejected token pauses downloads, or when
nothing is due.

1. *Claim*: one row with status `awaiting_media` and `next_attempt_at` due (or `fetching` with
   an expired lease) is moved to `fetching` with `attempts + 1` and a 5-minute lease, by a
   compare-and-set `UPDATE … WHERE id, status, attempts, next_attempt_at` match. A second worker
   that read the same row updates nothing and moves on.
2. *Declared type*: unless it is `application/pdf`, `image/jpeg` or `image/png`, the row fails at
   once, with no request at all.
3. *Webhook URL*: on the first attempt only, if the webhook carried a `url` on an allowed host,
   it is tried first (with the bearer token and the webhook's hash).
4. *Graph*: `GET <base>/<version>/<media_id>?phone_number_id=<id>` with the bearer token.
   `401/403` → token rejected (below). `400/404/410` → the media is gone: `failed`. `5xx`, `429`,
   network errors → retry. The answer's `mime_type` is checked again, and a `file_size` above
   `TIK_MAX_UPLOAD_MB` fails at once without downloading.
5. *Download*: `https` only, port 443, no user info in the URL, host in the allowed list.
   Redirects are followed by hand (at most 3) and only to allowed hosts. The body is streamed and
   cut off as soon as it passes the size cap.
6. *Hash*: compared with Graph's `sha256` (base64, as in Meta's examples; hex is accepted too).
   A mismatch is retried.
7. *Scanner*: `app/malware.py` (ClamAV) when configured. A detection fails the row; an
   unavailable scanner is retried.
8. *Store*: `ingest(source='whatsapp', channel='whatsapp', entry='connector',
   key='wa-media:<media id>', case_id=None, contact_id=<active contact with this phone or None>,
   sender=<phone>, meta={message_id, whatsapp_media_id, caption, from_name, date})`. The intake
   row becomes `stored` (or `duplicate` when the same bytes were already stored) and links the
   document. A file the pipeline refuses (damaged, encrypted, active PDF, wrong format) fails with
   the pipeline's Hebrew reason.

*Retries*: after failed attempts 1–4 the row waits 30 s, 2 min, 10 min and 1 h, and every retry
asks Graph for a fresh URL. The fifth failure makes it `failed` with the last reason. A server with less free space than `TIK_MIN_FREE_MB` refuses to store the file; that counts as a transient failure and is retried (read from `app/connectors/whatsapp.py`, not tested separately).

*Rejected token*: the attempt is given back, all downloads pause for 15 minutes, and the card
shows the error. A new token (different value) resumes downloads at once. The pause is keyed by
a 12-character SHA-256 prefix of the token, never the token itself.

*Secrets*: the token goes only into the `Authorization` header of requests to the Graph base and
the allowed media hosts. Errors stored and logged are fixed sentences or exception type names,
never exception text. Settings hide secrets in `repr`.

## 6. Limits

- Files: PDF, JPEG, PNG only; at most `TIK_MAX_UPLOAD_MB` (20 MiB by default) and 50 PDF pages.
  Meta itself limits images to 5 MB and documents to 100 MB.
- One file is downloaded per worker pass; a burst of photos is processed one after another.
- The download link from Meta lives 5 minutes; the media id itself expires (see §8) — a file
  that waited too long ends as "no longer available at WhatsApp".
- Multiple photos sent together arrive as separate messages and become separate documents;
  they are not joined into one multi-page document.
- WhatsApp may omit the phone number (`from`) for users who adopted a username. Such files have
  no sender and are treated like an unknown sender (suggestion only).

## 7. Troubleshooting

| Symptom | Check |
| --- | --- |
| Meta's "Verify and save" fails | `WHATSAPP_VERIFY_TOKEN` matches exactly; the URL ends in `/api/whatsapp/webhook`; HTTPS works from outside |
| Meta reports deliveries failing with 403 | `WHATSAPP_APP_SECRET` is the secret of *this* app; no proxy rewrites the body |
| Deliveries answer 503 | `WHATSAPP_APP_SECRET` is not set (staging) |
| Card says "not connected" | `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_GRAPH_VERSION` are both set |
| Card says the version is malformed | It must look like `v23.0`, copied from your Meta app |
| Card says the token was rejected | Generate a new system-user token with the permissions in §3 step 3 |
| Messages arrive (event time moves) but files stay pending | The worker is running (`/api/ready`); the server can reach `graph.facebook.com` and `lookaside.fbsbx.com` |
| Error "download address outside the allowed list (…)" | Meta started using another host. If it is genuinely Meta's, add it to `WHATSAPP_MEDIA_HOSTS` |
| Nothing arrives at all | The webhook is subscribed to `messages`; `WHATSAPP_PHONE_NUMBER_ID` is the id of the number being messaged |

Note: the `httpx` library would log each request URL at INFO level. The app and the worker set the
`httpx` and `httpcore` loggers to WARNING, so media URLs do not reach the logs
(`test_integration_security.py::test_httpx_request_lines_are_not_logged`).

## 8. Sources (checked 29 November 2026)

- Media: <https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media>
  — the URL lookup response (`url`, `mime_type`, `sha256`, `file_size`, `id`), the 5-minute URL
  lifetime, download with the same bearer token, "a failed download answers 404; get a new URL",
  supported types and sizes.
- Webhook endpoint: <https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint>
  — the `GET` handshake and `X-Hub-Signature-256`.
- Media download API reference: <https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/media/media-download-api>
- Message webhook references (document, image, unsupported):
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/document/>,
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/image>,
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/unsupported/>
  — field names `document.{id, filename, mime_type, sha256, caption, url}`, `image.{id,
  mime_type, sha256, caption, url}`, `contacts[].profile.name`, `contacts[].wa_id`, `user_id`,
  `from`, `from_user_id`, `metadata.phone_number_id`, and `messages[].errors[]`.
- Access tokens: <https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens>
  — system-user tokens and the permissions listed in §3.

## 9. Verified here / not verified here

No Meta account, app, phone number or token was used. Everything below "verified" was run
against `httpx.MockTransport` and synthetic payloads (`tests/test_whatsapp_webhook.py`,
`tests/test_whatsapp_fetch.py`, and the end-to-end `tests/test_e2e_channels.py`) on SQLite and on
PostgreSQL 16.2 ([TEST_REPORT_v0_2.md](TEST_REPORT_v0_2.md)).

**Verified here**: handshake (good, wrong token, wrong mode, no token configured); signature
(good, wrong, missing, bare hex, re-serialised body); 503 in staging without a secret; every
message type; status callbacks, errors and odd shapes ignored; duplicates and out-of-order
deliveries; another phone number id; `last_event_at`; the whole path for a PDF and a PNG into
the inbox; a 106 ends `restricted`; an authorised sender's non-sensitive document is filed as
received; an unknown sender ends with a suggestion and no case; webhook URL first, expired URL
falling back to Graph, expired URL then success on the next attempt; disallowed host, lookalike
hosts, http, other ports, user info; redirect to another host refused, redirect within the host
followed; declared and streamed oversize; hash mismatch; hex and base64 hashes; unsupported type
(no request at all); invalid file; scanner detection and scanner unavailable; media gone; token
rejected, pause and resume; malformed version; the back-off schedule and the final visible
failure; a dead worker's lease; two concurrent workers; tokens and secrets absent from rows,
audit, connector state, API responses and logs.

**Not verified here** (needs a real Meta test app):

- A real handshake and a real signed delivery from Meta, and that Meta signs exactly the bytes we
  receive behind the deployment's proxy.
- That Meta currently serves media from `lookaside.fbsbx.com` only, and whether it ever
  redirects. A different host shows up as a visible error, not a silent download.
- The real status codes Meta returns for an expired URL (documented as 404), a revoked token
  (assumed 401/403 from Graph), and a media id past its lifetime (assumed 400/404).
- The `sha256` encoding in the Graph lookup answer: the webhook examples show base64; both base64
  and hex are accepted.
- Whether `file_size` is a string or a number (both are accepted).
- Media lifetime: the media page says a media id received by webhook can be downloaded for
  **7 days**; earlier notes for this project said media is kept for 30 days. Treat 7 days as the
  limit until checked.
- The exact shape of `statuses` callbacks was not re-checked; they are ignored whatever their
  content.
- The permission list for the system-user token was taken from Meta's access-token guide and
  not tried.
- Delivery volume, Meta's retry behaviour after a slow answer, and webhook rate limits.
