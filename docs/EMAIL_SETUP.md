# E-mail delivery setup (welcome e-mails, ID cards, activation links)

After an administrator approves a submitted employee or student form, QR IntelliScan creates the account (ID such as
`AISEMP1001`, which is also the username) and e-mails the person **one** message containing:

- name, employee/student ID, username and the sign-in address;
- a secure **single-use activation link** (expires; default 72 hours) to choose their own password;
- two PDF attachments: the **QR ID card** and the **credential information slip**.

Approval never depends on e-mail. If e-mail is not set up or sending fails, the account is still created, the delivery
is recorded as **Failed** with a reason, and the administrator can **Retry**/**Send** later. No WhatsApp or SMS is used.

## Cost and hosting (₹0)

Render's free web services **block outbound SMTP** (ports 25/465/587). QR IntelliScan therefore uses the
**Gmail API over HTTPS** (port 443), which is free with a normal Google account (daily sending limits apply,
roughly 500 messages/day for a personal Gmail account). No billing account, trial or paid plan is needed.

| `MAIL_PROVIDER` | Use |
|---|---|
| `none` (default) | E-mail off. Approvals work; deliveries are recorded as failed ("not set up"). |
| `gmail_api` | Production on Render (free). Needs the Gmail authorisation below. |
| `smtp` | Local machines or hosts that allow SMTP (not Render free). `SMTP_HOST/PORT/USERNAME/PASSWORD`. |
| `outbox` | Testing: writes `.eml` files to `MAIL_OUTBOX_DIR`; nothing is sent. |

## One-time Gmail authorisation (about 10 minutes)

Use the Google account that should appear as the sender (for example the company Gmail address).

1. Open <https://console.cloud.google.com/> → create a project (e.g. `qr-intelliscan-mail`). Do **not** enable billing.
2. **APIs & Services → Library →** search **Gmail API** → **Enable**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform → Branding/Audience):
   - User type **External**, app name `QR IntelliScan`, your support e-mail.
   - Scopes: none need to be added here (the script asks only for `gmail.send`).
   - **Audience → Publish app → In production.** Important: while the app is in *Testing*, Google expires the
     authorisation after **7 days** and e-mails would start failing. Publishing does not require verification for
     your own use; you will see an "unverified app" warning once when you authorise - choose *Advanced → Continue*.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID →** type **Desktop app**. Download the JSON
   (`client_secret_….json`). Keep it private - it is ignored by git (`client_secret*.json`) and must never be committed.
5. On your Mac, in the project folder:

   ```bash
   cd backend
   .venv/bin/python -m scripts.gmail_authorize --client-file ~/Downloads/client_secret_XXXX.json --write-env \
       --test-recipients your.own.address@gmail.com
   ```

   A browser opens; sign in with the sender account and allow **Send e-mail on your behalf**. The script:
   - stores the client ID, client secret, refresh token and sender in the **macOS Keychain**;
   - with `--write-env`, writes them to `backend/.env` (permissions 600, git-ignored) with
     `MAIL_PROVIDER=gmail_api` and `MAIL_ALLOWED_RECIPIENTS` set to your test address(es);
   - never prints the secret or the token.
6. Restart the local backend. In **Employees → Bulk import → Collect & share → Automatic e-mail delivery → Settings**,
   send a **test e-mail** to your own address.

### Render (production)

Add these environment variables to the **backend** service only (Dashboard → service → Environment), using the
values from the Keychain/`.env` - never paste them into code, chat or tickets:

```
MAIL_PROVIDER=gmail_api
MAIL_FROM=sender@gmail.com
MAIL_FROM_NAME=AI SAMRAT · QR IntelliScan
GMAIL_CLIENT_ID=…
GMAIL_CLIENT_SECRET=…
GMAIL_REFRESH_TOKEN=…
MAIL_ALLOWED_RECIPIENTS=your.own.address@gmail.com     # test mode; remove it to e-mail everyone
```

**Test mode:** while `MAIL_ALLOWED_RECIPIENTS` is set, e-mails go only to those addresses; everyone else is recorded
as *Failed (test mode)* and can be retried after you remove the variable. Remove it only when you are ready to
e-mail real employees.

### Avoiding the 7-day expiry (OAuth app "In production")

Google expires refresh tokens after **7 days** for apps whose consent screen is **External + Testing**. To keep
automatic e-mails running without interruption (free, no billing, no verification needed for your own account):

1. <https://console.cloud.google.com/> → select the project → **Google Auth Platform → Audience**.
2. Under *Publishing status* click **Publish app** → confirm. Status must read **In production**.
   (`gmail.send` is a *sensitive* scope: unverified apps in production work for up to 100 users and show an
   "unverified app" warning during authorisation only. Google verification is optional and not needed here.)
3. **Authorise again** - a refresh token created while the app was in Testing keeps its 7-day limit:
   `cd backend && .venv/bin/python -m scripts.gmail_authorize --client-file <client_secret.json> --write-env`
   (choose *Advanced → Go to QR IntelliScan (unsafe)* on the warning screen; it is your own app).
4. Put the new `GMAIL_REFRESH_TOKEN` on the Render backend (only that variable changes) and restart it.
5. In the app: **Collect & share → Automatic e-mail delivery → Check connection (sends nothing)**.

Tokens of a production app do not expire on a schedule; they stop only if you revoke access, change the Google
password (for some account types), or the token is unused for 6 months.

### Branding, privacy policy and domain (free Render subdomain)

Public pages (no sign-in needed): **Privacy Policy** <https://qr-intelliscan-frontend.onrender.com/privacy> and
**Terms of Service** <https://qr-intelliscan-frontend.onrender.com/terms> (also linked from the login page).

In **Google Auth Platform → Branding** enter: app name `QR IntelliScan`, user support e-mail, application home page
`https://qr-intelliscan-frontend.onrender.com/login`, privacy policy link `…/privacy`, terms of service link `…/terms`,
authorised domain `qr-intelliscan-frontend.onrender.com`, developer contact e-mail. Save.

About the domain: `onrender.com` is on the Public Suffix List, so `qr-intelliscan-frontend.onrender.com` counts as its
own top private domain and can be entered as an authorised domain. Google **brand/app verification** however needs
ownership proved with a DNS TXT record on a Search Console *Domain* property, which is impossible on a Render
subdomain (no DNS access). Verification is not needed here: the app is used only by the organisation's own sender
account (well under the 100-user limit), so publishing it **In production without verification** is enough; the
"unverified app" screen appears only to the administrator while authorising. Verification would require a domain
you own (a purchase - out of the ₹0 budget).

### Rotating the Gmail authorisation (done 10 December 2026 after publishing)

The OAuth app is **In production** and was re-authorised, so the refresh token no longer expires after 7 days. To
rotate it in future (revoked access, new sender account):
1. `cd backend && .venv/bin/python -m scripts.gmail_authorize --client-file <client_secret.json> --write-env`
   - this also writes `MAIL_ALLOWED_RECIPIENTS=<sender>` (test mode) into `backend/.env`; clear that line again
   for real onboarding.
2. Copy only `GMAIL_REFRESH_TOKEN` from the Keychain to the Render backend (Environment) and restart it.
3. Compare values by hash, never by printing them; then **Check connection (sends nothing)** in the app.

### How problems are reported

- At every backend start the server checks the Gmail authorisation (no e-mail is sent). A failure, and any failed
  token refresh while sending, shows a red **"Gmail authorisation problem - e-mails are failing"** box on the
  Automatic e-mail delivery card and in the approval message, plus an audit entry. Approvals always succeed.
- Each failed e-mail keeps its reason in the delivery history; use **Retry** after fixing the cause.

### If e-mails start failing

- *"Gmail authorisation is no longer valid"* - the app is still in Testing (7-day expiry) or access was revoked at
  <https://myaccount.google.com/permissions>. Publish the app, run step 5 again and update `GMAIL_REFRESH_TOKEN`.
- *Quota / rate limit* - wait and use **Retry** (failed deliveries are never resent automatically).
- Deliveries interrupted by a server restart are marked *Failed - Interrupted*; use **Retry**.

## Security

- Activation tokens are 256-bit random values stored only as SHA-256 hashes, single use, expiring, and revoked when a
  newer link is delivered, a temporary password is issued or the account is activated. The link uses a URL fragment
  (`/activate#…`), so the token never reaches server or proxy logs.
- Passwords are stored only as bcrypt hashes. Nothing can display an existing password. Viewing, copying or
  downloading account details never changes a password. A new temporary password is created only when an
  administrator explicitly asks (shown once, with a downloadable credential slip).
- Logs, audit entries and delivery history never contain passwords, tokens, links or API credentials; recipient
  addresses are masked in logs. Blood group is never e-mailed, printed on slips or shown on public QR profiles.
- All account and delivery endpoints (`/api/onboarding/*`) are administrator-only.
