# Programming concepts used in QR IntelliScan

Each concept is explained briefly and then shown where it is actually used in this project. File links point to
the code. [SOURCE_CODE_MAP.md](SOURCE_CODE_MAP.md) gives exact line numbers.

---

## A. Architecture

### 1. Client–server and the single-page application (SPA)
The browser runs a **React** application, the client, and the **FastAPI** server holds the data and the rules.
They exchange JSON over HTTPS. The page is never reloaded: React swaps screens in the browser.
**React Router** maps URLs such as `/assessments/12` to page components (`frontend/src/App.jsx`).

### 2. REST API
Every resource has a URL, and the HTTP method says what to do:
- `GET /api/rooms` lists rooms;
- `POST /api/rooms/bookings` creates a booking;
- `PUT /api/rooms/bookings/{id}` changes it;
- `DELETE /api/assessments/{id}` deletes.

Status codes carry the outcome: 200 OK, 401 not signed in, 403 forbidden, 404 not found, 409 conflict (already
answered, time is up), 422 invalid input, 429 too many requests, 503 a dependency is unavailable.

### 3. Layered backend (router → service → model)
- **Routers** (`backend/app/routers/`) handle HTTP: they parse input, check the role and shape the response.
- **Services** (`backend/app/services/`) hold the business logic, for example `services/attendance.py` (time
  windows, geofence), `services/assessment_sessions.py` (sessions, rescans) and `services/distractors.py` (wrong
  options).
- **Models** (`backend/app/models.py`) describe the tables.

The separation keeps logic reusable and testable. For example, `room_states()` is used by both the dashboard and
the room list.

### 4. Configuration through environment variables (12-factor style)
All settings come from environment variables or `backend/.env` (`backend/app/config.py`, Pydantic Settings).
The same code runs locally (SQLite, no keys) and in the cloud (PostgreSQL, Gemini key in Render). Secrets are
never in Git; `.env.example` lists the names only.

---

## B. Backend (Python / FastAPI)

### 5. Dependency injection
FastAPI's `Depends(...)` supplies each endpoint with what it needs: a database session (`get_db`), the
signed-in user (`get_current_user`) or a role check (`require_roles("admin", "trainer")`). The endpoint function
stays short, and tests can replace a dependency.

### 6. Data validation with Pydantic
Every request body is a Pydantic class. `DistractorIn`, for instance, has `num_options: int = Field(4, ge=2,
le=10)`. Wrong types or out-of-range values are rejected with HTTP 422 before our code runs. The same idea checks
AI output: the model's JSON must fit a schema (`AIGenSet`, `AIDistractors`) or it is repaired or retried.

### 7. ORM (Object–Relational Mapping) with SQLAlchemy 2
Tables are Python classes and rows are objects: `db.get(Assessment, 5)`, `a.questions`. SQLAlchemy writes the
SQL for SQLite or PostgreSQL, so one codebase supports both.

### 8. The N+1 query problem and eager loading
Loading 10 assessments and then each one's questions separately costs 1 + 10 queries. `selectinload(...)`
loads all the related rows in one extra query instead. The assessment list went from 13 queries to 6, and the
system health page from 45 to 10.

### 9. Identity map and per-request caching
Inside one database session, SQLAlchemy keeps one object per row, but holds it only weakly. Settings rows were
therefore read again for every employee on the dashboard. `get_setting()` (`backend/app/utils.py`) now keeps the
rows in `db.info` for the life of the request. The admin dashboard fell from about 15.7 s to about 1.2–1.7 s on
the live server. The cache lives only as long as one request, so it can never serve stale data to another user.

### 10. Concurrency with a thread pool
The admin dashboard needs several independent summaries. `_in_parallel()` (`backend/app/routers/misc.py`) runs
them in a `ThreadPoolExecutor` with up to 4 workers. Each worker uses its own database session, and the response
carries a `Server-Timing` header showing how long each part took.

