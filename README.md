# QR IntelliScan — AI-Powered QR Code Encoder and Decoder

**QR IntelliScan by AI SAMRAT** (AI Samrat Private Limited, https://aisamrat.com). "QR IntelliScan" is the product
name; AI SAMRAT is the company brand shown on every screen, ID card and public QR page. See section 3d.

QR IntelliScan is a full-stack workplace platform built around QR codes:

- **Employee QR identity:** public verification profiles and downloadable ID cards.
- **QR + GPS attendance:** three IST check-in windows with geofencing.
- **QR-answer assessments:** AI-generated questions, with each answer option carrying its own QR code.
- **Meeting rooms:** permanent door QR codes, availability, booking and an AI room finder.
- **AI assistant:** works with Ollama, Gemini or OpenAI.

| Layer | Stack |
|---|---|
| Backend | FastAPI, SQLAlchemy 2 on SQLite (WAL mode, foreign keys, triggers), PyJWT, bcrypt, `qrcode`, httpx |
| Frontend | React 19, Vite, Tailwind CSS v4, framer-motion, recharts, zxing-wasm + native BarcodeDetector + jsQR (QR scanning), sonner |
| AI | Ollama (free, local), Gemini (free tier) or OpenAI. Structured JSON output is validated, with automatic retries. |

---

**Documentation:**
- [Complete guide](docs/PROJECT_COMPLETE_GUIDE.md)
- [Source code map](docs/SOURCE_CODE_MAP.md)
- [Database and API](docs/DATABASE_AND_API_GUIDE.md)
- [Programming concepts](docs/PROGRAMMING_CONCEPTS.md)
- [Viva Q&A](docs/TECHNICAL_VIVA.md)
- [Live demo guide](docs/LIVE_DEMO_GUIDE.md)
- [Cloud deployment](docs/DEPLOYMENT.md)

## 1. Quick start (macOS)

Requirements: Python 3.11+, Node 18+ (20+ recommended), and optionally [Ollama](https://ollama.com) for free local AI.

```sh
# Terminal 1: backend
cd ~/Downloads/qr-intelliscan/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp -n .env.example .env          # -n keeps an existing .env
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

```sh
# Terminal 2: frontend
cd ~/Downloads/qr-intelliscan/frontend
npm install
npm run dev                      # http://localhost:5173  (LAN: http://<your-ip>:5173)
```

```sh
# Optional, Terminal 3: free local AI
brew install ollama
ollama serve &
ollama pull llama3.2
```

Once everything is running:

- Open http://localhost:5173.
- Interactive API docs are at http://localhost:8000/docs.
- To check the AI connection, go to **Settings → AI provider → Test connection**.

### Demo accounts (development only)

| Username | Role | Password |
|---|---|---|
| `admin` | Administrator | `Demo12345` |
| `employee` | Employee | `Demo12345` |
| `trainer` | Trainer | `Demo12345` |
| `intern` | Intern | `Demo12345` |

The demo intern (`intern`, "Demo Intern") has a complete purple intern ID card with an AISINT ID and its own QR
code; its college reads "Demo data - not a real person". Databases seeded before the Intern module had this account
as `student` / "Demo Student": it is renamed in place on start-up (same password, answers and history), and signing
in as `student` still works.

Demo data is seeded only when `APP_ENV=development`. All other accounts are created by an administrator; there is no sign-up page. In production the server **refuses to start** if any admin account still uses the demo password.

---

## 2. Architecture

```
qr-intelliscan/
├── backend/
│   ├── main.py                 # shim: uvicorn main:app
│   ├── app/
│   │   ├── main.py             # app factory, lifespan (schema → legacy import → seed), CORS, error format, SPA hosting
│   │   ├── config.py           # all settings (env / backend/.env)
│   │   ├── database.py         # engine, SQLite pragmas, booking-overlap triggers
│   │   ├── models.py           # relational schema with constraints and indexes
│   │   ├── security.py         # bcrypt, JWT, role guards, login throttling
│   │   ├── utils.py            # time zones, audit log, settings store, public URL / QR URL building
│   │   ├── routers/            # auth, users, employees, public, company, attendance, assessments, rooms, misc
│   │   ├── services/           # ai, qr, attendance, company, rooms, uploads
│   │   ├── migrate_legacy.py   # one-time import from the original prototype DB
│   │   ├── seed.py             # development demo data
│   │   └── manage.py           # CLI: create-admin, reset-password, list-users
│   └── tests/                  # pytest suite (593 tests, SQLite and PostgreSQL)
└── frontend/
    ├── vite.config.js          # /api and /uploads proxy, optional HTTPS
    └── src/
        ├── App.jsx             # routes, auth guard, role-based dashboards
        ├── lib/                # api client, auth/theme/config providers, hooks, formatters
        ├── components/         # UI kit, data table, dialogs, QR scanner, ID card, charts, layout
        └── pages/              # one file per screen, plus public/EmployeeProfile
```

### Key design decisions

- **Server time is authoritative.** The client never sends timestamps for attendance or answers. Times are stored as UTC and shown in IST (`APP_TIMEZONE`).
- **The database enforces the rules:**
  - Unique `(employee, date, window)` attendance records.
  - Unique `(intern, question)` submissions, so the first answer is final.
  - A `CHECK end > start` constraint on bookings, plus SQLite triggers that reject overlapping bookings even if application code is bypassed.
- **QR codes contain URLs, not data.** Codes have the form `{PUBLIC_APP_URL}/e|r|a/{token}`, so any phone camera opens the right page. Tokens are random, can be regenerated, and old links stop working when they are.
- **Answer QR codes never reveal correctness.** The client only learns the outcome after the trainer releases results.
- **Reported vs. registered headcount:**
  - *Reported* headcount is a company-profile field that admins (or approved AI proposals) can edit.
  - *Registered* headcount is always counted from active employee records.
- **AI never writes directly to the database:**
  - Company updates arrive as a proposal with a diff preview that an admin must approve, optionally after editing it.
  - Generated questions open in the editor for trainer review before they are published.
- **Every important action is written to the audit log** (Reports → Activity).

### Roles and permissions (enforced in the backend)

| Capability | Admin | Employee | Trainer | Intern |
|---|:-:|:-:|:-:|:-:|
| Manage employees, company, users, settings | ✔ | | | |
| AI company updates (propose / approve) | ✔ | | | |
| Create accounts, assign usernames / initial passwords / roles | ✔ | | | |
| Edit account details, reset passwords, deactivate accounts | ✔ | | | |
| Change own password | ✔ | ✔ | ✔ | ✔ |
| Mark own attendance (QR + GPS) | | ✔ | | |
| Attendance reports and CSV export | ✔ | | | |
| Create / publish assessments, live analytics | ✔ | | ✔ | |
| Groups & Batches (trainers: their own groups) | ✔ | | ✔ | |
| Live cameras of a proctored mobile exam (own assessments) | ✔ | | ✔ | |
| Monitor, warn, end attempts, disqualify / restore, reports (own assessments) | ✔ | | ✔ | |
| Answer assessments by scanning or in a mobile exam (when assigned) | | ✔ | | ✔ |
| View rooms, availability and the booking schedule | ✔ | ✔ | ✔ | ✔ |
| Scan a room's door QR | ✔ | ✔ | ✔ | ✔ |
| Book an available room | ✔ | | ✔ | |
| Modify / cancel **own** bookings, My Bookings history | ✔ | | ✔ | |
| Modify / cancel **any** booking | ✔ | | | |
| Create, edit, deactivate rooms; facilities; re-issue door QR | ✔ | | | |
| AI meeting-room assistant | ✔ | | ✔ | |

An optional **Technical Support** role sees technical tickets, System Health, sanitized logs and incidents only (see section 3c). Help & Support is open to every role.

There is **no public registration**. This is an internal corporate application, so every account is created by an
administrator (Settings → Users).

---

## 3. Modules and how to try them

> **Secure mobile assessments, questions from a PDF and live monitoring** have their own guide:
> [docs/MOBILE_EXAM_GUIDE.md](docs/MOBILE_EXAM_GUIDE.md) (trainer and participant steps, groups, security levels, live cameras, what monitoring can and cannot show, device test list).

1. **Employee QR identity:** sign in as admin, open Employees, and select a row.
   - Download the ID card as PNG or print it.
   - The QR code opens `/e/<token>`, a public mobile page that shows only approved fields, the company profile and live headcount.
   - Deactivating an employee makes the QR code return *"ID no longer active"*.
2. **AI company updates:** open Company → *Update with AI*.
   - Type an instruction such as *"We opened a Pune branch and are hiring 3 React developers"*.
   - Review the proposed changes, edit them if needed, then approve.
3. **Attendance:**
   - The three windows are 10:00–10:30, 14:00–14:30 and 17:30–18:00 IST, all configurable in Settings → Attendance.
   - The employee scans their own ID QR code; the server checks the window, working day, GPS accuracy and geofence.
   - A day is *full* when all three windows are recorded, *partial* when 1–2 are, and *absent* when none are.
   - Admin dashboards show daily, report and record views, with CSV export.
   - **Add an office location first:** Settings → Attendance → Add office, or set `OFFICE_LAT` and `OFFICE_LON`.
4. **Assessments:** the trainer creates an assessment.
   - Manual entry, *Mode A* (AI generates distractors for your question and answer) or *Mode B* (AI generates the full assessment).
   - **Mode A accepts any non-blank question and answer**, including short ones such as `2+3` → `5`, a single
     character, code, or a long paragraph. Choosing *N* options returns exactly *N − 1* distractors. The trainer's answer
     is kept word for word, and its position is shuffled on the server. Duplicates are removed after normalising case,
     spacing and numbers, so `5`, `5.0`, `05` and `+5` count as one answer, and any option that repeats the question is
     dropped. If the correct answer is a number, only numeric distractors are kept, and any gap is filled with near-miss
     values (±1, ±2, ×2, sign, place value). The trainer can edit every option, change which one is correct and set the
     question's timer before approving. The editor and the API both reject duplicate options. A question can have up to 10 options.
   - **Mode A works out what kind of question it is before writing distractors** (`backend/app/services/distractors.py`):
     - *Program output* (Java, Python, C, C++, JavaScript, SQL): distractors are other plausible **outputs** or that
       language's real errors, never alternative source code. For example, `System.out.print(10+"hi");` → `10hi` gives
       `hi10`, `10 hi` and `Compilation error`.
     - *Numeric* answers get numeric near-misses in the same unit and format.
     - *True/False* questions get the opposite answer.
     - *Conceptual* answers get alternatives of the same category and length.
     - Every candidate is checked: no code, no expressions, no filler, nothing that repeats the question, and no
       semantic duplicates (`5` vs `5.0`, `30cm` vs `30 cm`, `<class 'float'>` vs `float`). The reasons for any
       rejection are sent back to the model on retry. When the model is unavailable or too weak, deterministic
       fallbacks fill the gap; for program output that means concatenation variants, language errors and near-miss
       numbers.
   - **Delivery modes** (editor → *Delivery*):
     - **Timed · automatic (default).** Publishing, or reaching the scheduled start time, opens question 1. Each
       question closes at 00:00, its QR codes stop being accepted, and the next question opens at once. After the
       last question the assessment closes itself. A one-second server ticker drives this, so nobody needs to keep
       Run Live or a browser open, and every read and scan also re-checks the schedule. The trainer can *Close now*
       (the next question opens immediately) or adjust the time left (−15 s, +15 s, +1 min, or set an exact value).
       Interns see only the current question, with its circular countdown, "opens automatically in…" for the next
       one, and Submitted / Timed out / Completed statuses. Correct answers stay hidden until results are released.
     - **Timed · trainer starts each question.** This is the live console described below.
     - **Self-paced · no timer.** This behaves as before.
   - **Live timed questions.** Every question has its own countdown, which can be any value from 0:01 to 99:59 (no
     presets). Type minutes and seconds, or scroll the clock-style wheels with touch, mouse wheel, click or arrow keys.
     Set one question's timer, or *Apply to all*. Choose *Delivery → Live* in the editor, or open **Run live** on a
     published assessment.
     - The live console shows a circular countdown above the question and its QR options. QR codes stay covered until
       the trainer clicks **Start Question**.
     - At 00:00 the question closes automatically. The server rejects later answers with `409 time_up`, and answers to
       a question that has not started with `409 not_started`.
     - The console shows live response counts and participation, then the answer distribution, an optional *Reveal
       answer*, and **Next question**, whose duration can still be changed. The trainer can also *End now*, or *Reset*
       a question started by mistake if nobody has answered it.
     - Timing is server-authoritative. The server stores `opened_at` and `closes_at`, every response includes
       `server_now`, and each device corrects its clock offset (NTP-style midpoint, best round-trip wins). Trainer
       screens, projectors and intern phones therefore show the same remaining time, and refreshing the page cannot
       reset or extend a timer.
     - Interns see the live countdown on the assessment page and on the scan confirmation screen. The Submit button
       locks at 00:00.
     - Self-paced assessments behave as before until the trainer starts a question live.
   - The trainer schedules and publishes it, then prints the question sheet or uses Present mode, where each option has its own QR code.
   - **Adaptive QR presentation.** Present QR and Run Live share one component (`frontend/src/components/QrArena.jsx`
     plus `frontend/src/lib/qrLayout.js`).
     - The answer cards sit around a central column. The countdown is at the top of that column, the question number,
       question and instructions are in the middle, and progress is at the bottom.
     - The arrangement depends on the number of options: 2 on opposite sides, 3 as a triangle, 4 in the corners,
       5 in the corners plus bottom centre, 6 as three per side, and 7 or more computed.
     - The planner sizes each QR as large as the screen allows and picks the arrangement that maximises the smallest
       gap between any two codes. Cards never overlap and each code keeps a white quiet zone.
     - QR codes are never smaller than a scannable minimum. If the options cannot fit, they are split evenly across
       pages, using PageUp/PageDown or the arrows. Long questions and answers wrap or scale down.
     - This was checked at 1024×600, 1280×720, 1366×768, 1920×1080 and 3840×2160 with 2–10 options.
   - Interns scan an option using the Scan page, the camera, an image upload or a keyboard-wedge scanner. The answer is confirmed, and the first submission is final.
   - **Lens scanner (tap to choose).** The scan page opens a full-screen camera that finds every QR code in view.
     - Each code gets a white rounded outline and a floating pill, for example **Select Answer A**, **Select Answer B**.
     - Nothing is opened, selected or submitted on detection. The intern taps the pill of the answer they want, sees a
       confirm screen with the question, letter, option text and time left, and only **Confirm** submits.
     - Pinch, trackpad pinch or the mouse wheel zooms; the shutter freezes the frame so close codes are easy to tap.
     - An uploaded photo with several codes shows a list to choose from.
     - Answers to expired or not-yet-open questions are still rejected by the server, and the first answer is final.
   - **Three scanner modes.** On the Attendance page the user's own ID card is recorded automatically (GPS, server
     time, window, geofence and duplicates checked on the server; green tick, then the camera closes); other cards are
     labelled "Not your ID card". The **Scan QR** button routes a tapped code straight to its destination (profile,
     room, answer confirmation; links in a new tab) and never records attendance. On laptops the camera is a large
     centred window with an optional full-screen button; phones use full screen.
   - **One scanner everywhere.** The same Lens scanner is used by the global **Scan QR** button, employee and intern
     attendance, assessment answers, meeting-room and ID codes, and **QR Tools**. Detection runs on the device
     (native `BarcodeDetector`, otherwise zxing-wasm in a Web Worker, with jsQR as the last resort); no camera frame
     is sent to the server or to any AI service. Pills never show tokens or private data; `javascript:`, `data:` and
     similar links are blocked, and web links are never opened automatically.
   - The trainer sees live results, refreshed every 5 seconds, then releases results to interns.
5. **Meeting rooms:** each room has a permanent door QR code at `/r/<token>`, showing live status and today's schedule.
   Scanning it when signed out opens the sign-in page and returns to the room afterwards.
   - **Admins and trainers** book rooms from the room list, the timeline (click an empty slot), the room page, or the
     AI room finder. The booking dialog shows the room's booked times for the chosen day and warns about overlaps live.
   - If a slot is taken, the server returns the clashing booking's time range and who booked it, the **next free slot**
     of the same length, and other rooms free at that time. Each is one click away in the dialog.
   - Trainers see **My Bookings** (upcoming / past / cancelled) and can modify or cancel only their own bookings.
     Admins can modify or cancel any booking. Employees and interns can view availability only.
   - Every booking records the booker's name and role. Creation, modification and cancellation are written to the audit log.
   - The *AI room finder* understands requests such as *"room for 8 people with a whiteboard tomorrow 3–4pm"*.
6. **User accounts:** go to Settings → Users → *Add user*.
   - The admin sets the role, username, e-mail and initial password (a *Generate* button creates a strong one).
   - Creating an **employee** account automatically creates the employee record with a unique employee ID
     (`EMP-####`, or a custom one) and a unique QR token for the ID card, public profile and attendance.
   - **Existing employees without a login** (shown as *No account* in the Employees table) get one from the row's
     **⋯ → Create login account** menu, from the employee drawer, or from Settings → Users → Add user →
     *Existing employee*. This only links a new login to the existing record: the employee ID, QR code, ID card and
     attendance history are unchanged, and no duplicate employee is created. An employee who already has a login is
     never offered a second one.
   - Admins can edit details and roles, reset passwords and deactivate or reactivate accounts. The last active admin
     cannot be removed.
   - Users change their own password under **Account**; this signs out their other devices.
7. **AI Assistant:** a single prompt that routes to company updates or room search.
8. **QR Tools:** encode any text or URL into a QR code (PNG download), and decode or resolve scanned codes.

### AI question generation (Mode B): exact counts, checked answers

Ask for up to 30 questions with 2 to 10 options. The editor shows live progress, for example *"3 of 5 questions
generated — generating remaining 2"*, and has a **Stop** button.

- **Batches**: questions are generated 4 to 8 at a time (fewer per batch when there are many options). Each batch
  asks for one spare question.
- **Checks on every question**:
  - text, answer and explanation are present;
  - the options are distinct and meaningful;
  - it is not a duplicate of an accepted question or of one already in the draft.

  Formulas are compared symbolically. `O(V)`, `O(E)`, `O(V+E)`, `O(V^2)`, `O(V*E)` and `O(E log V)` are all
  different options, while `O(E+V)`, `o(v + e)` and `O(V²)`/`O(V^2)` are recognised as the same as their
  counterpart.
- **Repair**: a question short of options or explanation gets one batched repair request. Options are never padded
  with filler.
- **Independent answer check**: a second request solves each question without seeing the answer key. A question is
  rejected if the solver picks another option, if another option is also correct, or if it is ambiguous or its
  explanation is wrong.
- **Replacement**: rejected questions are replaced by **new** questions on the same topic and difficulty. Accepted
  questions are never regenerated.
- **Limits**:
  - the number of requests (3 × batches + 6) and the total time are bounded;
  - short free-tier waits are respected, never by switching to a paid plan;
  - if the limits are reached, the valid questions are kept and **Generate remaining N** adds the rest without
    duplicates.
- **API**:
  - `POST /api/assessments/ai/generate/jobs` starts a job, `GET /api/assessments/ai/generate/jobs/{id}` reports its
    progress, and `POST /api/assessments/ai/generate/jobs/{id}/cancel` stops it;
  - `POST /api/assessments/ai/generate` waits for the full result;
  - `python -m scripts.qgen_live` runs real Gemini generation of 5, 10, 20 and 30 questions.

### Projector layout for live questions

The live stage (**Run Live**) and **Present** are designed for classrooms where interns sit far from the screen.

- **Open Projector View** opens a separate window with only the assessment. This is the way to use a projector; see
  [Projector window and floating preview](docs/MOBILE_EXAM_GUIDE.md#projector-window-and-floating-preview-242).
- **Full screen** shows the control page's own stage in full screen, for a laptop without a second screen. Press
  **Exit** or Esc to leave.
- **Answer text** is bold and high-contrast, about 28–32 px depending on the screen (31 px at 1920×1080, 32 px
  at 4K). Text wraps across lines and is never truncated. Code answers use a monospace font and keep their line breaks.
- **Beside QR** cards: each card is as wide as its answer needs. Every QR code is the same size, the codes sit on the
  outer edges with as much space between them as possible, and the timer is smaller than before.
- **Answer list** shows letter-only QR cards around the screen, with the full answers in a large list in the centre.
  This suits long theory, maths or code answers.
- **Auto** (the default) uses Beside QR when every answer fits in at most 4 lines at a readable size. Otherwise it
  uses Answer list, and splits the options over pages only as a last resort. The choice (Auto / Beside QR /
  Answer list) is shown in the stage header and saved per browser.
- Works with 2 to 10 options. Tested at 1024×768, 1280×720, 1366×768, 1920×1080 and 3840×2160.
- Timing, question order and scoring are unchanged.

### 3d. Company profile & AI SAMRAT branding

**One company profile is the single source of truth** (table `company_info`, row 1; managed on the **Company** page,
administrators only). Every public employee and intern QR page reads it live, so a change appears on every existing
QR code at once. No QR token is regenerated, and printed cards stay valid.

- **Verified data.** The active profile was replaced with public information copied from the official website
  (https://aisamrat.com), with the source of each field recorded in
  `backend/app/assets/brand/company_profile.json`. Fields that the website does not publish are left empty for an
  administrator to fill in: contact phone, employee count and any office other than Bengaluru. Nothing is invented.
- **Fields:**
  - identity: name, legal name, tagline, overview, mission and vision;
  - website, careers page, official e-mail and phone, headquarters;
  - locations: label, address and an optional Google Maps link;
  - services, products, current openings (the number is optional) and official social links.
- **Public visibility:**
  - Each section can be hidden from the public QR page (Edit profile → *Public QR profile*).
  - Empty sections are never shown.
  - The employee count is private until an administrator turns on *Show employee count publicly*.
  - Placeholder values (example.com, `*.test`, localhost) are never published.
- **Preview before publishing:**
  - *Edit profile → Preview* renders the exact public view of the unsaved draft (`POST /api/company/preview`).
  - *Public preview* shows what is live now.
- **Audit history.** Every manual edit, logo change, approved AI proposal and profile import is in *Change history*,
  with the field-by-field before and after values and who made the change (`GET /api/company/history`).
- **AI updates** still work and still need administrator approval. They can also set the mission, vision, legal name
  and careers page.
- **Directions.** Each location has a *Get directions* button: a plain Google Maps link that opens in a new tab.
  There is no map API, no API key and nothing is loaded until it is tapped.

**Branding (one central component).**

- The logo images are part of the company profile. There are three slots:
  - *Logo* for light backgrounds;
  - *Logo on dark* for dark mode, the sign-in panel and the navy ID card header;
  - *Icon* for the favicon and the collapsed navigation.
- Each slot holds either an official image bundled in `backend/app/assets/brand/` or an image uploaded on the Company
  page.
- Uploads must be PNG, JPG or WebP, at most 5 MB, at least 32 px and under 30 megapixels. The image is re-encoded
  from its pixels, keeping transparency and its aspect ratio. Larger images are scaled down proportionally, never
  stretched or cropped.
- *Official* restores a bundled image. *Remove* shows the company name instead.
- All screens read the images from `/api/public/branding/<logo|logo-dark|icon>.png?v=<content hash>`. The frontend
  uses `components/Brand.jsx`: `BrandLogo`, `BrandIcon`, `Wordmark` and `PrintBrand`. The logo therefore appears in
  the same way on:
  - the sign-in page, navigation, all dashboards and the loading screen;
  - public QR and onboarding pages, and Help & Support;
  - the projector headers (assessment presentation and live session);
  - room door posters, printed assessment sheets and credential slips;
  - ID cards, both on screen and as the PNG download, print and bulk A4 PDF;
  - the favicon.
- The colour theme, typography and light and dark modes are unchanged.
- The icon is the head mark from the official white logo, extracted at full resolution on a transparent square.
  Replace it on the Company page if a different official icon is preferred.

**Public QR profile privacy (`/e/<token>`, works without signing in).**

- Shown: photo (or initials), name, employee ID, designation, department, verified status and only approved
  professional contact details.
- Never shown: personal phone, attendance, login details or credentials.
- Personal mailboxes (Gmail, Outlook, Yahoo, iCloud, …) are hidden even when *Show work email* is on. An
  administrator must tick *This personal address is approved for public display* in the employee editor.
- An employee is shown as verified only while both the employee record and any linked login are active. Otherwise
  the page says *"ID no longer active"*.
- Fixed: the profile photo was partly covered by the banner. It now sits above the banner.

**Photos.**

- Administrators can upload, replace or remove an employee photo in the employee editor (`DELETE
  /api/employees/{id}/photo` is new).
- For an approved onboarding submission (employee or intern), the photo can be replaced or removed from the
  submission panel (`POST/DELETE /api/collect/submissions/{id}/profile-photo`).
- QR codes and IDs never change.
- People without a photo get a clean initials avatar everywhere.

**Applying the verified profile to another database** (dry run first; back up before applying):

```sh
cd backend && source .venv/bin/activate
python -m app.manage apply-company-profile          # shows the field-by-field diff, changes nothing
python -m app.manage apply-company-profile --yes    # applies it and writes an audit-log entry
```

A brand-new database starts from this verified profile automatically. The demo seed no longer invents company
details.

### 3c. Help desk, system monitoring and incidents

**Help & Support** (sidebar → Support, every role) has six tabs:

- **AI assistant:** describe a problem in your own words. The assistant finds the matching built-in guides and the README, then answers with Gemini's free tier. If Gemini is overloaded or out of quota it falls back to the local Ollama model, and if neither works it answers from the guides directly; the answer always says which one was used. Personal data, passwords and GPS coordinates are removed before anything reaches an AI. Instructions hidden in a message are treated as text. After each answer it asks **"Did this solve your problem?"**; **No** prepares an editable ticket draft, and nothing is sent until the user presses *Send ticket*.
- **Raise a ticket:** subject, description, category, area, priority, an optional assessment, and up to 10 private screenshots (PNG, JPG or WebP, 5 MB each). Screenshots are re-encoded and their metadata removed. Sanitized technical details (page, app version, browser, recent request IDs) are attached and shown to the user before sending. A live preview says who will receive the ticket.
- **My tickets:** follow, reply, add screenshots, confirm a fix, reopen, and rate the support (1–5).
- **Guides & FAQ:** searchable FAQs, role guides and troubleshooting (attendance, GPS, QR, assessments, timers, rooms, onboarding, Google Sheets and Forms, ID cards, login and passwords), plus plain-language error codes.
- **Feedback:** feedback with a star rating, and feature requests. Administrators review them and can reply.
- **Notifications:** in-app only. The bell in the header shows the unread count. **No e-mail or SMS is sent.**

The **sign-in page** has *Need help signing in?*: a public FAQ and a request form for the administrators. The form refuses messages that contain a password, is rate-limited, has a bot trap, and gives the same answer whether or not the account exists.

**Ticket statuses:** Open → Assigned → In progress ⇄ Waiting for user → Resolved → Closed (by the requester's confirmation), or Reopened.

**Automatic routing** (an administrator can override it):

| Ticket is about | Goes to |
|---|---|
| Accounts, passwords, employee details, attendance corrections, meeting rooms | The least busy administrator |
| An assessment | The trainer who created it (otherwise an administrator) |
| Bugs, crashes, server, database, Google and AI integrations | Technical Support (administrators when no Technical Support account exists) |
| General "how do I…" questions | The AI assistant answers on the ticket first; a reply of "still need help" hands it to an administrator |

Technical tickets about the same failure are grouped under one **incident**: the same request ID, an open incident in the same area within 24 h, or two or more reporters within 2 h. Each ticket keeps its own conversation. A double-clicked *Send* creates one ticket, because the browser sends an idempotency token.

**Support desk** (`/support`):

- **Administrators:** statistics (totals, open, assigned, in progress, critical incidents, average resolution and first-response time, frequent problems, breakdowns by category, role and team, staff workload, automatic-recovery statistics, satisfaction), the full queue with filters, CSV and Excel export (no message contents), assignment override, escalation, private notes, an audit trail, and feedback review.
- **Trainers:** tickets about their own assessments.
- **Technical Support:** technical tickets.

#### Technical Support role

An optional role (`tech_support`). Only an administrator can create it: Settings → Users → Add user → role *Technical Support*.

- **Can see:** technical tickets, System Health, sanitized errors and logs, incidents, diagnostics, AI bug analysis, developer reports and the resolution history.
- **Cannot see (blocked in the backend):** employee records and other personal data, attendance (no viewing or changing), assessment answers and marks, passwords, users, company settings and room management.

Without a Technical Support account, technical tickets go to the administrators.

#### Error detection and automatic recovery

- **Detection and capture:**
  - The backend gives every request an ID (`X-Request-ID`, shown to users as a reference) and writes structured, sanitized JSON logs to `backend/logs/app.jsonl` (5 MB × 5, rotated).
  - Unhandled exceptions return a clean `500` with the reference and are stored as error events with a sanitized stack trace, the app version and the occurrence count.
  - In the browser, a React Error Boundary shows a recovery screen (*Try again*, *Reload page*, *Report problem*) instead of a blank page. `window.onerror`, unhandled promise rejections, network failures, timeouts and proxy 502/503/504 responses are reported to `/api/support/client-errors`, deduplicated and rate-limited.
- **Grouping into incidents:** errors are fingerprinted (category, module, normalized message, last code frame). A crash, a database failure or a failed recovery opens an incident at once. Timeouts, network, Gemini, Google and 5xx errors open one only when they repeat (for example 3 in 15 minutes). An incident marked resolved reopens automatically if the same error comes back.
- **What is retried, and how:**
  - Read-only page requests (GET) are retried twice with a growing delay.
  - Google Sheets reads are retried 3 times on 429, 5xx and timeouts.
  - Gemini falls back through the free-tier model chain, then to the local Ollama model.
  - Every retry is recorded as a recovery event. If it still fails it is recorded as "gave up", an incident is opened and the administrators and Technical Support are notified.
- **What is never done automatically:**
  - Writes (attendance scans, answers, bookings, accounts) are never retried by the browser, and the database also rejects duplicates.
  - Nothing modifies source code, deletes records, resets passwords, changes attendance or marks, or "repairs" the database.
- **Retention:** error events are kept for `ERROR_RETENTION_DAYS` (30). Screenshots of closed tickets are deleted after `SUPPORT_ATTACHMENT_RETENTION_DAYS` (180).

#### System Health (`/system`, administrators and Technical Support)

Every status is measured; none is assumed. The background checks run every `HEALTH_CHECK_INTERVAL` seconds, and *Run diagnostics* runs them all at once.

- **Statuses:** Operational, Degraded, Unavailable, Not configured or Unknown.
- **What is checked:**

  | Component | Check |
  |---|---|
  | Frontend | HTTP fetch of the app page |
  | FastAPI | — |
  | SQLite | `SELECT 1`, `PRAGMA quick_check`, write-lock probe |
  | Gemini | Last real outcome; a live request only when you switch it on (1 free-tier request) |
  | Google Sheets / Forms | Service-account token |
  | QR | Render a code and decode it again |
  | Storage | Write, read and delete a file; free disk space |
  | Background tasks | Heartbeat of the background tasks |
  | Independent monitor | The monitor's heartbeat |
- **Also shown:** uptime, availability over 24 h, last successful check, request count, error rate, p50 and p95 response times per endpoint group, and incidents per day.
- **Tabs:** Incidents, Errors (with sanitized stack traces), Logs, Recovery history, Monitor.
- **Downloads:** a system diagnostic report (Markdown). You can also open a technical ticket from here.

#### Bug-resolution workflow

1. An incident is opened, either automatically or by hand from an error or a ticket.
2. **Analyse with AI** (Gemini free tier, sanitized evidence only) gives a summary, the *suspected* root cause, the affected module, severity, troubleshooting steps, a possible code-level fix, verification tests, confidence and limitations.
   - It never runs commands or changes code.
   - The result is stored as **suspected**. In the live test it named a file that does not exist, so verify its suggestions before acting on them.
3. **Developer report** downloads `INC-xxxx-diagnostic-report.md`: environment, frequency, sanitized samples, the AI analysis and the timeline. Attach it to your IDE or AI coding assistant.
4. Fix the code in the repository, add a regression test, run `pytest` and `npm run build`, and deploy.
5. Record the **verified root cause**, **resolution notes**, **fixed version** and **verification evidence**, then move the incident to *Resolved*.
   - The API refuses to resolve without the notes, the version and the evidence. An AI suggestion alone never resolves an incident.
   - Linked tickets then move to *Resolved* and their requesters are asked to confirm.
   - Users who hit the error are told it was fixed.
6. If the error returns, the incident reopens automatically.

#### Independent monitor (`backend/monitor`, standard library only)

A separate process that keeps working when the API is down.

- It checks `GET /api/health/ready` (API + database) every 30 s and declares an outage after 3 failed checks.
- It then restarts the API through a restart command, at most 3 times in 30 minutes, with a 2-minute cooldown and a 20 s grace period. After that it **gives up** and asks for manual action, instead of looping.
- Its state and events are stored in `backend/monitor_data/` (`MONITOR_DIR`), outside the database, so outages are recorded even when the database is down. The API imports them into the recovery history and incidents when it is back.

```sh
cd backend
.venv/bin/python -m monitor check        # check the API once
.venv/bin/python -m monitor start        # run in the background (from this terminal session)
.venv/bin/python -m monitor status       # state, heartbeat, restarts
.venv/bin/python -m monitor events       # recent outages / restarts / recoveries
.venv/bin/python -m monitor stop
# macOS: start at login with launchd (the API agent is started by launchd; restarts go through the monitor's limits)
.venv/bin/python -m monitor install --with-backend --port 8000
.venv/bin/python -m monitor uninstall
```

> **macOS privacy (important):** programs started by launchd cannot read **~/Downloads, ~/Desktop or ~/Documents**. Tested: the API process hung forever on its first file read. `monitor install` therefore refuses to install from those folders. Move the project, for example to `~/qr-intelliscan`, before installing. Alternatively, give Python Full Disk Access and add `--allow-protected-folder`.

**Production on Linux:**

- Run the API and the monitor as two `systemd` services. Give the API service `Restart=on-failure` with `StartLimitBurst`, or start the monitor with `--restart-cmd "systemctl restart qr-intelliscan"`.
- Put both services behind the HTTPS reverse proxy (section 6).

**What the monitor cannot do:**

- It runs on the same computer, so it cannot report or recover anything if that computer shuts down, sleeps, loses power or loses its internet connection.
- For that you need an **external** check from another machine or service that calls `https://<your-host>/api/health/ready` and alerts you. A second computer running `python -m monitor run --restart-cmd none --url https://<host>/api/health/ready` works; free uptime checkers also exist.
- No paid monitoring service is configured or required.

### 3b. Collect & share details (employees or interns)

**Employees → Bulk import & onboarding → Collect & share** (admin only). Choose **Employees** or **Interns**.

- **Blank templates**: Excel (with an Instructions sheet) and CSV for the chosen audience. Share them as a file on
  devices that support it (**Share file…**), or as a download link by WhatsApp, e-mail or copy. Blank templates contain
  no data; the link is `/api/public/templates/{employee|intern}.xlsx`.
- **Forms**: each form has its own unguessable link and a QR code. You can share them by:
  - WhatsApp (`wa.me`) or e-mail (`mailto:`);
  - **Copy link**;
  - **Download QR** (PNG);
  - **Share…**, the phone's own share sheet, offered only on HTTPS.
- **Form settings**: each optional field can be Required, Optional or Hidden; the fields needed to create the account
  are always required. You can also set a **deadline** and a **maximum number of responses**.
- **Google Forms**:
  - Paste the Google Form **responder** link (`…/viewform` or `forms.gle`) to share it with its own QR code. The
    `/edit` link is refused, because it would expose every response.
  - Optionally link the response Google Sheet. **Read Google responses** then queues new answers for approval. This
    needs the service-account connection (see [docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md)).
- **Built-in form** at `/f/<token>`: works without Google, is mobile-first, has a dark and a light theme, and never
  asks for a password. Respondents get a reference number. They never see anybody's details, including their own
  after submitting.
- **Review**:
  - Received, Pending, Approved and Rejected counts, plus **Possible duplicates**: the same e-mail, phone or roll
    number in another submission, or an existing account or employee.
  - Edit, reject (with an internal note) or restore a submission. Export submissions to Excel or CSV
    (formula-safe).
  - **Add filled templates** turns returned files into pending submissions. Identical rows are not added twice.
- **Approval** is the only step that creates anything:
  - Each approval is re-checked on the server. Existing records are never overwritten; a clash is left pending with
    its reason.
  - The **role comes from the form's audience**. Respondents cannot choose a role; fields such as `role` are
    ignored.
  - It creates a username, a 16-character temporary password (shown once, stored only as a bcrypt hash, must be
    changed at first sign-in, expires in 7 days) and a QR identity: **EMP-xxxx** with the employee profile QR, or
    **STU-xxxx** with an intern ID QR at `/s/<token>`.
  - An intern ID shows only name, program, batch, institution and intern ID. It never shows e-mail, phone or roll
    number.
  - Download QR codes and ID cards (PNG plus an A4 print PDF) for a form's approved people. You can issue a new
    temporary password later.
- **Link control**: **Close** stops new responses, **Reopen** resumes them, and **Revoke link** issues a new link so
  the old link and any printed QR stop working. **Delete** removes a form and its submitted details; approved
  accounts remain.
- **Privacy and abuse protection**:
  - Submissions are visible to administrators only.
  - Audit entries contain no personal details, and no IP address for public submissions.
  - Submitted details are never sent to any AI provider.
  - A hidden honeypot field filters bots, and each address may send at most 30 submissions per form per 10 minutes.
    The limit is generous because a classroom on one Wi-Fi shares one address.

Phones open shared links only if the address is reachable from them. In development, links use this computer's LAN
IP (for example `http://192.168.x.x:5173/f/…`), so phones must be on the same Wi-Fi. For links sent over WhatsApp
or e-mail to people elsewhere, set **PUBLIC_APP_URL** to the HTTPS address (section 6). The phone's share sheet and
the clipboard API need HTTPS; on plain-HTTP LAN addresses the app falls back to WhatsApp, Email and a copy method
that works without HTTPS.

#### Profile photos, Branch and ID cards

- **Photo field (employee and intern forms).** In **Form settings**, *Profile Photo* can be Required, Optional or
  Hidden. The default is Optional.
  - Respondents tap **Take photo** to open the phone camera, or **Choose photo** for the gallery. They can then crop
    it to a square (drag and zoom), preview it, and replace or remove it.
  - Accepted formats are JPG, PNG and WebP, up to 5 MB (checked on the original file).
  - A tick box lets the respondent choose whether the photo appears when someone scans their ID QR code.
- **The server checks every photo.**
  - It decodes the real image content, so a renamed file is refused whatever its extension.
  - It refuses images over 40 megapixels or under 96 px.
  - It rotates the photo according to the camera orientation, then removes **all metadata** (EXIF, GPS, camera
    model, ICC).
  - It stores a 600 × 600 JPEG.
- **Pending photos are private.**
  - They are stored in `PRIVATE_UPLOAD_DIR` (default `backend/private_uploads`), which is never served under
    `/uploads`. Only administrators can view them, through the API.
  - In the submission dialog, the admin sees the photo and can **replace** it (camera, gallery or crop) or
    **remove** it. They can also override the public-photo choice.
  - On approval, the photo moves to the profile and the private copy is deleted. Rejected or deleted submissions
    take their photos with them.
- **Where the approved photo appears:**
  - the profile, the digital ID card, the downloaded PNG and printed card, the ID-card ZIP and print PDF;
  - the employee directory, with a *Photo* link column in the export;
  - the public QR page, but only when *Show photo* is on (Employees → Edit → Public profile, or the submission
    toggle).
  - People without a photo keep the initials avatar.
- **Photo update requests.** Employees can send a new photo from **My ID card → Profile photo**. Administrators
  approve or reject it under **Collect & share → Photo update requests**. The employee ID, QR token and printed
  QR code never change.
- **Branch.** Branch is hidden by default on new forms. When an admin sets it to Optional or Required, it becomes a
  dropdown of the configured office locations: the Company page branches plus the active Attendance offices.
  - Existing branch data and columns are untouched.
  - Excel, CSV and Google imports still accept any branch text.
- **ID card website.** Cards print the website from the Company page. Empty or placeholder addresses such as
  `www.example.com`, `localhost` or `*.test` are not printed; only "Scan to verify" is shown. Set your real
  website on the Company page.

### 3a. Bulk employee import & automated onboarding

Open **Employees → Bulk import** (admins only). The wizard has six steps: source → upload or connect → map columns →
preview and validate → approve → summary. **Nothing is saved until you approve.** Employee data is processed
deterministically and is **never** sent to Gemini, Ollama or any other AI.

- **Sources**
  - CSV (`.csv`) and Excel (`.xlsx`) files, with drag and drop. The limits are 5 MB and 1,000 rows per file.
  - Google Sheets, through a read-only service account.
  - Google Form responses, through the form's response sheet.
  - Manual *Add employee* still works.
- **Templates**: *CSV template* and *Excel template* downloads include sample rows. The Excel file also has an
  *Instructions* sheet listing mandatory fields (Full Name, Email Address, Designation, Department) and optional
  fields (Phone Number, Branch, Joining Date, Employee ID, Username, Profile Photo).
- **Column mapping**:
  - Columns are matched automatically, including Google Form question titles: *Name → Full Name*,
    *Mobile → Phone Number*, *Job Role → Designation*, *Dept*, *DOJ* and so on. Every match can be changed.
  - A date-order option (DMY or MDY) resolves ambiguous dates. Excel dates and phone numbers stored as numbers are
    read correctly.
- **Validation**
  - Each row is checked for:
    - missing mandatory fields
    - invalid e-mail addresses, phone numbers and dates
    - duplicate Employee IDs, e-mail addresses and usernames, both within the file and against the database
    - e-mail addresses already used by a trainer, intern or admin login
    - spreadsheet formulas
    - unsupported or corrupted files
  - The preview is searchable and filterable. It shows the exact reason for each error, highlights the invalid
    cells, and lets you edit any value in place; the row is re-validated as you type.
  - Summary counts: total, valid, duplicates or existing, invalid, and ready to import.
- **Approval** runs in **one database transaction**. If anything fails, nothing is saved. For each new employee it
  creates:
  - the profile, with an `EMP-xxxx` ID if none was given
  - a unique username
  - a 16-character temporary password from a CSPRNG, bcrypt-hashed in parallel
  - an employee-role login linked to the profile
  - a permanent QR identity and a digital ID card

  The company headcount stays consistent.
- **Credentials**
  - Temporary passwords are shown **once**, on the summary page. You can print individual slips or copy each
    password.
  - Plain-text passwords are never stored or logged, and the import history never contains them.
  - New employees **must change the password at first sign-in**. Until then, every other API returns
    `403 password_change_required`.
  - Temporary passwords expire after 7 days. *Issue temporary password* on an employee creates a new one.
  - There is still no public registration.
- **Existing employees** (matched by Employee ID or e-mail) are never overwritten automatically. For each one you
  choose:
  - *Skip*
  - *Update details*: empty cells never erase data
  - *Create & link login*: only if the employee has no account
  - *Update + link*

  Employee IDs, QR codes, attendance history and existing credentials are always preserved. Re-importing the same
  file creates no duplicates.
- **Bulk actions**:
  - QR codes as a ZIP
  - ID cards as a ZIP of PNGs plus a print-ready A4 PDF with 9 cards per page
  - the employee directory as CSV or Excel
  - the import summary
  - rejected rows with their errors, ready to fix and re-import
  - import history: who imported, when, from which source, and how many rows were created, updated, linked,
    skipped and rejected (also written to the audit log)
- **Exports are formula-safe**: CSV cells starting with `= + - @` get an apostrophe prefix, and Excel cells are
  written as literal text.

**Google Forms workflow**

1. Run `docs/google-form-setup.gs` in <https://script.google.com>. It creates the form (with no password question)
   and a private response sheet.
2. Send the form to new employees. Submitting it **does not** create an account.
3. Import the response sheet, either through Google Sheets or by downloading it as CSV or Excel. Review every row,
   then approve.

**Connecting Google Sheets and Google Forms**: see **[docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md)** for the
step-by-step guide. In short:

1. Create a Google Cloud project (no billing) and enable the Sheets API, plus the Drive API if you want photos.
2. Create a service account with no roles, and download a JSON key.
3. Save the key as `~/.config/qr-intelliscan/service-account.json` with `chmod 600`. That is the default location,
   so `.env` needs no change. Otherwise set `GOOGLE_SERVICE_ACCOUNT_FILE`.
4. Share each sheet with the service account's e-mail as **Viewer**. Sheets never need to be public. Access is
   read-only, and the app never writes to Google.
5. Check the connection:
   - `python -m scripts.sheets_check "<sheet link>" --approve` signs in to Google for real, reads the sheet,
     validates it, and runs the whole approval on a **throwaway copy** of the database;
   - in the wizard, *Test connection* does the same checks interactively.

`docs/sample-employees.xlsx` is a fictional sample sheet for testing; `docs/google-form-setup.gs` creates the form.
Without this setup, the wizard explains how to download the sheet as CSV or Excel instead.

### Booking rules

- Times are entered and shown in **IST** (`APP_TIMEZONE`) and stored as UTC. 10:00 IST is stored as 04:30 UTC.
- Bookings are half-open intervals `[start, end)`. A booking may start exactly when another ends (back-to-back).
- Only **confirmed** bookings block a slot. Cancelled bookings never block. Past bookings only cover their own
  (past) time, so they never block future reservations.
- A new or modified booking must start in the future, last 10 minutes to 12 hours, fit the room's capacity, and be in
  an active room.
- Overlaps are rejected twice: once by the API check, and once by SQLite triggers inside the write transaction.
  Simultaneous requests for the same slot therefore produce exactly one booking (tested with 10 parallel requests).
- Room status (available / starting within 30 minutes / occupied) is calculated from server time and the confirmed
  bookings on every request. Room pages refresh every 20–30 seconds, and immediately after booking or cancelling.

### Meeting-room entry tickets (cinema style)

Every confirmed booking has a QR **ticket** that the booking owner shows at the meeting-room door.

- **What the QR holds:** only `https://<site>/t/<token>`. The token is 192 random bits and carries no name, booking
  number or time. The server looks the booking up on every scan, so a modified booking takes effect immediately.
- **Opening it:** *My Bookings → View QR Ticket*. It shows the branding, room, owner, purpose, date and slot, the QR,
  its validity and a live countdown. The countdown is corrected to the server clock. You can also:
  - show the QR full screen;
  - download it as PNG or as a printable A4 PDF;
  - reissue it (every earlier copy stops working);
  - view the door history.
- **Door console:** *Room Entry* (`/room-entry`), for administrators, trainers and room operators an administrator
  assigns (employee or support accounts).
  - The operator chooses the room, then either opens the camera or uses a USB / Bluetooth scanner. The scanner types
    the ticket and presses Enter.
  - The camera is continuous. Each ticket is verified automatically, one at a time, without a tap. A big green
    **Access granted** or red **Access denied** result appears, then the console returns to *Ready*.
  - Double reads are ignored: the same ticket at the same door by the same operator within 5 s counts as one scan.
- **Server checks, in order** (always by the server clock, never the device clock):
  1. Is it a ticket?
  2. Does the token exist, or was it replaced? Forged and reissued tickets get different answers.
  3. Booking cancelled.
  4. Meeting ended early.
  5. Wrong room.
  6. Booking owner's account deactivated.
  7. Room unavailable.
  8. Before the start: *Booking not started*.
  9. At or after the end: *Booking expired*. The end time is exclusive.
- **When access is granted:** the operator sees the owner's name, role, employee code and photo (if any), the room,
  the verification time, the end time and the remaining time. A ticket alone is not proof of identity; the operator
  compares the person with the owner shown.
- **Re-entry:** allowed any number of times until the booking ends. A ticket is not used up by a scan. There is no
  no-show cancellation and no checkout.
- **Exit:** never needs a ticket and is never refused.
  - *Record exit* (for a recent entry, by scanning in Exit mode, or without any ticket) only writes a log entry.
  - **End meeting early** (owner or admin, only while the meeting is running, with confirmation) moves the end time to
    now. The room is released immediately and the ticket stops working.
- **Entry log:** room, booking, owner, time, granted / denied / recorded, reason and operator. You can filter by date,
  room, result and event, and export CSV (cells are protected against formula injection).
  - Administrators see every scan; operators see their own.
  - Tokens are never stored in the log, only a SHA-256 prefix.
- **Digital authorisation only:** a granted scan is not proof that anyone physically entered or is inside the room.
  Nothing is unlocked: there is no door hardware, and no unlocking is simulated. Physical and emergency exits must never
  depend on this system.
- **Hardware:** an ESP32 / Raspberry Pi reader or a smart lock could later call `POST /api/room-entry/verify` from a
  signed-in operator account. That is not built or tested.
- The room's static door QR (`/r/<token>`) is unchanged. In the general *Scan QR*, a ticket shows **View Booking
  Ticket** and opens a read-only page (`/t/<token>`).
  - It never grants entry.
  - Non-operators see only the room, time and validity, not the purpose or owner.

### Fixed: "Already booked" when booking a room

**Root cause:** the booking dialog re-initialised its form whenever its `rooms` prop changed identity.

- The Room page passed `rooms={[r]}`, a new array on every render, and re-rendered every 20 s when it refreshed
  room status.
- The Rooms page refreshed its room list every 30 s.

Each refresh silently replaced the user's chosen date, times and purpose with the default slot (the next half hour,
today). Confirming then submitted that default slot, which was often genuinely booked, so the server correctly
answered with a conflict for a slot the user had not chosen.

**Verified:**

- The database contained no bad records: every booking is `confirmed` with correct UTC values, and the legacy
  database had no bookings to migrate.
- IST/UTC conversion was correct in both directions, for browsers in any timezone.

**Fix:** the form now initialises once per opening, so background refreshes never touch it. Conflict messages now
name the clashing time range and offer the next free slot and alternative rooms.

---

### Onboarding delivery (e-mail, activation links, account management)

Approve a submitted form → account `AISEMP1001` (ID = username) → one e-mail with an activation link and the ID card +
credential slip PDFs. Manage accounts permanently from **Employees → ⋯** or the employee profile. Setup and
security: [docs/EMAIL_SETUP.md](docs/EMAIL_SETUP.md). Public legal pages: `/privacy` and `/terms` (no sign-in).

## 4. Configuration

All backend settings are in `backend/.env` (template: `backend/.env.example`). The most important are:

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` (demo seed, auto LAN URL) or `production` (strict) |
| `PUBLIC_APP_URL` | Frontend URL embedded in QR codes. Admins can also set it in Settings → General. In development, `localhost` is replaced automatically with the Mac's LAN IP so phones can open the QR codes. |
| `JWT_SECRET` | **Required in production** |
| `CORS_ORIGINS` | Extra allowed origins when the frontend is hosted separately |
| `AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_MAX_RPM`, `GEMINI_MAX_RPD`, `AI_FALLBACK_PROVIDER`, `AI_PRIVATE_PROVIDER`, `OLLAMA_MODEL`, `OLLAMA_BASE_URL` | See section 7 |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Optional path to a Google service-account JSON key, kept **outside** the project, for importing from Google Sheets (section 3a) |
| `UPLOAD_DIR` / `PRIVATE_UPLOAD_DIR` | Public uploads (approved photos, logos) / private storage for photos awaiting approval. The private folder is never served over HTTP; back it up with the database and never commit it |
| `OFFICE_LAT` / `OFFICE_LON` / `OFFICE_RADIUS` | Initial office geofence (more offices can be added in the UI) |
| `LOG_DIR` / `MONITOR_DIR` | Sanitized JSON logs (default `backend/logs`) / independent monitor state and events (default `backend/monitor_data`). Neither is committed or shipped |
| `HEALTH_CHECK_INTERVAL` | Seconds between background health checks (default 60) |
| `FRONTEND_HEALTH_URL` | URL used to check the frontend (default `PUBLIC_APP_URL`) |
| `PROCTOR_RETENTION_DAYS` | How long page-switch events and their network details are kept (180; 0 = keep). Attempts and results are not deleted |
| `ERROR_RETENTION_DAYS` / `SUPPORT_ATTACHMENT_RETENTION_DAYS` | How long error events (30) and closed tickets' screenshots (180) are kept |

The frontend (`frontend/.env.local`, template `frontend/.env.example`) supports these settings:

| Variable | Purpose |
|---|---|
| `VITE_API_URL` | Empty when the frontend and API share an origin; otherwise the API origin |
| `VITE_PROXY_TARGET` | Where the dev server forwards `/api` and `/uploads` |
| `VITE_HTTPS` | `true` serves the dev server over self-signed HTTPS |

API keys are never returned by any endpoint. `/api/ai/status` reports only the provider, model and whether a key is configured.

---

## 5. Testing on phones over the LAN

Phones on the same Wi-Fi can open `http://<mac-ip>:5173`. Vite proxies `/api` to the backend, so only port 5173 needs to be reachable.

Browsers allow camera and GPS access **only over HTTPS** (or on localhost), so use one of the options below to test scanning and attendance on a phone:

| Option | How |
|---|---|
| **A: Self-signed dev HTTPS (quickest)** | Run `npm run dev:https`, then open `https://<mac-ip>:5173` on the phone and accept the certificate warning. |
| **B: Trusted local certificates** | Run `brew install mkcert && mkcert -install && mkcert <mac-ip>`, then install the mkcert root CA on the phone. You can then serve with those certificates. |
| **C: Tunnel** | Run `cloudflared tunnel --url http://localhost:5173` (or `ngrok http 5173`), then set `PUBLIC_APP_URL` to the https tunnel URL (Settings → General or `.env`) so QR codes use it. |

The Scan page always offers **Upload image** and **Scanner device** (USB/Bluetooth keyboard-wedge) modes, which work without camera permission.

---

## 6. Production deployment (HTTPS)

The simplest robust setup is a **single service**: FastAPI serves the API and the built frontend from one origin.

```sh
cd frontend && npm ci && npm run build           # creates frontend/dist (served automatically by the backend)
cd ../backend
export APP_ENV=production
export JWT_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"
export PUBLIC_APP_URL=https://intelliscan.example.com
export DATABASE_URL=sqlite:////var/data/qr_intelliscan.db   # persistent disk
export UPLOAD_DIR=/var/data/uploads
python -m app.manage create-admin admin "Site Administrator"   # prompts for a strong password
uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'
```

- Put it behind a TLS terminator, such as Caddy (`reverse_proxy localhost:8000`), nginx with Let's Encrypt, or a PaaS such as Render, Railway or Fly.io with a persistent volume.
- If the frontend is hosted separately (for example on Vercel), build it with `VITE_API_URL=https://api.example.com` and add the frontend origin to `CORS_ORIGINS`.
- Back up the SQLite file and the uploads directory. With WAL mode, use `sqlite3 db ".backup out.db"` for consistent copies.
- Admin CLI commands: `python -m app.manage reset-password <user>` and `python -m app.manage list-users`.

---

## 7. AI providers (no simulated AI)

**Google Gemini is the primary provider** and uses the official Google Gen AI Python SDK (`google-genai`). **Ollama is
an optional local fallback.** If no provider can answer, AI features show a clear error; they never return fake output,
and all manual features keep working.

### Where to put your Gemini API key

1. Create a key at <https://aistudio.google.com/apikey>. For the free tier, use a Google Cloud project **without
   billing enabled**.
2. Open **`backend/.env`**. This file is git-ignored and excluded from the project ZIP. Find the line
   `GEMINI_API_KEY=` and paste the key after the `=`, with no quotes or spaces.
3. Restart the backend.
4. Check the key in either of these ways:
   - **Settings → AI provider → Test connection** in the app.
   - `cd backend && .venv/bin/python -m scripts.gemini_check`. This makes about 8 real requests covering Java,
     Python, maths, aptitude and general knowledge, with 2, 4, 6 and 10 options. It never prints the key.
     Use `python -m scripts.gemini_check --ping` to only list your models and send one tiny request to each.

The key is read only by the backend. It is never sent to the browser, returned by an endpoint, or written to logs.
The SDK sends it in a request header, not in the URL. Error messages are scrubbed of the key.

| Setting | Default | Meaning |
|---|---|---|
| `AI_PROVIDER` | `gemini` | `gemini`, `ollama` (local only), `openai` (paid, explicit opt-in only) or `none` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | The first model tried. Only current free-tier **text** models are accepted: Flash, Flash-Lite and Gemma. Pro, image, audio and video models are refused, and so are deprecated 1.x and 2.x models, which Google re-routes to other models and bills. |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.1-flash-lite,gemini-3.8-flash,gemma-4-26b-a4b-it` | Other free-tier models tried, in order, before Ollama. Models your key cannot use (from Google's model list) are skipped automatically. |
| `GEMINI_MAX_RPM` / `GEMINI_MAX_RPD` | `8` / `200` | A client-side budget **per model** that keeps the app inside the free-tier quota |
| `GEMINI_TIMEOUT` | `30` | Hard wall-clock limit per request, in seconds |
| `AI_FALLBACK_PROVIDER` | `ollama` | Used when Gemini is rate limited, offline or times out. Set it to `none` to disable the fallback. |
| `AI_PRIVATE_PROVIDER` | `ollama` | Company-profile requests use **only** this local model |
| `OLLAMA_MODEL` / `OLLAMA_BASE_URL` | `llama3.2` / `http://localhost:11434` | Settings for the local fallback |

**Model chain and fail-over** (why you may have seen 503/504 errors)

The full Flash models (`gemini-3.5-flash` up to `gemini-3.8-flash`) are often overloaded on the free tier. Google
answers them with `503 UNAVAILABLE` ("high demand") or `504 DEADLINE_EXCEEDED` after about 25 seconds. The Flash-Lite
models answer the same requests in 1 to 3 seconds. The app therefore:

- starts with Flash-Lite and walks `GEMINI_MODEL` and then `GEMINI_FALLBACK_MODELS`, trying each model once;
- skips a model for a while after it fails: 30 s after a 503, 60 s after a 504 or timeout, until the quota resets
  after a 429, and 6 h after a 404;
- stops each request after `GEMINI_TIMEOUT` seconds of wall-clock time, even when the connection stalls;
- uses Ollama only after every Gemini model has failed. A 429 never switches to a paid plan;
- leaves array-size limits out of the schema it sends to Gemini, because nested limits make Google reject it with
  400 "too many states", and checks every limit on the reply instead;
- sends no thinking setting to Gemma models, which reject it.

**Settings → AI** shows each model's status, and `python -m scripts.gemini_check --ping` shows live latency.

**Safeguards**

- **Never a paid plan.**
  - The app never switches to a paid provider or model on its own.
  - A 429 or quota error is retried once if Google asks for a short wait. After that, the request falls back to
    the local Ollama model or reports the limit.
  - Note: Google decides billing per project. If billing is enabled on the key's project, Google may charge for
    usage above the free tier. The app cannot detect this, so use a project without billing.
- **Privacy.**
  - Before any text is sent to Gemini, e-mail addresses, phone numbers, employee IDs (`EMP-…`), passwords,
    tokens, API keys and private keys are removed.
  - Company-profile updates, and assistant requests that might contain company data, are processed **only by the
    local model**. Without Ollama, those requests are refused rather than sent to the cloud.
  - Employee import never uses any AI.
- **Robustness.**
  - Structured JSON output: the Pydantic schema is passed as `response_json_schema`, and every response is validated.
  - Invalid output is retried with the validation errors fed back to the model.
  - Server errors (5xx) and timeouts are retried with backoff. Network errors produce a clear message.

**Question generation (Mode B)**

- Questions are validated one at a time. A question with missing or duplicate options, or a missing explanation, is
  repaired: its options are requested again or filled in by type-aware rules.
- A question that cannot be repaired is dropped, and the valid ones are kept.
- If the provider fails part-way, the questions already generated are returned with a warning.
- 2–10 options are supported, in both Mode A and Mode B.
- Subject rules cover:
  - programming output, where options are outputs or real errors and never code
  - mathematics and aptitude, where distractors come from common mistakes
  - general knowledge, where distractors belong to the same category as the answer

## 8. Data migration from the prototype

Existing data is **preserved**:

1. The original `backend/intelliscan.db` is opened **read-only** and never modified. Distribution ZIPs deliberately
   exclude all database files, because they contain user records. To migrate an existing installation, copy your own
   `intelliscan.db` into `backend/` before the first start.
2. On the first start with an empty new database (`backend/qr_intelliscan.db`), it is imported automatically:
   - **Users:** old password hashes still work and are upgraded to bcrypt at next login.
   - **Employees:** the old QR codes are kept as tokens, so printed codes still resolve.
   - **Company profile.**
   - **Rooms and bookings:** room QR codes are kept.
   - **Questions and answers:** imported as an *"Imported questions (prototype)"* assessment.
   - **Attendance records.**
3. Old link formats (`/?profile=…`, `/?room=…`) redirect to the new routes.
4. The import runs once; the `legacy_migrated` setting records when it ran and what it imported.

**Schema upgrades are applied automatically and are additive** (see `SQLITE_COLUMN_UPGRADES` in
`backend/app/database.py`). Existing rows are never rewritten or removed. Upgrades so far:

| Version | Change |
|---|---|
| Accounts and bookings update | Adds `users.password_changed_at` (signs out old sessions after a password change). |
| | Adds `room_bookings.booked_by_name`, `booked_by_role`, `updated_at`, `cancelled_at` and `cancelled_by`; the booker's name and role are filled in for existing bookings. |
| | Adds a case-insensitive unique index on `users.email`. It is skipped with a warning if existing data already contains duplicates; new duplicates are still rejected by the API. |

Back up `backend/qr_intelliscan.db` before upgrading, as with any release.

To run the import manually: `python -m app.migrate_legacy [path/to/intelliscan.db]`. To start fresh, stop the server and delete `backend/qr_intelliscan.db*`; the legacy import and demo seed then run again.

---

## 9. API reference

Full interactive documentation (OpenAPI) is at **`/docs`**, and the raw schema at `/openapi.json`.

- **Authentication:** `Authorization: Bearer <JWT>` from `POST /api/auth/login`.
- **Errors:** errors return `{ "detail": "...", "reason": "..." }`.

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/change-password` |
| Users (admin) | `GET/POST /api/users` (creating an `employee` account also creates the employee ID + QR), `PATCH /api/users/{id}` (details, role, active), `POST /api/users/{id}/reset-password`. No public registration endpoint exists. |
| Employees | `GET/POST /api/employees`, `GET /api/employees/me`, `GET /api/employees/departments`, `GET/PATCH /api/employees/{id}`, `POST …/{id}/status`, `…/{id}/photo`, `…/{id}/regenerate-qr`, `POST …/{id}/account` (create and link a login for an existing employee; `409 already_linked` if it has one) |
| Public | `GET /api/public/config`, `/api/public/company`, `/api/public/employees/{token}`, `/api/public/qr/{e\|r\|a}/{token}.png` |
| Company | `GET/PUT /api/company`, `POST /api/company/ai/propose`, `GET /api/company/ai/proposals`, `POST …/proposals/{id}/apply`, `…/reject` |
| Attendance | `POST /api/attendance/scan`, `GET /api/attendance/me/today`, `GET /api/attendance/me/month`, `GET /api/attendance/me/history`, `GET /api/attendance/summary`, `GET /api/attendance/trend`, `GET /api/attendance/report`, `GET /api/attendance/records`, `GET /api/attendance/export.csv`, `GET/POST /api/attendance/offices`, `PUT/DELETE /api/attendance/offices/{id}` |
| Assessments | `GET/POST /api/assessments`, `GET/PUT/DELETE /api/assessments/{id}`, `PATCH …/{id}/schedule`, `POST …/{id}/publish`, `…/close`, `…/release`, `GET …/{id}/results`, `…/results.csv`, `GET /api/assessments/scan/preview`, `POST /api/assessments/scan`, `GET …/{id}/me`, `POST /api/assessments/ai/distractors` (returns `distractors` and shuffled `options`), `POST /api/assessments/ai/generate`, `POST …/ai/generate/jobs`, `GET …/ai/generate/jobs/{id}`, `POST …/ai/generate/jobs/{id}/cancel` |
| Live timer | `GET /api/assessments/{id}/live` (server_now, per-question phase, opened_at, closes_at, remaining_ms, counts, participation), `PATCH …/{id}/questions/{qid}/duration` `{seconds}`, `POST …/{id}/durations` `{seconds}` (all not-started questions), `PATCH …/{id}/delivery`, `POST …/{id}/live/start` `{question_id, seconds?}`, `POST …/{id}/live/stop`, `POST …/{id}/live/reset` `{question_id}` (admin or the owning trainer), `POST …/{id}/live/adjust` `{add_seconds}` or `{remaining_s}` (running question). Delivery is `self_paced`, `live` or `timed` (automatic). In timed mode, `start` and `reset` return `409 automatic`. Questions accept `time_limit_s` (1–5999). |
| Employee import (admin) | `GET /api/employee-import/fields`, `template.csv` / `template.xlsx`, `POST …/parse` (multipart), `POST …/google/worksheets` · `…/google/fetch` `{url, sheet}` · `…/google/test` `{url}` (checks the key and reads only the header and row count), `POST …/validate` `{records, date_order}`, `POST …/commit` `{records, actions, source, filename, create_accounts}`, `GET …/batches`, `…/batches/{id}/summary.{csv,xlsx}`, `…/rejected.{csv,xlsx}`, `GET …/exports/qr.zip` · `…/id-cards.zip` (`?batch_id=` or `?ids=`), `…/exports/directory.{csv,xlsx}`, `POST …/employees/{id}/temporary-password` |
| Collect & share (admin) | `GET /api/collect/fields`, `GET /api/collect/templates/{employee\|intern}.{csv,xlsx}`, `GET/POST /api/collect/forms`, `GET/PUT/DELETE /api/collect/forms/{id}`, `POST …/{id}/close` · `…/reopen` · `…/revoke`, `GET …/{id}/qr.png?target=builtin\|google`, `GET …/{id}/submissions` and `…/submissions.{csv,xlsx}`, `POST …/{id}/upload`, `POST …/{id}/google-sync`, `POST …/{id}/approve` `{ids}`, `GET …/{id}/exports/{qr,id-cards}.zip`, `PATCH /api/collect/submissions/{id}`, `POST …/submissions/{id}/reject` · `…/restore` · `…/recheck` · `…/temporary-password`, `GET/POST/DELETE …/submissions/{id}/photo`, `POST …/submissions/{id}/photo-visibility`, `GET /api/collect/photo-requests`, `GET …/photo-requests/{id}/photo`, `POST …/photo-requests/{id}/approve` · `…/reject` |
| Photo update (employee) | `GET/POST/DELETE /api/employees/me/photo-request` (POST multipart `file`), `GET /api/employees/me/photo-request/photo` |
| Collect & share (public) | `GET /api/public/forms/{token}`, `POST /api/public/forms/{token}/submit` (JSON, or multipart `payload` + `photo`), `GET /api/public/templates/{employee\|intern}.{csv,xlsx}`, `GET /api/public/interns/{token}`, `GET /api/public/qr/s/{token}.png` |
| Rooms | `GET/POST /api/rooms`, `GET /api/rooms/by-token/{token}`, `GET /api/rooms/utilization`, `GET /api/rooms/availability`, `GET /api/rooms/bookings`, `GET/PUT /api/rooms/{id}`, `POST …/{id}/image`, `…/{id}/regenerate-qr` (room management: admin) |
| Bookings | `POST /api/rooms/bookings` (admin, trainer), `PUT /api/rooms/bookings/{id}` and `POST …/{id}/cancel` (admin: any; trainer: own), `GET /api/rooms/bookings/mine?scope=upcoming\|past\|cancelled\|all`, `POST /api/rooms/ai/find` (admin, trainer). Conflicts return `409` with `reason: "overlap"`, `conflict`, `next_available` and `alternative_rooms`; other users' bookings return `403` with `reason: "not_owner"`. |
| Mobile exams (participant) | `GET /api/exam/active`, `GET /api/exam/{id}`, `POST …/join`, `PUT …/answers`, `POST …/heartbeat`, `POST …/submit`, `POST …/warnings/{wid}/seen`, `POST /api/exam/report` (beacon, signed key instead of a session) |
| Monitoring (trainer, admin) | `GET /api/assessments/{id}/monitor`, `…/monitor/{user}`, `POST …/announce`, `POST …/people/{user}/warn`, `…/terminate`, `…/decision`, `GET …/report.csv`, `.xlsx`, `.pdf`, `GET …/people/{user}/report.pdf` |
| Questions from a PDF | `POST /api/assessments/ai/pdf/jobs` (multipart), progress at `GET /api/assessments/ai/generate/jobs/{id}` |
| Realtime | `WebSocket /api/live/ws` (first message carries the token; never in the URL) |
| Help (any role) | `GET /api/help/articles?q=`, `GET /api/help/error-codes`, `POST /api/help/assistant` `{messages, page?}`; public: `GET /api/help/public`, `POST /api/help/access-request` |
| Support tickets | `GET /api/support/meta`, `POST /api/support/classify`, `GET/POST /api/support/tickets` (`client_token` = idempotency), `GET /api/support/tickets/{id}`, `POST …/{id}/messages` `{body, internal}`, `…/attachments` (multipart), `…/status`, `…/confirm`, `…/assign` (admin), `…/take` (tech), `…/escalate`, `…/rating`, `…/incident`, `GET …/{id}/audit`, `GET /api/support/attachments/{id}` (private), `GET /api/support/stats`, `export.csv`/`export.xlsx` (admin), `GET /api/support/notifications`, `…/unread-count`, `POST …/notifications/read`, `POST/GET /api/support/feedback`, `GET …/feedback/mine`, `PATCH …/feedback/{id}`, `POST /api/support/client-errors` (browser error reports, no auth, rate-limited). Another person's ticket returns `404`. |
| System (admin, tech) | `GET /api/system/health`, `POST /api/system/diagnostics` `{live_ai, deep}`, `GET …/history`, `…/errors`, `…/errors/{id}`, `…/logs`, `…/recoveries`, `…/monitor`, `POST …/monitor/sync`, `GET …/staff`, `GET/POST /api/system/incidents`, `GET/PATCH …/incidents/{id}`, `POST …/{id}/notes`, `POST …/{id}/analyse`, `GET …/{id}/report.md`, `GET /api/system/report.md`, `POST /api/system/tickets` |
| Platform | `GET /api/dashboard/admin`, `GET /api/dashboard/trainer`, `GET /api/activity`, `GET /api/ai/status`, `POST /api/ai/test`, `POST /api/ai/assistant`, `GET/PUT /api/settings`, `POST /api/qr/encode`, `POST /api/qr/resolve`, `GET /api/health`, `GET /api/health/ready` (API + database, used by the monitor) |

Attendance scan rejections return a machine-readable `reason`. Possible values are `invalid_qr`, `not_your_qr`, `non_working_day`, `outside_window`, `duplicate`, `location_required`, `low_accuracy`, `no_office` and `outside_geofence`.

---

## 10. Tests

```sh
cd backend && source .venv/bin/activate && pytest -q      # 593 tests
cd frontend && node --test tests/*.test.mjs                  # frontend rules: face check, camera quality, QR modes, camera permission (54 tests)
cd frontend && npm run build                              # production build / compile check
```

The tests cover:

- Authentication, roles and password hashing (including legacy hash upgrade).
- Login throttling.
- Attendance windows, geofence, duplicates and day status, using a frozen clock.
- Assessment rules: first answer final, scheduling, no leak of correct answers, release gating.
- Booking overlaps, including at the database-trigger level.
- AI proposal validation, with a stubbed provider.
- **Live countdown (`tests/test_live_timer.py`):** custom durations (0:23, 0:47, 1:13, 2:38), with 0 and 6000 rejected;
  set one or apply to all; the countdown starts only on Start; an answer at 27.999 s is accepted and one at exactly
  00:00 is rejected; reads after a refresh return the same deadline; counts and participation; one question at a time,
  End now and Reset; self-paced assessments unchanged; permissions.
- **Mode A (`tests/test_ai_distractors.py`):** `2+3`/`5`, √, code and long questions; exactly *N − 1* for 2–6 options;
  duplicates and the correct answer filtered (`5.0`, `05`); numeric-only distractors with top-up; shuffled position;
  blank input rejected; short AI-assisted questions save with their timer. It also covers question-type
  classification, Java and Python output distractors, units, booleans, semantic duplicates and fallbacks.
- **Automatic progression (`tests/test_auto_timer.py`):** publishing opens question 1; at 00:00 the next question
  opens; the assessment closes after the last question; a scheduled start opens it on time; the ticker works with no
  clients connected; late and early scans are rejected; close-now and adjust work; the 10-option limit is enforced.
- **Mobile exams and monitoring (`tests/test_exam.py`):** no answer key before release; one attempt across refresh, sign-in
  and tabs; repeated and late incident reports counted once; every security mode and limit; termination; decisions and
  rankings; server time limit; reports; WebSocket authentication and permissions.
- **Questions from a PDF (`tests/test_pdf_questions.py`):** paper layouts, answer keys, limits, missing answers blocking
  publication, evidence checks (with a stand-in AI).
- Public profile field filtering.
- **Gemini provider (`tests/test_gemini_provider.py`, with a fake SDK client):**
  - structured JSON configuration and retry on invalid JSON
  - redaction of PII and credentials
  - 429 retry and the local-only fallback (never the paid provider)
  - server errors, network errors and timeouts
  - schema-rejection fallback
  - the key never appears in errors or the status endpoint
  - the free-tier model guard and the local request budget
  - company data is never sent to Gemini
  - Mode B repair and partial results
  - 2–10 options
- **Bulk import (`tests/test_employee_import.py`):**
  - imports of 1, 10, 100 and 500 employees
  - every validation error type
  - CSV and Excel parity, real Excel dates, malformed files, size and row limits, template round-trip
  - Google Form header mapping
  - re-import idempotency
  - update keeps the ID, QR code and password; linking a login to an existing employee
  - forced password change and temporary-password expiry; plain-text passwords never stored
  - QR attendance for imported employees
  - ZIP, PDF and Excel exports; formula neutralisation; rollback on failure; headcount
  - admin-only access; no AI calls
  - Google Sheets via a mocked Google API
- **Help desk and monitoring (`tests/test_helpdesk.py`, 46 tests):**
  - Covered: sanitizer (secrets, GPS, e-mails), the role migration on a copy of a DB, routing, permissions (own tickets only; Technical Support has no access to personal data), screenshot validation, exception capture, a database outage written to the file fallback, browser error reports, bounded retries, Google retries, the Gemini fallback chain, assistant fallback and rate limits, diagnostics, health transitions, the monitor (restart limits, give-up, sync), the incident lifecycle and auto-reopen, AI analysis stored as "suspected", reports, feedback, sign-in help, duplicate protections and the macOS protected-folder guard.
  - All failures are simulated on temporary databases.
- **Accounts:**
  - Admin-only creation; there is no registration endpoint.
  - Employee ID and QR generated automatically.
  - Duplicate username and e-mail (case-insensitive) rejected.
  - Password policy, bcrypt hashing, edit / reset / deactivate.
  - Last-admin guard; own password change with session invalidation.
- **Linking logins to existing employees (`tests/test_link_employee_account.py`):**
  - Same employee record, ID and QR token; attendance history kept; no duplicate employee.
  - Second link refused; duplicate username and e-mail refused.
  - Admin only; inactive employees get a disabled login.
  - Settings → Users can link an existing employee or create a new one.
- **Room bookings (`tests/test_accounts_and_booking_permissions.py`):**
  - Overlap rejected (10:30–11:30 against 10:00–11:00), back-to-back allowed (11:00–12:00), another room at the same
    time allowed, cancel and re-book.
  - Expired bookings do not block future slots; room status follows the schedule.
  - 8 simultaneous requests produce exactly one booking.
  - Trainers can book and manage only their own bookings, and cannot manage rooms.
  - Employees and interns cannot book.
  - Booker name and role recorded; audit log entries for create, modify and cancel.

---

## 11. Limitations and honest notes

- **Help desk and monitoring:**
  - Notifications are in-app only; no e-mail or SMS is sent.
  - Browser stack traces point at minified bundle files, because no source maps are shipped.
  - The monitor is local only: see section 3c for what it cannot do and when an external check is needed.
  - Gemini's free tier was sometimes overloaded (HTTP 503/504) during testing. The assistant then used the local model or the guides, and the answer says so.

- **Very long answers on small projectors:** a long question with four answers of about 170 characters each can still scroll the centre answer list on screens of 1366×768 or smaller. Keep answers short, or use a 1080p projector.
- **Exam monitoring is a browser signal, not proof.** It shows that the exam page was hidden or left, never what was
  opened, and it cannot see a second device. On the Android phone tested, Circle to Search read the page without any
  counted event. The privacy scanner therefore hides question and answer texts in QR Live; the mobile exam stays readable. See
  [docs/MOBILE_EXAM_GUIDE.md](docs/MOBILE_EXAM_GUIDE.md), sections 4 and 6.
- **GPS can be spoofed.** Geofencing deters casual misuse but is not proof of presence. Flagged or low-accuracy readings are rejected or marked according to policy.
- **Not yet tested on real hardware:**
  - Camera scanning was not tested on a physical phone, a laptop webcam, a trackpad or in Safari/Firefox. The Lens
    scanner (1–10 codes, tap-to-choose, zoom gestures, freeze, answer confirm) was verified only in headless Chrome with
    a synthetic fake-camera feed, using both the native engine and the zxing-wasm worker. Real-world factors were not
    tested: projector brightness and glare, scanning distance, viewing angle, motion blur, low light and phone
    autofocus. Before using it in a real class, try it from the back row of the actual room.
  - A code is highlighted only if the camera can actually decode it. Very small or distant codes may appear only
    after zooming in. Hardware zoom and torch exist only where the phone and browser expose them (usually Android
    Chrome; iPhone Safari normally offers neither, so the digital zoom is used). Safari does not allow full screen for
    normal pages, so the scanner fills the browser window instead.
  - Dedicated USB or Bluetooth scanners were not tested; *keyboard-wedge* mode follows the standard behaviour of typing the payload then pressing Enter.
- **SQLite** suits a single server instance. For multiple instances, move to PostgreSQL by setting `DATABASE_URL`. The cloud deployment already does: PostgreSQL has its own overlap trigger, and the same check is also done in application code.
- **Login throttling is in-memory, per process.**
- **Live timers rely on the server clock.** Devices correct their own clock offset, so device clock drift does not
  matter. An intern whose network is slow may see the Submit button still enabled for a moment after the server's
  deadline, but the server's receive time is what counts.
- **Small local AI models can make factual mistakes.** Every AI output passes through human review before it takes effect.
- **Gemini free tier is sometimes overloaded.** With the real key on the deployed site, Google returned HTTP 503
  for some models at busy times. The app tries every free-tier model in the chain, with bounded retries. It names
  the model that answered, and computes simple arithmetic locally. If every model is busy, it says so clearly.
  Free-tier limits vary by model and project, so adjust `GEMINI_MAX_RPM` and `GEMINI_MAX_RPD` if Google reports
  429s.
- **Google Sheets import was tested against a mocked Google API**, not a real service account. The Apps Script for
  the Google Form was not executed. Photo import from Drive is best-effort; if it fails, the employee is still
  imported and a note is added.
- **Mobile camera capture was not tested on a physical phone.** The **Take photo** button uses the standard
  `capture="user"` file input, so iOS Safari and Android Chrome open the front camera. In the automated tests,
  phones were emulated and photos went through the gallery input. Cropping, upload, privacy and approval were all
  tested that way. Try one real phone of each kind before rollout. A camera photo larger than 5 MB is refused;
  phones normally produce 2–5 MB.
- **Credential delivery is manual**: you print slips or copy each password. No e-mail or SMS service is configured.
- **Public profiles** show only fields the employee or admin approved. Obtain employee consent before publishing photos and contact details.

## Cloud deployment

Live site: **https://qr-intelliscan-frontend.onrender.com** (Render free tier, Supabase PostgreSQL and Storage, ₹0).
See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the architecture, environment variables, backups, the real-data
migration steps and which printed QR codes must be reprinted. The local app keeps working unchanged with SQLite.

## Employee and Intern terminology (December 2026)

The former Student module is now the **Intern** module. The rename runs as a safe, idempotent migration on start
(`backend/app/intern_migration.py`). Tables and columns are renamed, not recreated, and role and audience values are
updated in place, so existing accounts, passwords, QR codes (the `/s/<token>` links), assessment answers and history
are preserved. Existing IDs and usernames (for example `student01`, `AISSTU…`) are kept. New interns get `AISINT1001…`.
Old API values (`role: "student"`, `audience: "student"`, session mode `"students"`) are still accepted.

- **Intern onboarding forms** collect: date of joining, internship end date, department, designation, college,
  roll number, e-mail, phone, photo and an optional blood group. On approval the account is created and the welcome
  e-mail carries the purple intern ID card PDF, the credential slip PDF and an activation link (no passwords).
- **ID cards:** employees are navy, interns royal purple (#7C3AED). Interns' cards show joining and end dates. Cards come as PNG, PDF
  and bulk ZIP with an A4 print sheet (Interns page and the onboarding table).
- **Intern attendance** (`/intern-attendance`, API `/api/intern-attendance`): QR, GPS and server-time check-ins in a
  separate table. Interns follow office timings or a separate internship schedule. The page has a daily register,
  missed checkpoints, monthly percentage, history and a CSV report. Admins always have access; trainers have access
  when the schedule allows it.
- **Intern menu:** Overview, Attendance, My ID Card, Assessments, Assessment Results, QR Tools, Account, Help & Support.
- **Adding and linking interns (Interns page):** **Add intern** (also a dashboard quick action) creates the account,
  the next AISINT ID and a QR identity without sending any e-mail. By default it uses a single-use activation link
  (copy it, or send the welcome e-mail with the ID card PDF, credential slip PDF and link); a temporary password is
  only used when chosen. Intern accounts from before the Intern module that
  have no intern record are listed at the top, with **Create intern record** (one) or **Create records for all**.
  Linking keeps the username, password, answers and history, and uses only the name already on the account plus any
  details the admin enters: nothing is guessed. Such records show **Details needed** until the department,
  designation and internship dates are filled in (**Complete details**); the intern's ID card appears after that,
  while My ID Card, attendance and assessments work straight away.
- **Select All:** the onboarding, Employees and Interns tables have a header checkbox that selects every matching row
  across all pages. Bulk actions are e-mail, ID cards and QR codes. E-mails already being sent are left out, and
  previously sent e-mails are resent only after you confirm.
