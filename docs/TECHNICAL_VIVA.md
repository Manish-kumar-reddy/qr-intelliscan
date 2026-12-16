# Technical viva: questions and answers

Answers describe this project as built. File names point to the code; [SOURCE_CODE_MAP.md](SOURCE_CODE_MAP.md)
has line numbers.

## A. Project overview (1–12)

**1. What is QR IntelliScan?**
A web platform for workplaces and training centres that uses QR codes for employee identity, attendance,
assessments answered by scanning, and meeting-room booking, with AI assistance. The brand is AI SAMRAT.

**2. Who are the users?**
Five roles: admin, employee, trainer, intern and technical support. An admin creates every account; there is no
public sign-up.

**3. What problem does the assessment module solve?**
Quick in-class quizzes without clickers or app installs. Each answer option is a QR code on the projector, and a
intern answers by scanning it with a phone browser.

**4. Why put a URL in the QR code instead of the data?**
Any phone camera can open a URL, so the code works even without our app. The URL carries only a random token, so
no personal data is printed, and a token can be revoked or regenerated.

**5. What is the overall architecture?**
- React SPA in the browser.
- FastAPI REST API.
- SQLAlchemy ORM over SQLite (local) or PostgreSQL (cloud).
- Supabase Storage for uploaded files in the cloud.
- Gemini, an external AI service, for AI features.

**6. Why FastAPI?**
- Automatic request validation with Pydantic.
- Dependency injection for authentication and database sessions.
- Async support for background tasks.
- Automatic OpenAPI docs (`/docs`, development only).
- Good performance.

**7. Why React?**
Component reuse (for example one `QrScanner` for attendance, rooms and answers), hooks for state and side effects,
a large ecosystem, and fast builds with Vite.

**8. Which version numbers matter?**
React 19, React Router 7, Vite 8, Tailwind CSS 4 on the frontend; FastAPI, SQLAlchemy 2, Pydantic 2 and psycopg 3
on the backend; PostgreSQL 17 on Supabase.

**9. How is the project deployed?**
- Backend as a Render web service, frontend as a Render static site; both on free plans in Singapore.
- PostgreSQL and Storage on Supabase's free plan.
- The code is in a private GitHub repository, and a push to `main` triggers automatic redeploys.

**10. What does it cost to run?**
₹0. Every service is on a free plan and no billing is enabled.

**11. How big is the code base?**
About 23,000 lines of Python in `backend/app`, 43 database tables, 318 API endpoints, about 30 pages, and a 592-test
suite.

**12. What did you build in the final release?**
- the assessment lifecycle and auto-close for live sessions;
- the projector End now and time-adjustment fixes;
- the manual-capture scanner with a confirm screen;
- staff-approved rescans;
- reusable sessions (Run again);
- AI reliability (local arithmetic, model fallback, the real model shown);
- performance work.

## B. Backend and API (13–30)

**13. What is a REST API?**
An interface where resources are URLs and HTTP methods express actions: GET reads, POST creates, PUT or PATCH
updates, DELETE removes. Responses are JSON and status codes show the outcome.

**14. Give examples of status codes you use.**
- 200 success;
- 401 not signed in;
- 403 wrong role or not a participant;
- 404 not found;
- 409 conflict (already answered, time is up, old session);
- 422 invalid input;
- 429 too many sign-in attempts;
- 503/504 AI provider unavailable.

**15. What does `Depends()` do in FastAPI?**
Dependency injection. FastAPI calls `get_db` to give the endpoint a database session, and `get_current_user` or
`require_roles(...)` to authenticate and authorise. The endpoint receives the results as arguments.

**16. How is input validated?**
Each request body is a Pydantic model with types and limits, for example `num_options` must be between 2 and 10.
Invalid input returns 422 before our code runs.

**17. How are errors made consistent?**
Exception handlers in `main.py` turn every error into JSON with a readable `detail`. Conflicts include a
machine-readable `reason` such as `duplicate` or `old_session`.