### 11. Connection pooling
Opening a PostgreSQL connection is slow, especially across a network, so a pool keeps 5 connections open and
allows 3 more at peak (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`). Supabase's session pooler sits in front of the
database.

### 12. Background tasks
At start-up, `lifespan()` starts two asyncio tasks:
- `_timed_ticker` closes questions whose countdown ended and auto-advances timed and live sessions;
- `_health_loop` samples system health.

Both stop cleanly on shutdown.

### 13. Middleware
Code that runs around every request (`backend/app/main.py`):
- `observe` assigns a request id and records errors;
- `security_headers` adds `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy`;
- `CORSMiddleware` allows only the site's own origin.

---

## C. Data integrity and concurrency

### 14. Constraints as the last line of defence
Rules the database enforces even if the code has a bug:
- `UNIQUE(intern_id, question_id)` on submissions;
- `UNIQUE(employee_id, work_date, window)` on attendance;
- `CHECK end_at > start_at` on bookings;
- `CHECK role IN (...)` on users.

### 15. Triggers
A database trigger rejects overlapping room bookings (`trg_booking_no_overlap`, `backend/app/database.py`). It
works even for SQL written outside the app.

### 16. Race conditions and atomic conditional updates
Two phones could try to use the same rescan permission at the same moment. Reading "is it approved?" and then
writing "used" would let both pass. `consume()` (`services/assessment_sessions.py`) does it in one statement:
`UPDATE … SET status='used' WHERE id=? AND status='approved'`. It then checks that exactly one row changed. Only
one request can win, and a test (`test_sessions_rescans.py`) checks this.

### 17. Partial uniqueness with a nullable key
"At most one open rescan request per intern and question" is enforced by `open_key`. It holds
`"<intern>:<question>"` while the request is pending or approved and is set to `NULL` when it closes. A
`UNIQUE` column allows many NULLs but only one of each value, so this works on both SQLite and PostgreSQL.

### 18. Transactions
A request's changes are committed together (`db.commit()`) or not at all. The audit-log entry is written in the
same transaction as the change it describes.

### 19. Idempotent, additive migrations
At start-up the schema is brought up to date by adding missing tables and columns only. Running the upgrade twice
changes nothing, and nothing is dropped. A fingerprint skips the check when the schema is already current.

---

## D. Security

### 20. Authentication vs authorisation
- **Authentication** answers "who are you?": sign in with a password, which yields a JWT.
- **Authorisation** answers "what may you do?": role-based access control (RBAC) with five roles (admin,
  employee, trainer, intern, tech_support), checked on the server for every endpoint.

The frontend hides buttons too, but only the server's check counts.

### 21. Password hashing (bcrypt)
Passwords are stored as bcrypt hashes with a random salt, never as plain text (`backend/app/security.py`).
bcrypt is deliberately slow, which makes guessing expensive.

### 22. JSON Web Tokens (JWT)
After sign-in the server issues a signed token (HS256, 12-hour expiry, issuer `qr-intelliscan`). The token also
carries a password version, so changing the password invalidates old tokens.

### 23. Rate limiting
Failed sign-ins are limited to 8 per IP address and username every 10 minutes (`LoginThrottle`).

### 24. Unguessable tokens in QR codes
A QR code contains a URL with a random token (`/e/<token>`, `/r/<token>`, `/a/<token>`), never an id or any
personal data. Tokens cannot be guessed, and an employee's token can be regenerated, which disables old printed
codes.

### 25. Never trust the client
The client never sends a timestamp or a score. The server decides whether time is up, whether the answer is
correct and whether a rescan is allowed. Correctness is not sent to an intern until results are released.

### 26. Privacy before cloud AI
`redact_for_cloud()` (`services/ai.py`) strips personal data patterns before any text is sent to a cloud model.
Tasks involving private data use a private provider (local Ollama). In the cloud deployment that provider is set
to `none`, so those tasks are turned off there rather than sent to Gemini.

---

## E. Frontend (React)

### 27. Components and props
The UI is built from functions that return JSX. A `QrScanner` receives props such as `capture`, `autoStart` and
`onResult`, and the same component serves attendance, room and answer scanning.

### 28. State and hooks
- `useState` holds values that change the screen.
- `useEffect` runs side effects such as starting the camera or polling.
- `useRef` keeps values that must not trigger a re-render, such as the camera stream.
- `useCallback` keeps function identity stable.

Custom hooks package logic for reuse: `useApi` (fetch with loading and error state), `useServerPoll` and
`useCountdown`.

### 29. Code splitting and lazy loading
Each page is a separate JavaScript chunk loaded with `React.lazy`, so the first download is smaller. The initial
JS went from 358 kB to 165 kB gzip.

### 30. Client-side caching (stale-while-revalidate)
`useApi` (`frontend/src/lib/hooks.js`) shows the last response for a page at once and refreshes it immediately in
the background. Returning to a page feels instant but is never left stale.

### 31. Server-authoritative time
Phone clocks can be minutes wrong. `serverClock.js` measures the offset from the server's response time, and every
countdown is computed as `closes_at − (Date.now() + offset)`. The server rejects answers after `closes_at`
whatever the browser shows.

### 32. Polling
The live page asks the server for the state every 1 s while a question runs and every 3 s otherwise. Polling is
simpler than WebSockets and works on Render's free tier. Polling pauses when the tab is hidden.

### 33. Timeouts and safe retries
`api()` (`frontend/src/lib/api.js`) aborts slow requests with `AbortController`. Only safe requests are retried,
which avoids double submissions.

### 34. Utility-first CSS (Tailwind CSS 4)
Styles are written as small classes in the markup (`flex gap-2 rounded-xl`). Themes use CSS variables, which keeps
the AI SAMRAT branding consistent.

---

## F. Camera and QR codes

### 35. How a QR code stores data
A QR code is a grid of modules with finder patterns in three corners. It stores text with Reed–Solomon error
correction; this app uses level M, which recovers about 15% damage. The `qrcode` Python library draws the codes,
and the browser reads them with the native `BarcodeDetector` or, where that is missing, `zxing-wasm` (see 37).

### 36. Media capture API
`navigator.mediaDevices.getUserMedia` requests the camera with constraints:
- `facingMode: environment` (rear camera);
- `width 1920, height 1080`;
- `focusMode: continuous`.

`track.getCapabilities()` reveals hardware zoom and the torch, which are applied with `track.applyConstraints`.
When zoom is unsupported, a digital zoom crops the image instead. Stopping every track releases the camera.

### 37. Multi-QR detection on the device (the Lens scanner)
The scanner (`frontend/src/components/LensScanner.jsx`) shows every QR code in view and lets the user tap one.
- **Two engines, one result shape.** Chrome, Edge and Android Chrome have a built-in `BarcodeDetector`, which
  returns every code in a frame with its four corner points. Other browsers (Firefox, Safari) get a **Web Worker**
  running **zxing-wasm**: the ZXing C++ reader compiled to WebAssembly (MIT licence), asked for up to 24 codes per
  frame with `tryHarder`, rotation, inversion and downscaling. The `.wasm` file is bundled with the app, so no CDN is
  contacted. **jsQR** (Apache-2.0) is kept as the last resort, run several times with each found code masked out.
- **Why a worker?** Decoding takes 20–80 ms. In a worker it never blocks the UI thread, so gestures stay smooth. A
  frame is sent only when the previous one is finished (back-pressure), so slow phones do not build a queue.
- **Privacy.** Frames are processed in the page or the worker only. No image is sent to the server or to an AI
  service; only the decoded text of the code the user taps leaves the scanner.

### 37a. Coordinate mapping
The video is shown with `object-fit: cover` and may be digitally zoomed, so the picture on screen is a crop of
the camera frame. `grab()` copies **exactly the visible region** into a canvas whose aspect ratio equals the
screen's. Then one scale factor turns any corner the detector reports into screen pixels:
`screen = canvasPoint × (containerWidth / canvasWidth)`, mirrored horizontally for the front camera. Because the
crop already includes the zoom, outlines stay on the codes at every zoom level. When the zoom changes between two
detections, existing outlines are scaled about the screen centre immediately, so they do not lag behind.

### 37b. Tracking and smoothing (no flicker, no duplicates)
Each code becomes a **track** keyed by its decoded text, so the same code is never shown twice. New corner points
are blended into the old ones each animation frame (linear interpolation, factor 0.45), which removes jitter. A
track that is not seen again disappears after a short time-to-live (about 0.5 s native, 1.1 s in the worker), so a
single missed frame does not make a pill blink. A frozen frame keeps its tracks until the user resumes.

### 37c. Pill layout and labels
- A pill is centred on its code. Its width comes from the real rendered text (`canvas.measureText`), so labels are
  never cut off.
- When pills would overlap, they switch to a compact form (icon plus answer letter) and are stacked vertically, and
  a hint suggests zooming in.
- `classify()` (`lib/qrLabel.js`) labels a code from its text: an app path gives View Employee, View Intern, View
  Meeting Room or Select Answer; a web address shows its shortened domain; anything else gives View Text or
  Preview Content. `javascript:`, `data:`, `file:` and similar schemes are marked unsafe and never opened. Tokens
  and private details are never shown on a pill.
- App codes are then looked up once with `POST /api/qr/resolve`, which adds the answer letter (never whether it is
  correct) or "Mark Attendance" for the user's own ID card on the attendance page.

### 37d. Gestures
Pointer events track two fingers; the zoom is the start zoom multiplied by the ratio of the finger distances.
Trackpad pinch arrives as `wheel` events with `ctrlKey` (Chrome, Edge) or Safari `gesturechange` events, and a plain
mouse wheel zooms in steps. Keyboard: `+`, `−`, `0` (reset), `Esc` (close). `touch-action: none` and non-passive
listeners stop the browser from zooming or scrolling the page. A double-tap or double-click on the zoom indicator
resets to 1×. Hardware zoom (`applyConstraints({ advanced: [{ zoom }] })`) is used when the camera offers it; else a
digital zoom of up to 5× crops the frame. A tap on a pill right after a pinch is ignored, so zooming cannot select
a code by accident.

### 37e. Three scanner modes from one component
- **Attendance mode** (Attendance page): the server lookup says whether a detected ID card is the signed-in user's
  own (`is_own`). Only that card is processed, automatically and exactly once (a ref guards against repeated
  requests). The browser's GPS position and the server's clock, window, geofence and duplicate checks decide the
  outcome; the scanner shows a green tick with the time, or the reason and Try again, and closes itself on success.
  Other people's cards and unrelated codes get a "Not your ID card" label that does nothing.
- **Assessment mode** (Scan answer): detection never selects; the intern taps "Select Answer B", the confirmation
  shows at once, and only Confirm submits (see 38).
- **General mode** (Scan QR button): tapping a pill routes straight to the destination the server resolved:
  profile, room, answer confirmation; links open in a new tab with `noopener`; text is previewed. It never records
  attendance.
- **Responsive layout:** a fine pointer and a wide window mean a laptop, so the camera opens as a centred 16:9 modal
  over a blurred page, with an optional full-screen button; phones get the immersive full-screen view.

### 37f. Activation links instead of passwords
Approved onboarding forms and **Add intern** create the account with an unusable password hash and a single-use,
expiring activation token (only its SHA-256 hash is stored). The welcome e-mail carries the link, the ID card PDF and a
credential slip PDF; no password is ever generated, shown or e-mailed. The person chooses their own password on
`/activate`, which consumes the token. A temporary password remains an explicit administrator choice.

### 37g. Cinema-style tickets: bearer token plus live server check

The ticket QR is a *reference*, not a credential that carries data.

- It holds a random 192-bit token in a URL, `/t/<token>`. Every scan is looked up on the server, so the server's
  current booking row and the server clock decide.
- This is why a modified booking is followed at once, and why a cancelled or ended booking stops working at once.
- Reissuing swaps the token. The old token's SHA-256 prefix stays in the log, so a replaced ticket can be told apart
  from a forged one.
- Because a bearer ticket can be copied, it is not treated as proof of identity: the operator sees the owner's
  details.
- Time windows are half-open, `[start, end)`.
- The log stores outcomes, never tokens.
- A granted scan is an *authorisation*, not an *occupancy* measurement.
- Exit never depends on the system.

### 38. Two-step commit (detect → tap → preview → confirm)
Detecting a code never does anything: the user must tap its pill. Even then, an answer is not submitted. The server first validates without writing (preview), the intern checks the
option, and only then does Confirm send the answer. This prevents accidental answers.

---

## G. AI

### 39. Large language models with structured output
Gemini is asked for JSON that matches a schema, and the reply is parsed into Pydantic models. Invalid replies are
repaired or retried; nothing unvalidated reaches the database.

### 40. Fallback chain, cool-down and exponential backoff
- If a model is overloaded (503), slow (504) or out of quota (429), the next model in the chain is tried, and the
  busy model is "cooled down" for a while.
- If every model is busy, up to 2 more rounds are made with growing pauses (1.5 s, then 3 s), within the request's
  time budget.
- The response names the model that actually answered.

### 41. Deterministic logic before AI
Simple arithmetic such as "1+1" or "7 x 8" does not need a language model. `simple_arithmetic()` detects it, and
`numeric_near_misses()` produces plausible wrong answers (off by one, doubled, sign error, ×10). The results are
instant and always correct, with 2–10 options.

### 42. Generate → verify → repair
Full question generation (`services/question_gen.py`) runs in stages:
1. Questions are generated in batches.
2. A second AI call checks each answer.
3. Duplicate or equivalent options are filtered (for example, `O(V+E)` and `O(E+V)` are the same).
4. Weak questions are repaired or replaced.

The exact number of questions requested is the target, and a shortfall is reported honestly.

---

## H. Testing and delivery

### 43. Automated tests with pytest
592 tests cover every area. The suite runs on a temporary database created for the test run, never on real data. `freeze` sets a fake clock so time-based
rules (countdowns, windows) are tested exactly. The AI is replaced by a scripted fake, so tests never call Google.
The same suite runs on SQLite and PostgreSQL.

### 44. End-to-end browser tests
A headless Chrome script (`puppeteer-core`) drove the real UI with a fake camera feed made from a generated video file.
This was a development tool used for verification, and it is not part of the delivered repository.

### 45. Continuous deployment
Pushing to the `main` branch on GitHub makes Render rebuild the changed service automatically: the backend as a
Python web service, the frontend as a static site.

### 46. Cold start on a free tier
Render's free web service sleeps after 15 minutes without traffic, and the first request then waits while it
starts. The app shows a "waking the server" notice (`WakeNotice`) instead of failing. Start-up work was reduced
(25 → 5 bootstrap statements, schema check skipped when unchanged). No artificial keep-alive pings are used.

### 47. Observability
The project records several kinds of operational data:
- request ids;
- an audit log of every important action (`activity_logs`);
- health samples;
- error events with sanitised details;
- a `Server-Timing` header on the dashboard;
- boot timing in the server log (interpreter start, imports, start-up).

### 48. Pushing events with WebSockets
`services/realtime.py` keeps the open sockets in memory and `lib/live.jsx` connects each signed-in browser. The token
travels in the first message, because a URL would be logged. Messages are sent only after the database commit, and
they are only hints: the screen then reloads from the API. Polling continues, so a lost message causes a delay and
never wrong data.

### 49. Idempotent event reporting
An absence from the exam page gets one id. The phone sends it with `sendBeacon`, stores it, and repeats it until the
server confirms. A unique rule on (attempt, id) makes repeats harmless. Delivery is therefore "at least once" and
counting is "exactly once".

### 50. Row locking with a version counter
`attempts.lock()` first runs an UPDATE that raises `rev`, which locks the row on PostgreSQL and takes the write lock
on SQLite. Only then does it read the attempt. An answer and a termination arriving together are handled one after
the other.

### 51. Untrusted documents and AI
PDF text is passed as delimited data with a rule never to follow instructions inside it. The result is also checked:
the quoted evidence must really occur in the document, otherwise the question is dropped.
