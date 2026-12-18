# Cloud deployment (₹0): GitHub + Render + Supabase

| Part | Service | Plan |
|---|---|---|
| Website | Render Static Site `qr-intelliscan-frontend`: https://qr-intelliscan-frontend.onrender.com | Free |
| API | Render Web Service `qr-intelliscan-backend` (Singapore): https://qr-intelliscan-backend.onrender.com | Free |
| Database | Supabase project `qr-intelliscan` (PostgreSQL 17, Tokyo), session pooler, port 5432 | Free |
| Files | Supabase Storage private buckets `uploads` and `private-uploads` | Free (1 GB) |
| Code | Private GitHub repo `Manish-kumar-reddy/qr-intelliscan`, branch `main` | Free |

No billing, card or trial is enabled anywhere. The backend sleeps after about 15 idle minutes. The first visit afterwards
takes up to about a minute, and the site shows "Starting the server…" during that time. No keep-alive pinger is used,
so the app stays within the 750 free instance hours, which all free services share.

## How it fits together
- The browser calls the API directly (`VITE_API_URL`, with strict CORS for the site origin only). The site also proxies
  `/api/*` and `/uploads/*` to the API (Render rewrite rules), so relative image links work. `/*` is rewritten to
  `/index.html` so QR deep links like `/e/<token>` open the app.
- Files: the local disk is a cache. Every upload is first copied to a private Supabase bucket. After a restart or
  redeploy has wiped the disk, a file is downloaded again on first use. Browsers never get Supabase URLs.
- The database is PostgreSQL through `DATABASE_URL`. The schema is created and upgraded automatically at startup,
  and a PostgreSQL trigger blocks double bookings. The tests run on both engines:
  `TEST_DATABASE_URL=postgresql://… pytest`.
- AI: Gemini on the free tier (`AI_PROVIDER=gemini`). Ollama cannot run on a free cloud instance, so
  `AI_PRIVATE_PROVIDER=none` and `AI_FALLBACK_PROVIDER=none`. Private-data AI tasks therefore stay off in the cloud
  and fall back to the guides, so no private data is sent to Gemini.
- Gemini models: `AI_MODEL` is tried first, then every default free-tier model (`gemini-3.5-flash-lite`,
  `gemini-3.1-flash-lite`, `gemini-3.8-flash`, `gemma-4-26b-a4b-it`), skipping any that is cooling down after a
  503/504/429. Each response names the model that answered. Simple arithmetic distractors never call Gemini.
- Google Sheets: the service-account key is a Render **secret file** (`/etc/secrets/service-account.json`), never in Git.
- Monitoring: the in-app health checks and incidents work (System Health page). The macOS launchd monitor
  (`backend/monitor`) is for the local install only.
- Auto-deploy: every push to `main` rebuilds the changed service. Changes under `frontend/` rebuild the frontend,
  and changes under `backend/` rebuild the backend.

## Performance on the free tier
- **Build:** `pip install -r requirements.txt && python -m compileall -q -j 0 app`. The bytecode is precompiled, so a
  cold start doesn't compile the app.
- **Start-up:** about 5 database round trips. The schema check is skipped when a stored schema fingerprint matches
  this code version. The bcrypt "demo password" check is remembered for the same set of admin password hashes.
  Monitoring housekeeping runs in the background after the port opens.
- **Background work:**
  - The timed-assessment ticker sleeps until the next question opens or closes (1–15 s) instead of querying every
    second.
  - Scheduled health checks run every 5 minutes (`HEALTH_CHECK_INTERVAL=300`) and start 45 s after boot.
- **Database work:**
  - Settings rows are kept for the whole request, so loops don't fetch them again. (They used to be fetched per
    employee per day, which made the admin dashboard take about 15 s.)
  - Room states, room use, the health snapshot and assessment statistics each load in one query instead of one per
    item.
  - The admin dashboard loads its four sections in parallel. Its `Server-Timing` header shows each section's time
    in the browser's network panel.
  - The pool keeps 5 connections (plus 3 overflow), so a dashboard request reuses connections instead of opening
    new ones. A new connection to Supabase costs several hundred ms.
