# Staff access

How office staff sign in to Tik, how accounts are managed, and what is and is not protected.
This covers `TIK_ENV=staging`. In `TIK_ENV=test` the four test buttons (`/api/test/staff-login`)
still exist for the isolated demo; they are never registered in staging, and a test-employee
session is refused outside the test environment even if one were forged into the database.

## Signing in

1. Open the Tik address and enter your **user name** and **password**.
2. If you have set up an authenticator app, Tik then asks for the **6-digit code** from the app.
3. If an administrator created or reset your account, Tik asks you to **choose a new password**
   before anything else works. Until you do, the only things you can do are see who you are
   (`/api/me`), change the password, and sign out.
4. If the office requires an authenticator app (`TIK_REQUIRE_MFA=1`) and you have not set one up,
   Tik next asks you to set it up. Until you do, the only additional thing you can do is set it up.

Wrong details always produce the same message (`שם המשתמש, הסיסמה או הקוד שגויים`), whether the
user name exists or not.

**Lockout.** Five wrong attempts for one user name **from one network address** lock that address
out of that account for 15 minutes (`423 locked`); the counter is cleared by a successful sign-in.
Other addresses are not affected, so someone on the internet who guesses a user name cannot lock the
real person out. As a backstop, 50 failures from all addresses together lock the account itself for
15 minutes. Wrong authenticator codes count too. A user name that does not exist, or an inactive one,
behaves the same way, so lockouts do not reveal who has an account. An administrator can unlock an
account early by resetting its password. (Wrong passwords typed inside a signed-in session, when
changing the password or removing the authenticator, still lock the account after five and end its
sessions.)

**Per-address limit.** After 20 failed sign-ins from one network address within 15 minutes, that
address gets `429 throttled` for the rest of the window, even with the right password. The address
comes from the connection as uvicorn sees it; the deployment runs uvicorn with proxy headers behind
Caddy, so this is the visitor's address. If uvicorn were exposed without the proxy, or the proxy
did not overwrite `X-Forwarded-For`, the limit would apply to the wrong address.

**Sessions.** A new session is issued on every sign-in (any session the browser already had is
ended). The cookie is `HttpOnly`, `SameSite=Strict` and, outside the test environment, `Secure`.
Every request re-checks that the account is still active and that the session is newer than the
last password change. Sessions last `TIK_SESSION_SECONDS` (default one hour).

## The first administrator

Either:

- **Command line** (recommended), on the server or in the app container:

  ```
  python -m app.manage create-admin --username office.admin --display-name "שם להצגה"
  ```

  The password is asked twice without being shown. For scripts, pipe it on standard input
  (`printf '%s\n' "$PASSWORD" | python -m app.manage create-admin --username …`). A password is
  never accepted as a command-line argument, because those end up in shell history and process lists.
  An admin created this way is **not** asked to change the password at first sign-in (the operator
  chose it); give the person their own account instead of sharing this one.

- **Bootstrap settings**: set `TIK_BOOTSTRAP_ADMIN_USERNAME` and `TIK_BOOTSTRAP_ADMIN_PASSWORD`
  in the untracked environment file. When no staff user exists at all, that admin is created once
  (at app startup, by `python -m app.manage migrate`, which the container entrypoint runs, or at the
  first sign-in attempt) and must change the password at first sign-in. Remove both variables afterwards. If the
  password breaks the rules below, nothing is created and a warning is logged (without the password).

## Adding and removing staff (administrators)

Under **הגדרות וכלים → משתמשי המשרד**, or through the API:

- `GET /api/staff-users` lists users: `id, username, display_name, role, active, mfa_enabled,
  must_change_password, last_login_at, created_at`. Never a password hash or an authenticator secret.
- `POST /api/staff-users {username, display_name, role, password}` creates a user. User names are
  3–32 characters: lower-case English letters, digits, `.`, `-`, `_`. The new user must change the
  password at first sign-in (send `must_change_password: false` only if the person chose it themselves).
- `PATCH /api/staff-users/{id}` with any of `display_name`, `role` (`admin` / `staff`), `active`,
  `new_password`, `reset_mfa: true`.
  - **Deactivating** (`active: false`) ends the user's sessions at once. Users are never deleted, so
    the history keeps its names. Reactivating is `active: true`.
  - The **last active administrator** cannot be deactivated or demoted (`409 last_admin`), and an
    administrator cannot deactivate their own account (`409 cannot_deactivate_self`).

Roles: `admin` can manage users; `staff` can do all office work but not manage users. In the test
environment the test employees count as administrators.

## Resetting a password

