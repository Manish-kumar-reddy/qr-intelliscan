# QR IntelliScan: complete project guide

**QR IntelliScan by AI SAMRAT** is a full-stack workplace platform built around QR codes: employee identity,
attendance, classroom assessments answered by scanning, meeting rooms, help desk and system monitoring, with AI
assistance.

| Document | Read it for |
|---|---|
| This guide | What the system does, how it is built and how to run it |
| [SOURCE_CODE_MAP.md](SOURCE_CODE_MAP.md) | Where each screen's code lives, down to the function and line |
| [DATABASE_AND_API_GUIDE.md](DATABASE_AND_API_GUIDE.md) | Tables, constraints and all 318 API endpoints |
| [PROGRAMMING_CONCEPTS.md](PROGRAMMING_CONCEPTS.md) | The concepts used, each tied to real code |
| [TECHNICAL_VIVA.md](TECHNICAL_VIVA.md) | Questions and answers to prepare for the viva |
| [LIVE_DEMO_GUIDE.md](LIVE_DEMO_GUIDE.md) | Step-by-step demonstration script |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Cloud set-up (Render + Supabase), environment, backups |
| [../README.md](../README.md) | Full module reference and local set-up details |

---

## 1. Technology (verified from `requirements.txt` and `package.json`)

| Layer | Technology |
|---|---|
| Backend language and framework | Python 3, FastAPI, served by Uvicorn |
| Data access | SQLAlchemy 2 (ORM), Pydantic 2 and pydantic-settings for validation and configuration |
| Databases | SQLite locally; PostgreSQL 17 on Supabase in the cloud (psycopg 3 driver) |
| Security | PyJWT (HS256 tokens), bcrypt password hashing |
| QR and images | `qrcode` + Pillow (generate); native `BarcodeDetector`, zxing-wasm (Web Worker) and jsQR (decode in the browser) |
| AI | Google Gemini through `google-genai` (cloud, free tier); Ollama (local, optional); OpenAI supported in configuration |
| Spreadsheets | openpyxl (Excel import/export), defusedxml (safe XML parsing) |
| HTTP client | httpx (Supabase Storage, Ollama) |
| Frontend | React 19, React Router 7, Vite 8, Tailwind CSS 4 |
| UI libraries | framer-motion (animation), recharts (charts), lucide-react (icons), sonner (notifications), html-to-image (ID card export), Inter font |
| Hosting | Render (backend web service and frontend static site, free tier, Singapore) |
| Database and file storage hosting | Supabase (PostgreSQL and private Storage buckets, free plan) |
| Source control | Private GitHub repository; every push to `main` deploys automatically |
| Tests | pytest (backend, 593 tests on SQLite and PostgreSQL) |

## 2. Users and roles

| Role | What they do |
|---|---|
| Admin | Manages employees, company profile, users, rooms, settings; sees all reports; everything a trainer can do |
| Employee | Own QR identity and ID card; marks attendance by QR + GPS; books nothing |
| Trainer | Creates and runs assessments; manages rescans for own assessments; books rooms |
| Intern | Answers assessments by scanning; requests rescans; sees own results once released |
| Technical Support | Help desk tickets, System Health, incidents |

There is no public sign-up: an administrator creates every account. Roles are checked on the server for every
request.

## 3. Modules

1. **Employee QR identity:**
   - Each employee has a random QR token.
   - Scanning it opens a public verification page showing only approved fields.
   - ID cards can be downloaded.
   - Bulk import from CSV, Excel or Google Sheets, with validation and an import history.
2. **Attendance:**
   - Three IST windows by default: 10:00–10:30, 14:00–14:30 and 17:30–18:00.
   - The employee scans their own QR, and the browser's GPS position must be within the office radius (150 m by
     default).
   - Reports and CSV export.
3. **Assessments.** Each answer option has its own QR code, and interns answer by scanning. There are three
   delivery modes:
   - *Self-paced:* open between start and end.
   - *Live:* the trainer starts each question on a projector with a countdown.
   - *Timed:* questions open one after another automatically.