- **Frontend:**
  - Only React is preloaded, and every page, the app shell, charts and the QR scanner load on demand.
  - Hashed assets are cached for a year.
  - The HTML opens the API connection and starts waking it while the JavaScript downloads.
  - Logos are served as screen-sized copies with year-long caching. The originals stay for ID cards.
- **Not used:** keep-alive pings. A server that has been idle still takes a while to wake on the first visit, and a
  slim progress bar shows during that time.

## Render environment (values live only in Render and the macOS Keychain)
`APP_ENV=production`, `DATABASE_URL`, `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=3`, `JWT_SECRET`, `PUBLIC_APP_URL`,
`CORS_ORIGINS`, `FRONTEND_HEALTH_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, `AI_*`,
`GOOGLE_SERVICE_ACCOUNT_FILE`, `APP_TIMEZONE=Asia/Kolkata`, `SEED_DEMO_DATA`, `DEMO_PASSWORD`, `PYTHON_VERSION`.

Keychain items on the Mac:
- `qr-intelliscan-supabase-db`: the database password;
- `qr-intelliscan-supabase-service`: the storage service key;
- `qr-intelliscan-jwt`: the JWT signing secret;
- `qr-intelliscan-demo-password`: the password of the dummy test accounts.

Read one with `security find-generic-password -s <name> -w`.

E-mail (optional): `MAIL_PROVIDER=gmail_api`, `MAIL_FROM`, `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`,
`GMAIL_REFRESH_TOKEN` and, while testing, `MAIL_ALLOWED_RECIPIENTS`. Render free blocks SMTP ports, so use the Gmail
API (HTTPS). Without these, `MAIL_PROVIDER=none`: approvals work and e-mails are recorded as failed for later retry.
See [EMAIL_SETUP.md](EMAIL_SETUP.md).

## Trial phase (dummy data)
The cloud database holds only generated dummy data. The demo accounts (`admin`, `employee`, `trainer`, `intern`) use a
long random password from the Keychain, not `Demo12345`. Production refuses to start if an admin still uses
`Demo12345`, and the login page never shows demo accounts in production.

## Moving real data (only after approval)
1. Back up the local SQLite database (see below).
2. Copy all rows from SQLite to Supabase, replacing the dummy rows, and reset the PostgreSQL ID sequences.
3. Upload `backend/uploads` and `backend/private_uploads` to the two buckets.
4. Set `SEED_DEMO_DATA=false` and remove `DEMO_PASSWORD`, then reset the real admin passwords.

QR tokens are copied unchanged. Every QR printed from the local app encodes a LAN address (`http://<wifi-ip>:5173/…`),
so after the move **all printed employee ID cards, intern QRs and meeting-room door QRs must be reprinted**: re-download
them from the app. New QRs use `https://qr-intelliscan-frontend.onrender.com`.

## Backups
- Local app: stop the backend, then
  `cp backend/qr_intelliscan.db ~/Downloads/qr-intelliscan-backups/$(date +%Y%m%d-%H%M%S).db`.
- Cloud database: the free Supabase plan has no downloadable automatic backups, so take your own:
  ```
  PGPASSWORD="$(security find-generic-password -s qr-intelliscan-supabase-db -w)" \
  /opt/homebrew/opt/libpq/bin/pg_dump "host=aws-0-ap-northeast-1.pooler.supabase.com port=5432 \
  user=postgres.hbwkgamxtifvujxenehc dbname=postgres sslmode=require" -Fc -f ~/Downloads/qris-cloud-$(date +%F).dump
  ```
  Restore with `pg_restore --clean --no-owner -d "<same connection>" file.dump`.