- An administrator: `PATCH /api/staff-users/{id} {new_password}` (the screen's "איפוס סיסמה").
- On the server: `python -m app.manage reset-password --username office.admin [--reset-mfa]`.
  Use this when no administrator can sign in.

Either way the user's sessions end, any lockout is cleared, and the user must choose a new password
at the next sign-in. Give the temporary password in person or by phone, not by email.

A user changes their own password under **החשבון שלי** (`POST /api/auth/staff/password {current, new}`).
This ends their sessions on other devices and issues a fresh one on the current device. Five wrong
"current password" entries lock the account and sign the user out everywhere.

**Password rules**: at least 12 characters (up to 256); not a well-known password, a keyboard or
number run, a common word with digits added, mostly the same character, or something containing the
user name. A short sentence in Hebrew or English is a good choice.

## Setting up the authenticator app

Any authenticator app that supports standard time-based codes works (for example Google
Authenticator, Microsoft Authenticator, or a password manager with a codes feature).

1. **החשבון שלי → אפליקציית אימות → הגדרה** (`POST /api/auth/staff/mfa/setup`). Tik shows a QR code
   (the `otpauth://` link, issuer `Tik`) and the secret as text.
2. Scan it with the app, then type the 6-digit code the app shows (`POST …/mfa/enable {code}`).
   From then on, sign-in asks for a code.
3. To remove it, or before moving to a new phone: `POST …/mfa/disable {password, code}`.
   If the phone is lost, an administrator removes it (`PATCH /api/staff-users/{id} {reset_mfa: true}`,
   or `reset-password --reset-mfa` on the server) and the user sets it up again.

Technical detail: RFC 6238 (SHA-1, 6 digits, 30-second steps, one step of clock drift either side).
A code that was accepted once cannot be used again, and once a newer code has been accepted an older
one is refused even inside the drift window (RFC 6238 §5.2; `staff_users.totp_last_step`, migration
`0004`). The secret is stored encrypted (Fernet, with a key
derived from `TIK_SECRET_KEY` by HKDF-SHA256). Changing `TIK_SECRET_KEY` therefore makes every
stored authenticator unusable; users would have to be reset with `--reset-mfa`.

## What the office should require (suggestion)

- One personal account per person; never share accounts. Deactivate an account the day someone leaves.
- Two administrators (so one can reset the other), and everyone else `staff`.
- Turn on `TIK_REQUIRE_MFA=1` once every user has a phone with an authenticator app. Client tax
  documents justify it.
- Passwords of 12+ characters, kept in a password manager or a sentence you remember; not reused
  from other sites. No scheduled password changes; change it when there is a reason to suspect it.
- Review the staff list and the sign-in history once a month.

## What is logged

In the audit table (`/api/audit`), never with a password, a code or a secret:

| Action | When |
| --- | --- |
| `staff.login` | Successful sign-in (whether a code was used). |
| `staff.login_failed` | Failed sign-in, with the reason: `wrong_password`, `unknown_user`, `inactive`, `wrong_code`, `locked`, `address_throttled`. For an unknown user name, the name itself is not stored (people sometimes type their password into the name field). |
| `staff.password_changed`, `staff.password_change_failed` | Own password change. |
| `staff.mfa_setup_started`, `staff.mfa_enabled`, `staff.mfa_disabled`, `staff.mfa_disable_failed` | Authenticator changes. |
| `staff_user.created`, `staff_user.updated`, `staff_user.bootstrap` | User administration: who, what changed (`role` from/to, `active`, `display_name`, `password_reset`, `mfa_reset`). Command-line changes have actor `cli`. |

The `auth_events` table holds throttling counters, keyed by an HMAC of the address or user name (not
the address itself), and is pruned after 24 hours. The application log does not record passwords,
codes or secrets.

Portal clients: outside the test environment the one-time sign-in code is sent only by email (SMTP
with STARTTLS, or TLS on port 465) when `TIK_SMTP_HOST` and `TIK_SMTP_FROM` are set and the contact
has an email address. The code is never in an API response or the log. Without SMTP the portal is off. Code requests are
limited to 5 per phone in 5 minutes and 30 per network address in 15 minutes; wrong codes to 5 per
code and 30 per address in 15 minutes. Going over a limit answers 429.

## Not included

- **Single sign-on** (Google Workspace, Microsoft 365). Accounts are local to Tik.
- **Password-less sign-in** (passkeys, magic links) and **hardware security keys** (WebAuthn/FIDO2).
- **Recovery codes** for a lost authenticator. Recovery is an administrator reset.
- **Self-service "forgot password"** by email. Resets go through an administrator or the server.
- **Session list / "sign out other devices" button**; changing the password does that.
- **Breached-password checking** against an online list; only a small built-in deny-list.
- **Email or SMS alerts** on new sign-ins or lockouts.
- The portal sign-in looks contacts up **by phone number**; a contact with only an email address
  cannot request a code yet.