4. **Meeting rooms:**
   - Door QR codes and live status (available, reserved soon, occupied).
   - Booking with overlap protection in the database, My Bookings, and an AI room finder.
   - Cinema-style QR entry tickets verified at the door (Room Entry), with exits, end early and an entry log.
5. **AI features:**
   - wrong-option suggestions (Mode A);
   - full question generation with answer checking (Mode B);
   - company-profile update proposals that an admin approves;
   - an admin assistant;
   - a help assistant that answers only from the built-in help guides.

   Help-desk ticket triage (category, priority, team) uses keyword rules, not AI.
6. **Collect and share:** shareable forms and QR codes for collecting employee or intern details, with an approval
   step.
7. **Help desk and System Health:**
   - Tickets, notifications and feedback.
   - Health checks, error events and incidents with notes and reports.

## 4. What changed in this release

### 4.1 Assessment lifecycle
- The detail page shows only the buttons that make sense; the server decides them in `actions_for()`:
  - draft: **Edit**, **Publish**;
  - live, not started: **Run live**;
  - live, part done: **Resume live · 2/5**;
  - any active session: **Close assessment**;
  - ended: **Run again**, **View results**.
- A live session **closes itself** when its last question ends, so it no longer stays "Live" for ever. The status
  is the same everywhere, because every screen reads it from the server.

### 4.2 Projector window, floating preview and full screen
- **Open Projector View** opens a separate window that shows only the assessment. It has its own read-only key and
  cannot reach any private page or data. The trainer uses the rest of the application at the same time.
- A **small live preview** stays in a corner of every trainer and admin page while an assessment runs: drag it, resize
  it, hide it, or click it to open all controls. Closing or hiding any window never stops the assessment.