- Cloud files: Supabase dashboard → Storage → the two buckets (download), or keep the local `uploads` folders.
- Free-tier limits to watch: the Supabase database (500 MB) and storage (1 GB); a free project is paused after
  7 days without any activity (resume it from the dashboard, no charge); Render has 750 instance hours per month.

## Going back from 2.6.2 to 2.6.1

Deploy the tag `production-2.6.1-20261218` (or **Rollback** in Render, frontend and backend). Only the letters shown in
**Board Question — Mobile Shuffled Answers** changed (`label_order` in `routers/assessments.py`), plus one description text
and the version number; the database and the settings did not. Answers already given stay correct after going back, because
each answer is stored as the chosen option itself; a question still open on the phones should be finished before going back.

## Going back from 2.6.1 to 2.6.0

Deploy the tag `production-2.6.0-20261217` (or **Rollback** in Render, frontend and backend). Only the frontend's camera
code (`lib/cameraAsk.js`, `lib/proctor.js`, `lib/camera.js`, `components/LensScanner.jsx`) and the version number changed;
the database and the settings did not.

## Going back from 2.6.0 to 2.4.4

2.5.0 was never deployed on its own: 2.6.0 contains it. Deploy the tag `production-2.4.4-20261215` (or **Rollback** in
Render, frontend and backend). The database did not change: the new kinds are stored in the existing `exam_settings` JSON
(`presentation`: `projector`, `board_question` or `board_letters`; `question_timer`). 2.4.4 does not know these values, so
close or delete assessments of these three kinds before going back; every other assessment is untouched.

## Going back from 2.5.0 to 2.4.4

Deploy the tag `production-2.4.4-20261215` (or **Rollback** in Render, frontend and backend). The database did not change:
the new mode is stored in the existing `exam_settings` JSON (`presentation: "projector"`, `question_timer`). 2.4.4 does not
know that value, so close or delete projector assessments without QR codes before going back; every other assessment is untouched.

## Going back from 2.4.4 to 2.4.3

Deploy the tag `production-2.4.3-20261215` (or **Rollback** in Render, frontend and backend). The database did not change.
Note that 2.4.3 still has the fault 2.4.4 fixes: a phone whose letters ran out of time could flood the server with
requests until no page, including Reveal Question, got an answer. Go back only if 2.4.4 itself fails.

**What 2.4.4 changed.** Phones ask for the state one request at a time and never reopen letters whose time is over. The
server lets at most 24 requests (5 per sign-in) work with the database at once; the others wait without occupying a
worker thread and get `503` with `Retry-After` after 20 s. Every error answer carries the CORS headers, so the website
can show the real message. Starting and revealing a question can be repeated safely; the trainer's page does so by
itself and then says what really happened.

## Going back from 2.4.3 to 2.4.2

Deploy the tag `production-2.4.2-projector-20261214` (or **Rollback** in Render, frontend and backend). The database did not change.
Phones and trainer pages that are still open keep working: both sides accept the quality names of the other version.

## Going back to 2.4.2 without the projector window

Deploy the tag `production-2.4.2-20261214` (or **Rollback** in Render). Nothing else is needed: the one new column,
`assessments.projector_view`, is ignored by that version. Open projector windows then show that they are not connected.

## Going back from 2.4.2 to 2.4.1

1. In Render, open each service → **Events** → the last 2.4.1 deployment → **Rollback**; or deploy the tag `production-2.4.1-20261214`.
2. The database needs no restore: 2.4.2 only added one table and two columns, which 2.4.1 ignores.
3. 2.4.1 does not know the QR-Only scanner. If an assessment was created with it, run this once **before** going back:
   ```sql
   UPDATE assessments SET exam_settings = jsonb_set(exam_settings::jsonb, '{scanner}', '"privacy"')::json
   WHERE exam_settings ->> 'scanner' = 'qr_only';
   ```
4. Restore a backup only if data was really damaged, because a restore loses everything entered since.