**18. What is middleware and what middleware do you use?**
Code that wraps every request:
- `observe` (request id and error recording);
- `security_headers` (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`);
- CORS, which allows only the site's own origin.

**19. What are routers and services?**
Routers are HTTP endpoints grouped by area (`routers/assessments.py`, `routers/sessions.py`, …). Services contain
the business logic they call (`services/assessment_sessions.py`, `services/distractors.py`, …).

**20. What runs at start-up?**
The `lifespan` function:
- creates or upgrades the schema, skipped when its fingerprint is unchanged;
- seeds demo data in development only;
- starts two background tasks: the timer ticker and the health loop;
- logs boot timing.

**21. What does the timer ticker do?**
It wakes when the next question is due to open or close (at least every 1 s, at most every 15 s) and calls
`advance_due()`. This closes questions whose countdown has ended, opens the next one in
timed mode, and closes a live session after its last question.

**22. How does the dashboard stay fast?**
Independent sections run in a thread pool of up to 4 workers, each with its own database session. Settings are
cached for the request, and related rows are loaded with `selectinload`. A `Server-Timing` header shows each
section's time.

**23. What was the biggest performance bug?**
On the admin dashboard, `get_setting()` re-read settings rows from the database for every employee and day. The
cause was that SQLAlchemy's identity map holds objects only weakly. Keeping them in `db.info` for the request cut
the dashboard from about 15.7 s to about 1.2–1.7 s on the live server.

**24. What is the N+1 query problem?**
Loading N parent rows and then running one query per parent for its children. `selectinload` loads all the
children in one extra query instead. The assessment list went from 13 queries to 6.

**25. Why a connection pool?**
Opening a PostgreSQL connection across the network is slow. The pool keeps 5 connections open and allows 3 extra
at peak.

**26. What is `Server-Timing`?**
A standard HTTP header that reports server-side timings. Browser developer tools show it, which helped find the
slow dashboard section.

**27. How do you export results?**
`GET /api/assessments/{id}/results.csv` returns a CSV. Every session has its own CSV.

**28. How are files stored in the cloud when Render's disk is temporary?**
Every upload is also copied to a private Supabase Storage bucket. After a restart wipes the disk, a missing file is
downloaded again on first use. Browsers never receive Supabase URLs.

**29. What is the audit log?**
The `activity_logs` table. Every important action, such as publishing, a rescan approval or a booking, is recorded
with the actor and time, in the same transaction as the change.

**30. How does the browser handle a sleeping server?**
`wakeServer()` pings `/api/health` on load, and a `WakeNotice` banner explains the wait. Requests have timeouts and
only GET requests are retried automatically.

## C. Database (31–48)

**31. Which databases do you use and why two?**
- SQLite locally: a zero-setup single file.
- PostgreSQL on Supabase in the cloud: a durable managed server.

SQLAlchemy lets one code base run on both, and the tests run on both.

**32. What is an ORM?**
Object–relational mapping: tables are Python classes and rows are objects, and the library writes the SQL.

**33. Name the main tables of the assessment module.**
`assessments`, `questions`, `answer_options`, `submissions` and `rescan_grants`.

**34. How do you guarantee one answer per intern per question?**
A unique constraint on `submissions(intern_id, question_id)`. Even a buggy or concurrent request cannot create a
second row.

**35. Then how can a rescan change an answer?**
The rescan updates the existing submission row in place. The original answer is copied into the `rescan_grants`
row first, so it stays in the audit.

**36. How do you prevent double room bookings?**
- The application checks for overlap.
- A database trigger (`trg_booking_no_overlap`) rejects any overlapping insert or update.
- A `CHECK end_at > start_at` constraint rejects bookings that end before they start.

**37. What is a trigger?**
Code the database runs automatically before or after an insert or update. Ours raises an error if the new booking
overlaps an existing one for the same room.

**38. How do you allow only one open rescan request per question?**
`rescan_grants.open_key` is UNIQUE. It holds `"intern:question"` while the request is pending or approved and
becomes NULL when it closes. A unique column allows many NULLs, so closed requests never collide.

**39. How are schema changes applied?**
At start-up, `create_schema()` creates missing tables and adds missing columns. It never drops or renames
anything, and running it twice changes nothing (it is idempotent).

**40. Did you back up before migrating?**
Yes. The cloud database was exported (29 tables, 2,117 rows) and the backup verified before the new columns and
table were added. The migration was also tested on copies, locally and on a temporary PostgreSQL.

**41. What is the schema fingerprint?**
A hash of the expected tables and columns, stored in the database. If it matches at start-up, the upgrade checks
are skipped, which shortens cold starts.

**42. What does ON DELETE CASCADE do here?**
Deleting an assessment automatically deletes its questions, options, submissions and rescan grants. No orphans
are left.

**43. How do you store time?**
In UTC. The UI displays it in IST. The server's clock is authoritative.

**44. What is a transaction?**
A group of changes that either all succeed or all fail. Each request commits once at the end.

**45. Why is `audience` a JSON column?**
It holds `{mode, values}`: all interns, chosen batches, programmes or individual user ids. The shape varies and is
read only as a whole.

**46. What indexes did you add?**
Among others, `assessments.series_id` (sessions of one assessment) and the unique `rescan_grants.open_key`.
Foreign-key columns such as `question_id` and `intern_id` are indexed.

**47. How do you count distinct interns and correct answers efficiently?**
`_stats()` runs one grouped query for many assessments at once instead of one query per assessment.

**48. Where does the real employee data live?**
Not in the cloud. The deployed site holds dummy data only; real records are not uploaded without the owner's
approval.

## D. Security (49–62)

**49. Authentication vs authorisation?**
Authentication proves who you are (password, then token). Authorisation decides what you may do (role checks on
every endpoint).

**50. How are passwords stored?**
As bcrypt hashes with a per-password random salt. Old hashes are upgraded when the user next signs in.

**51. What is a JWT and what is in yours?**
A signed token (HS256) holding the user id, role, issuer `qr-intelliscan`, a 12-hour expiry and a password version.
The server verifies the signature on every request.

**52. How are tokens invalidated when a password changes?**
The token carries a password version. After a change or reset the version differs, so old tokens are rejected.

**53. How do you stop password guessing?**
At most 8 failed attempts per IP address and username every 10 minutes (HTTP 429). Passwords must also pass
strength rules.

**54. How does the server stop an intern from seeing correct answers early?**
Correctness is never included in intern responses (`is_correct` is omitted) until results are released. The
preview and confirm screens show only the letter and text.

**55. Can an intern submit after the timer ends by changing their phone clock?**
No. The client never sends a time. The server compares its own clock with `closes_at`.

**56. Can an intern answer an assessment they are not assigned to?**
No. `assert_participant()` returns 403 (`not_participant`) if the session's audience excludes them.

**57. Can an old session's QR code be used in a new session?**
No. Each session has new tokens. An old token resolves to the old session, which is closed and is refused with
`reason: old_session`.

**58. How are secrets handled?**
- Locally: in `backend/.env`, which is never committed.
- In the cloud: in Render's environment variables.
- On the developer machine: in the macOS Keychain.
- The ZIP is scanned to make sure no `.env`, database, upload or `.jwt_secret` file is included.

**59. What is CORS and how is it configured?**
A browser rule controlling which other websites may call an API. Only the frontend's own origin is allowed, and
cookies are not used (`allow_credentials=False`).

**60. Why `X-Frame-Options: DENY`?**
It stops other sites from embedding our pages in a frame (clickjacking).

**61. How is personal data protected when using cloud AI?**
`redact_for_cloud()` removes personal patterns before text is sent. Tasks involving private data are disabled in
the cloud deployment instead of being sent to Gemini.

**62. Who can approve a rescan?**
An admin, or the trainer who created that assessment. Interns can only request one, or withdraw their own
pending request.

## E. Assessments, sessions and rescans (63–82)

**63. What delivery modes exist?**
Self-paced (open between start and end), live (the trainer starts each question) and timed (questions open one
after another automatically).

**64. Why did completed live assessments stay "Live" before, and how was it fixed?**
Nothing closed a live session after its last question. `advance()` now calls `_close_finished_live()`: once every
question has ended, the status becomes `closed` and `ends_at` is set. All screens then show "Ended".

**65. How does the page know which buttons to show?**
The server computes `actions` with `actions_for()`, for example `run_live`, `resume_live`, `run_again` and
`close`. The UI only renders them, so every screen agrees.

**66. What does End now do?**
`POST …/live/stop` sets the running question's `closes_at` to the current server time, so no more answers are
accepted. With auto-advance, the next question opens.

**67. How do −15 s and +15 s work?**
`POST …/live/adjust` moves the running question's deadline on the server. Every phone and the projector read the
new `closes_at` on their next poll.

**68. How do you prevent double clicks and races on these buttons?**
Buttons are disabled while a request is in flight. The server checks the current state (for example, there must
be a running question), and each change is one transaction.

**69. What is a session in your design?**
One run of an assessment, stored as its own `assessments` row. It has copied questions and options with new
tokens, its own timers, participants, answers, rescans and result release. Sessions share a `series_id`.

**70. Why copy the questions for every session?**
- Snapshots: editing session 2 cannot change what session 1 interns answered.
- New tokens mean old printed codes cannot leak into the new session.

**71. What does Duplicate do compared with Run again?**
Duplicate creates a new draft copy to edit, outside the series. Run again creates the next session of the same
assessment, ready to run.

**72. What is a rescan?**
A staff-approved permission for one intern to answer one question of one session once more. It is for honest
mistakes such as scanning the neighbouring code.

**73. What are the rescan statuses?**
pending, approved, rejected, expired, used and cancelled.

**74. What happens if the question has already closed when a rescan is approved?**
The grant gets an individual window (default 2 minutes, 30 s to 60 min) stored in `window_until`. Only that
intern can answer during it; the question is not reopened for anyone else.

**75. How do you ensure a rescan is used only once?**
`consume()` runs `UPDATE … SET status='used' WHERE id=? AND status='approved'` and checks that exactly one row
changed. A second concurrent attempt changes zero rows and is refused. A test runs two concurrent requests to
check this.

**76. How is double counting avoided?**
The rescan replaces the answer in the same submission row, so there is still only one row per intern and
question. The score counts the latest answer.

**77. Can rescans happen after results are released?**
No. New requests return 409 (`released`), and open requests are marked expired.

**78. What is kept for audit?**
- The original option, letter, text and time.
- The reason, and who decided, when, and with what note.
- The replacement option and the time it was used.
- An activity-log entry.

**79. Why not let interns rescan freely?**
That would let an intern change answers after seeing classmates or after the reveal. Staff approval keeps the
first answer final by default.

**80. What does the preview endpoint do?**
It validates a scanned code exactly as the submit would (token, session, participant, time, duplicate, rescan)
but writes nothing. It returns what the confirm screen shows.

**81. Why validate again on Confirm?**
Time may have run out, or a rescan may have been used or withdrawn, between preview and confirm.

**82. What does an intern see after a duplicate scan?**
A locked message showing their existing answer, with a **Request rescan** button. Nothing changes.

## F. Camera and QR scanning (83–94)

**83. How do you read QR codes in the browser?**
Frames are drawn from the video into a canvas and decoded on the device. Chrome, Edge and Android use the built-in
`BarcodeDetector`. Other browsers use a Web Worker running zxing-wasm (ZXing C++ compiled to WebAssembly, MIT
licence), with jsQR as a last resort. No image leaves the phone; only the text of the code the user taps is used.

**84. Which camera settings do you request?**
The rear camera (`facingMode: environment`) at 1920×1080 and 30 fps. If the device rejects those constraints, the
request is retried with simpler ones. Continuous autofocus is applied where supported.

**85. How do zoom and torch work?**
`track.getCapabilities()` reports hardware zoom and torch support. If they are present, `applyConstraints` uses
them. Otherwise a digital zoom (up to 5×) scales the preview and crops the same region for decoding. The torch
button is hidden when unsupported.

**86. Why not open a code as soon as it is seen?**
The camera may see several options at once, and the phone moves. Opening the first code found could pick the
wrong one. The Lens scanner only highlights: each code gets a white outline and a pill, and nothing happens until
the user taps a pill. For answers, a confirm screen follows the tap, and only Confirm submits.

**87. How do you handle several codes in view?**
Every distinct code gets its own outline and pill, for 2–10 codes or more (tested up to 10). Tracks are keyed by
the decoded text, so one code never shows two pills. When pills would overlap, they become compact (icon plus
answer letter) and stack, and the user can pinch to zoom or press the shutter to freeze the frame.

**88. How do the outlines stay on the codes when zoomed?**
The scanner copies exactly the visible part of the video (the `object-fit: cover` crop plus the digital zoom) into
a canvas with the screen's aspect ratio. A detector's corner points then map to the screen by one scale factor,
mirrored for the front camera. Outlines are smoothed by interpolation every animation frame and kept for about
half a second after the last sighting, so they neither jitter nor blink.

**89. Which zoom gestures are supported?**
Two-finger pinch (pointer events), trackpad pinch (`ctrl+wheel`, Safari gesture events), mouse wheel, and the keys
`+`, `−` and `0`. `touch-action: none` stops the page itself from zooming or scrolling. Hardware zoom is used when
the camera reports it; otherwise a digital zoom of up to 5×. A small indicator shows the zoom, and a double-click or
double-tap on it resets to 1×.

**89e. How does a new intern get their password?**
They never receive one. Onboarding approval and **Add intern** both create a single-use, expiring activation link
(stored only as a hash). The welcome e-mail contains the link, the red ID card PDF and a credential slip PDF; the
intern sets their own password. A temporary password is used only if the administrator explicitly chooses it.

**89b. Why is attendance automatic but answers are not?**
Attendance has exactly one valid code, the user's own ID card, which the server identifies; the scanner records it
without a tap, once, and every rule (identity, geofence, server time, window, duplicates) is still checked on the
server. An assessment shows several valid codes, so the intern must choose one deliberately and then confirm.

**89c. What happens when you scan an ID card from the Scan QR button?**
It opens the permitted profile directly. The general scanner never records attendance.

**89d. How is the scanner laid out on a laptop?**
As a large centred 16:9 modal (about 82% of the width) over a dimmed, blurred page, with an optional full-screen
button. Phones keep the immersive full-screen camera.

**89f. How does the meeting-room ticket work, and why is it safe?**
The QR holds only `/t/<random token>`: no name, no booking number, no time.

- At the door, the operator's console sends the token and the chosen room to the server. The server checks, in order:
  - the token exists and was not replaced;
  - the booking is not cancelled or ended early;
  - the room is right;
  - the owner's account is active;
  - the server time is inside `[start, end)`.
- Every attempt is logged.
- Because the decision is made on the server, a changed booking is followed immediately, and the phone's clock cannot
  be used to cheat.

**89g. Can someone use a screenshot of my ticket?**
A ticket is a bearer token, so a copy works like the original. That is why the operator sees the owner's name, role
and photo and checks identity. If a copy leaked, the owner presses **Reissue**: the old QR then answers "Ticket
replaced".

**89h. Why is the ticket not used up after one scan, and why is there no checkout?**
People step out and come back. Re-entry is allowed until the booking ends, and late arrival never cancels anything.
Leaving never needs a ticket. *Record exit* is an optional log entry. *End meeting early* releases the room and stops
the ticket.

**89i. Does a green tick mean the person is in the room?**
No. It means the ticket was valid at that moment. The system does not unlock doors and is not an occupancy sensor.
Emergency exits must never depend on it.

**89a. What does a pill say, and is it safe?**
View Employee, View Intern, View Meeting Room, Select Answer A–D, Mark Attendance (own ID card on the attendance
page), a shortened domain for web links, View Text or Preview Content. The letter comes from the server and never
reveals correctness. Tokens and private details are never displayed. `javascript:`, `data:`, `file:` and similar
schemes are blocked, and web links are never opened automatically; opening one needs a separate click, with
`noopener` and `noreferrer`.

**90. How is the camera released?**
All tracks are stopped when the component unmounts, when the scan finishes, and when the page is hidden
(`visibilitychange`), for example on switching apps.

**91. What QR error-correction level do you use?**
Level M, which recovers about 15% damage. It balances density and robustness for projected codes.

**92. Why must the site use HTTPS for the camera?**
Browsers allow `getUserMedia` only in secure contexts (HTTPS or localhost). Render provides HTTPS.

**93. What alternatives exist if the camera fails?**
**Upload image** decodes a photo on the device; if it holds several codes, the user picks one from a list. The phone's own camera app can open the answer
URL directly. A USB or Bluetooth scanner can type the payload.

**94. Was the camera tested on real phones?**
No. It was tested in headless Chrome with a synthetic fake-camera video, with both engines (native and the
zxing-wasm worker). The tests covered:
- 1, 2, 6, 8 and 10 codes giving exactly that many outlines and pills, with nothing opened automatically;
- tapping a given pill choosing exactly that code;
- wheel zoom, double-click reset, a simulated two-finger pinch (to 4×) with no page scroll;
- freeze-frame, a blocked `javascript:` code, and the camera being released on close;
- answer pills "Select Answer A–D", nothing submitted before Confirm, and exactly one submission after it.

Physical Android, iPhone, trackpad and hardware-scanner checks are listed in LIVE_DEMO_GUIDE.md and still need to
be done.

## G. AI (95–106)

**95. Which AI providers are supported?**
Gemini (cloud, free tier, used in the deployment), Ollama (local, optional) and OpenAI (by configuration).

**96. What is Mode A?**
The trainer writes the question and correct answer, and the system suggests wrong options (distractors).

**97. What is Mode B?**
The trainer gives a topic, difficulty, number of questions and options (2–10). The system generates questions,
checks the answers with a second AI pass, removes duplicate or equivalent options, repairs or replaces weak
questions, and opens the result for review.

**98. Why did "1+1" fail with a 504 before?**
- Gemini's free models were overloaded at that moment.
- The fallback list had collapsed to a single model.
- When `AI_MODEL` overrode the primary model, the default primary (`gemini-3.5-flash-lite`) was left out of the
  fallbacks.
- The UI showed the configured model, which is why the error named a different one.

**99. How is it fixed?**
- Simple arithmetic never calls AI; it is computed locally.
- The fallback chain keeps every free-tier model.
- Up to 2 retry rounds with backoff when every model is busy.
- The response names the provider and model that answered.
- The trainer's inputs are kept when an error occurs.

**100. How do you generate wrong options for arithmetic?**
`simple_arithmetic()` recognises expressions like `7 x 8`. `numeric_near_misses()` then proposes plausible
mistakes: off by one, two or three, doubled or tripled, +10, ×10, sign error. Duplicates are removed, and up to 9 wrong options
are returned for 10-option questions.

**101. How do you stop the AI from giving an option equivalent to the correct answer?**
The `Candidates` filter normalises options and rejects any that equal or restate the answer. Examples: `O(E+V)`
for `O(V+E)`, `x^2+2x+1` for `x^2 + 2x + 1`, or an option containing the answer's key words.

**102. What is structured output?**
The model is asked to reply in JSON that matches a schema. The reply is parsed into Pydantic classes, and invalid
replies are retried or repaired.

**103. What is cool-down?**
A model that returned 429, 503 or 504 is skipped for a short period, so the next request goes straight to a model
that is likely to work.

**104. What is exponential backoff?**
Waiting longer after each failed round (1.5 s, then 3 s) before retrying. This avoids hammering a busy service, and
the request's overall time limit is respected.

**105. Does AI write directly to the database?**
No. Generated questions open in the editor for review, and AI company updates are proposals an admin must approve.

**106. How was the AI fix verified?**
On the live site after deployment:
- "1+1", "7 x 8" (10 options) and "12-5" (2 options) were answered locally in about 0.5 s.
- A non-arithmetic question was answered by gemini-3.5-flash-lite in 2.4 s while gemini-3.8-flash was overloaded.
- Mode B generated 2 checked questions with 4 options and with 2 options.

## H. Frontend (107–114)

**107. How does routing work?**
React Router maps URLs to page components in `App.jsx`. `RequireAuth` checks the role, and `RoleSwitch` shows the
trainer or the intern view of `/assessments/:id`.

**108. What is lazy loading and what did it achieve?**
Each page is loaded only when first opened (`React.lazy`). The initial JavaScript fell from 358 kB to 165 kB gzip.

**109. How do countdowns stay accurate on every device?**
`serverClock.js` computes the offset between the device clock and the server time on each response. Countdowns use
`closes_at − (Date.now() + offset)`.

**110. How does the live page update?**
It polls `GET …/live` every 1 s while a question runs and every 3 s otherwise, and pauses while the tab is hidden.

**111. What is `useApi`?**
A custom hook that fetches data with loading and error state. It shows the last cached response at once and then
refreshes it (stale-while-revalidate).

**112. How does the projector show only the exam while the trainer uses the dashboard?**
The projector is a second browser window with its own route, outside the signed-in application. It holds a short JWT with
another issuer, so every normal endpoint refuses it, and it can only read `GET /api/projector`. One server function
builds that answer and leaves out people, counts, unreleased questions and unreleased answers. A WebSocket only says
"ask again". The small preview in the trainer's pages draws the same data with the same component, shrunk with a CSS
transform, so it is live and not a screen recording. Time and state are on the server, so closing a window changes nothing.
Full screen uses `document.documentElement.requestFullscreen()`, plus a fixed full-window layout. Escape or leaving the page exits.
Where the browser refuses full screen (iPhone Safari), the layout still fills the window.

**113. How do you show errors to users?**
Toast notifications (sonner) and inline messages, using the server's `detail` text, which is written for users.

**114. How is branding kept consistent?**
Theme colours are CSS variables used by Tailwind classes. The AI SAMRAT logo and name come from the company
profile on every screen.

## I. Testing, deployment and limitations (115–125)

**115. How many automated tests, and what do they cover?**
362 pytest tests covering:
- authentication and roles;
- employees and imports;
- attendance windows and geofence;
- assessments, timers, sessions and rescans;
- rooms and overlaps;
- AI fallbacks and validation;
- help desk and monitoring;
- performance paths.

**116. How do you test time-dependent rules?**
A `freeze` fixture replaces the clock in the relevant modules, so a test can jump to exactly 1 second after a
deadline.

**117. How do you test AI without calling Google?**
The provider call is replaced with a scripted fake that returns prepared JSON, overloads (503) or quota errors
(429).

**118. How do you test on PostgreSQL?**
The same suite runs with `TEST_DATABASE_URL` pointing to a temporary PostgreSQL database.

**119. Which tests ran against the live site?**
Run with dummy accounts only:
- a browser test of the full session flow on the deployed site (25/25 checks);
- live API checks of arithmetic distractors, the Gemini fallback, Mode B generation and the rescan summary;
- earlier, a live end-to-end API test of every module before and after a server restart (23/23 and 6/6).

The test data was deleted afterwards.

**120. What is a cold start and how did you reduce it?**
The free server sleeps after about 15 minutes without traffic and must start again on the next request. Start-up
statements were reduced from 25 to 5, the schema check is skipped when unchanged, and the boot log reports where
the time goes. A keep-alive ping was deliberately not used.

**121. Why not keep the server awake with a ping?**
It would work around the hosting provider's free-tier rules. The project accepts the cold start and shows a clear
message instead.

**122. What are the main limitations?**
- cold start on the free tier;
- Gemini overload, which is outside our control;
- the camera not yet tested on physical phones;
- iPhone Safari offers no hardware zoom, torch or real full-screen;
- GPS can be spoofed;
- the login throttle is in memory per process.

**123. How would you scale it?**
- Run several backend instances behind a load balancer.
- Move the login throttle and AI cool-downs to a shared store such as Redis.
- Use WebSockets or Server-Sent Events instead of polling.
- Move to a paid always-on instance to remove cold starts.

**124. What would you add next?**
- Results analytics per session comparison.
- Native offline support.
- E-mail or SMS notifications.
- Physical-device testing across more phone models.

**125. What did you learn?**
- Enforce rules on the server and in the database, not just in the UI.
- Measure before optimising: Server-Timing found the 15 s dashboard.
- Design for unreliable external services with fallbacks and honest messages.
- Never claim a test that was not actually run.

**126. Can the system tell that someone opened ChatGPT?**
No. The browser reports only that the exam page was hidden or left. It cannot tell another tab from another app, a
call or a locked screen, so the reports never claim more than that.

**127. How do you avoid counting one switch twice?**
Each absence gets one id on the phone, however many events the browser fires. The phone repeats the report until the
server confirms it, and a unique rule on the attempt and id ignores the repeats.

**128. What happens when a participant refreshes or uses a second phone?**
The database allows one attempt per person, so the same attempt continues with the same order, clock and answers. The
newest tab takes over and the older one is blocked.

**129. Where are the time limit and the switch limit enforced?**
On the server. The deadline is stored with the attempt, late answers are refused, and the limit locks the attempt in
the same transaction that records the switch.

**130. Why WebSockets and polling together?**
The WebSocket makes updates immediate. Polling makes them certain: a sleeping phone or a server restart can lose a
message, so the screens also reload regularly.