- Details: [MOBILE_EXAM_GUIDE.md](MOBILE_EXAM_GUIDE.md#projector-window-and-floating-preview-242).
- **Full screen** (one screen only): it covers the whole screen, and Escape leaves it.
- **End now** asks for confirmation in a dialog that appears above the projector view, then stops the timer and
  closes answers on the server.
- **−15 s / +15 s / +1 min** change the deadline on the server, which every phone follows.
- Buttons are disabled while a request is in flight, which prevents double clicks, and errors are shown.

### 4.3 Camera scanner (Lens style: highlight, then tap)
- **One component everywhere:** global Scan QR, answers, employee and intern attendance, room and ID codes, QR Tools.
  It opens full screen (the Fullscreen API, or the whole browser window where that is not allowed) and closes with
  the back button or Esc, releasing the camera.
- **Camera set-up:** the rear camera at up to 1920×1080 with continuous autofocus where supported; hardware zoom and a
  torch button when the phone offers them; a front/rear switch.
- **Multi-QR highlighting:** every code in view gets a white rounded outline and a dark pill with an icon and label
  (View Employee, View Intern, View Meeting Room, Select Answer A–D, Mark Attendance, a link's domain, View Text,
  Preview Content). A counter shows how many codes are visible. Nothing is opened or chosen until the user taps a pill.
- **Zoom:** pinch, trackpad pinch, mouse wheel or `+`/`−`; a small 1.0× indicator, double-click to reset. Outlines stay
  on the codes at every zoom level.
- **Shutter = freeze frame:** pauses the picture and decodes it thoroughly, so close or small codes can be tapped
  calmly; tap again to resume.
- **Three modes:** Attendance (own ID card recorded automatically, once, after GPS and server checks; others
  rejected), Assessment (tap an answer, confirm, submit) and General (tap routes straight to the profile, room,
  answer confirmation, link or text preview; never attendance).
- **Layout:** phones full screen; laptops a centred 16:9 modal over a blurred page, with an optional full-screen
  button.
- **Fallbacks:** Upload image (several codes → choose from a list) and a hardware Scanner (keyboard-wedge) tab.
- **Confirm screen (answers):** shows the assessment, session, "Question N of M", the question text, the option
  letter and text, the time left, and a final-answer warning. Cancel and Confirm. The server checks everything again
  on Confirm, and the success screen never shows whether the answer was right.
- **Safety and privacy:** detection runs on the device (native `BarcodeDetector`, otherwise zxing-wasm in a Web
  Worker); frames are never uploaded or stored. Pills never show tokens; unsafe schemes such as `javascript:` are
  blocked; web links open only after a separate click.

### 4.4 Rescans approved by staff
- **Requests:**
  - An intern who scanned the wrong code taps **Request rescan** and gives a reason.
  - A request is Pending, then Approved, Rejected, Expired, Used or Cancelled. There is only one open request per
    question.
- **Staff side:**
  - Staff see the intern, assessment, session, question, original answer, reason and time, and approve (with a
    time window if the question has closed) or reject.
  - Staff can also grant a rescan directly.
- **Rules:**
  - One extra answer for that intern, that question and that session only.
  - The score counts the latest answer.
  - The original answer, the approver and the times are kept.
  - Requests are refused or expire once results are released.
  - These rules are enforced by the server and the database, not only by the UI.

### 4.5 Reusable assessments (sessions)
- **Run again** (with the previous settings, or after changing any of them) creates a new, independent session with its own:
  - questions copied as a snapshot;
  - new QR codes;
  - timers and participants;
  - answers, rescans, scores and result release.

  Old QR codes are refused with a clear message.
- **Participants** can be all interns, chosen batches, programmes or individuals.
- **Sessions** history with a CSV per session; **Duplicate** creates an editable draft copy.

### 4.6 AI reliability
- **The reported failure ("1+1" returned HTTP 504, and the UI named a different model than the error).** The
  causes were:
  - Google's models were temporarily overloaded.
  - The fallback list had collapsed to one model, and when AI_MODEL overrode the primary, the default primary was
    left out.
  - The UI showed the configured model, not the one that answered.
- **Fixes:**
  - Simple arithmetic is now computed locally, instantly, with 2–10 unique options.
  - The fallback chain keeps every free-tier model.
  - Bounded retries with backoff.
  - Every response names the provider and model that really answered.
  - Inputs are kept on error.
- **Verified on the live site:**
  - "1+1" was answered locally in about 0.5 s.
  - A non-arithmetic question was answered by gemini-3.5-flash-lite in 2.4 s while gemini-3.8-flash was
    overloaded.

### 4.7 Performance (live server, warm, median of repeated requests)
| Request | Before | After |
|---|---|---|
| Admin dashboard | 15.7 s | 1.2–1.7 s |
| Users list | 1.4 s | 0.5 s |
| Attendance records | 1.6 s | 0.55 s |
| Assessment results | 2.4 s | 1.3 s |
| System health | 1.8 s | 1.0 s |

Initial JavaScript went from 358 kB to 165 kB gzip, and the logo from 235 kB to 53 kB. Start-up work fell from 25
statements to 5.

### Automatic onboarding delivery (December 2026)

- Approving a submitted employee/intern form creates the account with a sequential ID (`AISEMP1001`, `AISINT1001`;
  prefixes and start numbers configurable, concurrency-safe, numbers in use are skipped). The ID is the username.
- One welcome e-mail per person: name, ID, username, sign-in link, a single-use expiring activation link, and the ID
  card and credential slip as PDF attachments. Approval never depends on e-mail; failures are recorded and retried
  separately. E-mail only (Gmail API over HTTPS, free; Render free blocks SMTP) - see [EMAIL_SETUP.md](EMAIL_SETUP.md).
- Every employee profile and action menu keeps permanent account options: view username/ID, copy details, credential
  slip PDF, ID card PDF, e-mail/resend, copy activation link, new temporary password, activation status and e-mail
  history. Existing passwords are never shown or reset by viewing.
- Date of Joining (required on new form submissions, calendar picker, DD/MM/YYYY, editable by the admin before
  approval, printed on the ID card) and optional confidential Blood Group (never on public QR profiles, e-mails or
  slips). Existing employees keep their data; nothing is invented. Existing form links and QR codes are unchanged.

### Meeting-room entry tickets (December 2026)

- Every confirmed booking has a cinema-style QR ticket (*My Bookings → View QR Ticket*): logo, room, owner, purpose,
  slot, QR, validity, a live countdown, full screen, PNG and printable PDF, reissue and door history. The QR holds only
  a random token.
- **Room Entry** (admins, trainers, assigned operators):
  - choose the room;
  - scan continuously with the camera, or use a USB / Bluetooth scanner;
  - each ticket is checked on the server against the current booking and the server clock;
  - a big green or red result, then back to ready;
  - exits are recorded and never refused;
  - entry log with filters and CSV.
- **End meeting early** releases the room and invalidates the ticket. Re-entry is unlimited until the end. There is no
  no-show cancellation and no checkout.
- **Digital authorisation only:** no door is unlocked, nothing physical is simulated, and a scan is not proof of
  occupancy. See README, "Meeting-room entry tickets".

### Secure mobile assessments and live monitoring (December 2026)
- A second assessment mode: employees and interns take the whole exam on their phones, with autosave, a server clock
  and one attempt.
- Questions from a PDF: written from study material, or copied from an existing paper with its answer key.
- Assigned people who are signed in are taken to the exam or the scanner when the trainer starts.
- Page switches are recorded once each, with configurable warnings, limits and automatic locking.
- A live dashboard with warnings, individual termination, disqualification and restoration.
- PDF, Excel and CSV reports with original and official marks.

- **2.4.0:** groups and batches; participants in any combination with a fixed list at publishing; security levels with an
  assessment lock; a black screen on interruptions; monitoring through a whole QR session; suspected overlays and
  split screen with their own counters; optional live front camera with a face count on the phone; event review;
  a privacy scanner for QR assessments without camera picture or texts on the phone; required full screen; one QR
  code per question as the default for new QR assessments (the earlier format with one code per answer remains).

- **2.4.2:** a limit for suspected overlays (Circle to Search, floating windows), enforced by the server; joining after
  "Not now"; Run again with changed settings; a QR-Only scanner; "Scan first, reveal later" with an optional front camera;
  a separate projector window with only the exam, and a floating live preview on every trainer and admin page.
- **2.4.3:** camera quality that follows the phone and the connection (up to Full HD for one enlarged participant), with the really received
  size on the screen; scanning from greater distances; release and hide results in the assessment list; intern ID cards in royal purple.
- **2.4.4:** Reveal Question works again under load: a phone whose letters ran out of time no longer floods the server, the server
  never stands still when many requests arrive at once (it answers "busy" instead), and starting or revealing a question can be repeated safely.
- **2.5.0:** a fifth kind of assessment, **Projector Assessment — No QR**: question and answers only on the projector, only the
  letters (in each person's own order) on the phones, no codes and no rear camera; timed or untimed questions; the existing kinds are unchanged.
- **2.6.0:** two more kinds without codes: **Board Question — Mobile Shuffled Answers** (question on the board, the answer texts
  on the phones in each person's own order, scored by the answer itself) and **Board Question and Answers — Mobile Option Letters**
  (people wait, the trainer sees who is ready and reveals; question and answers on the board, only letters on the phones).
  Also: the answer page no longer starts the scanner (and the rear camera) for a moment before it knows that an assessment has
  no codes, and a heartbeat that arrives while the trainer deletes the assessment gets 404 instead of a server error.
- **2.6.1:** black-screen protection fix: a camera that keeps failing (busy, missing) and is tried again every few seconds no
  longer pauses the lost-focus check during each try; only a request that can show the browser's permission question does.
  And a front camera that another app keeps busy is now recorded as a camera interruption after the grace period: before,
  each try again (every 3 s) started the grace period over, so such an interruption was never recorded. A warning that the
  person has closed no longer comes back for a moment when a heartbeat was already on its way (it covered the exit dialog).
- **2.6.2:** Board Question — Mobile Shuffled Answers also shuffles the letters: every phone shows its own letters in its own
  order (for example C, A, D, B from top to bottom) instead of always A, B, C, D, so the letter of the correct answer differs
  from phone to phone. The order of the letters and of the answers stays the same after a refresh, and scoring still uses the
  answer itself. Other kinds are unchanged.

Details, limits and the device test list: [MOBILE_EXAM_GUIDE.md](MOBILE_EXAM_GUIDE.md).

## 5. Running it locally

```sh
# Backend
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp -n .env.example .env
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# Frontend (second terminal)
cd frontend && npm install && npm run dev      # http://localhost:5173
```

Demo accounts (`admin`, `employee`, `trainer`, `intern`) are created only when `APP_ENV=development`; see the README
for the development password. The cloud deployment does not use the development password.

Run the tests:
```sh
cd backend && .venv/bin/python -m pytest -q
```

## 6. The deployed system

| | URL |
|---|---|
| Website | https://qr-intelliscan-frontend.onrender.com |
| API | https://qr-intelliscan-backend.onrender.com |

```
Phone / laptop browser
   │  HTTPS
   ▼
Render static site (React build) ── /api/* rewrite ──►  Render web service (FastAPI)
                                                          │            │
                                          PostgreSQL ◄────┘            └────► Supabase Storage (private)
                                    (Supabase, session pooler)                 uploads copy
                                                          │
                                                          └────► Google Gemini (free tier, redacted text only)
```

Everything runs on free plans; no billing is enabled anywhere. The free web service sleeps after about 15 minutes
without traffic. The first request after that waits while it starts, and the site shows a "waking the server"
message. Open the site a minute before presenting.

## 7. Data and privacy rules followed

- The cloud holds dummy data only. Real employee records are not uploaded without the owner's approval.
- Secrets (database password, API keys, JWT secret, service-account file) live in Render's environment and the
  developer's macOS Keychain, never in Git or in the ZIP.
- Text sent to a cloud AI is redacted first. Tasks involving private data are disabled in the cloud.
- Before every schema change in the cloud, the database was backed up and the backup verified.

## 8. Known limitations

- **Camera on real phones:** not yet tested on a physical phone (see LIVE_DEMO_GUIDE.md, "Manual device checks").
  Behaviour (1–10 codes, tap-to-choose, zoom, freeze, confirm) was verified only in headless Chrome with a synthetic
  fake-camera feed. Safari, Firefox, trackpads and hardware scanners were not tested on real devices.
  - Torch and hardware zoom depend on the phone and browser. iPhone Safari usually offers neither, so the digital
    zoom is used.
  - iPhone Safari does not allow full-screen for a normal web page. The full-screen view then fills the browser window
    instead.
- **Room entry:** software only, with no door hardware or lock, and no physical unlocking. A granted scan is not proof
  of occupancy. Ticket display and the door console were tested in headless Chrome, with a synthetic camera feed and a
  simulated keyboard scanner, not on real phones, tablets or a physical USB / Bluetooth scanner.
- **Cold start:** after the free server has slept, the first request takes roughly 15–20 s or more.
- **Gemini availability:** Google's free models are sometimes all overloaded at once. The app then reports this
  clearly, and simple arithmetic still works locally.
- **Wording overlap:** the distractor filter rejects a wrong option that contains all of the correct answer's
  important words. For example, with the correct answer "In-order traversal", the option "Pre-order traversal" is
  rejected, because "in" is ignored as a common word. Write such options by hand if needed.
- **Location and devices:**
  - GPS can be spoofed. The geofence deters casual misuse but is not proof of presence.
  - Login throttling is kept in memory per server process.
