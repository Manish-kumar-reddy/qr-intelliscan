# Source code map

How to find the code behind any screen. Part 1 follows the important flows step by step, from the button in the
browser to the database. Part 2 is generated from the source and lists every API call made by every page and
component, with the backend function that answers it.

Line numbers are those of the commit this file was delivered with. If you edit code, search for the function name
shown here; it will still be correct even if the line has moved.

## Folder layout

| Folder | What lives there |
|---|---|
| `backend/app/main.py` | FastAPI app: start-up (`lifespan`), middleware, error format, `/api/health` |
| `backend/app/config.py` | Every setting, read from environment variables or `backend/.env` |
| `backend/app/database.py` | Engine, connection pool, schema creation and upgrade, booking-overlap triggers |
| `backend/app/models.py` | All 39 tables as SQLAlchemy classes |
| `backend/app/security.py` | bcrypt password hashing, JWT tokens, role guards, sign-in throttle |
| `backend/app/utils.py` | Time zones, audit log, settings store, QR URL building and parsing |
| `backend/app/routers/` | One file per area; each function is one HTTP endpoint |
| `backend/app/services/` | Business logic used by the routers (attendance, rooms, AI, distractors, sessions, …) |
| `backend/tests/` | pytest suite (592 tests, run on SQLite and on PostgreSQL) |
| `frontend/src/App.jsx` | All page routes and role guards |
| `frontend/src/pages/` | One file per screen |
| `frontend/src/components/` | Reusable parts: Lens QR scanner (attendance / assessment / general modes), timers, dialogs, session/rescan UI, layout |
| `frontend/src/lib/` | API client, sign-in state, server clock, QR worker (zxing-wasm), QR labels, image-file decoding |

## Page routes ([App.jsx](../frontend/src/App.jsx#L91))

| URL | Page file | Who |
|---|---|---|
| `/login` | [Login.jsx](../frontend/src/pages/Login.jsx) | everyone |
| `/e/:token` | [public/EmployeeProfile.jsx](../frontend/src/pages/public/EmployeeProfile.jsx) | public (employee QR) |
| `/s/:token` | [public/InternProfile.jsx](../frontend/src/pages/public/InternProfile.jsx) | public (intern profile) |
| `/f/:token` | [public/OnboardingForm.jsx](../frontend/src/pages/public/OnboardingForm.jsx) | public (collection form) |
| `/` | [Dashboard.jsx](../frontend/src/pages/Dashboard.jsx#L17) | signed in (one dashboard per role) |
| `/employees`, `/employees/import`, `/company` | Employees.jsx, EmployeeImport.jsx, Company.jsx | admin |
| `/attendance` | [Attendance.jsx](../frontend/src/pages/Attendance.jsx#L20) | admin, employee |
| `/assessments` | [Assessments.jsx](../frontend/src/pages/Assessments.jsx#L14) | everyone |
| `/assessments/rescans` | [Rescans.jsx](../frontend/src/pages/Rescans.jsx#L7) | admin, trainer |
| `/assessments/new`, `/assessments/:id/edit` | [AssessmentEditor.jsx](../frontend/src/pages/AssessmentEditor.jsx#L22) | admin, trainer |
| `/assessments/:id/live` | [LiveSession.jsx](../frontend/src/pages/LiveSession.jsx#L21) | admin, trainer |
| `/assessments/:id` | [AssessmentDetail.jsx](../frontend/src/pages/AssessmentDetail.jsx#L26) (staff) or [InternAssessment.jsx](../frontend/src/pages/InternAssessment.jsx#L12) (participants) | |
| `/assessments/:id/exam` | [Exam.jsx](../frontend/src/pages/Exam.jsx) | employee, intern (assigned) |
| `/assessments/:id/monitor` | [Monitor.jsx](../frontend/src/pages/Monitor.jsx) | admin, trainer |
| `/groups` | [Groups.jsx](../frontend/src/pages/Groups.jsx) | admin, trainer |
| `/scan`, `/a/:token` | [ScanAnswer.jsx](../frontend/src/pages/ScanAnswer.jsx#L20) | employee, intern |
| `/rooms`, `/rooms/:id`, `/r/:token`, `/bookings` | Rooms.jsx, RoomDetail.jsx, MyBookings.jsx | everyone / staff |
| `/ai`, `/reports`, `/settings` | AIAssistant.jsx, Reports.jsx, Settings.jsx | admin |
| `/help`, `/support`, `/system` | Help.jsx, SupportDesk.jsx, SystemHealth.jsx | everyone / support staff |

Every page, including Login, is loaded lazily (`React.lazy`, [App.jsx](../frontend/src/App.jsx#L11)), so the browser
downloads a page's code only when it is opened.

---

# Part 1: Flows

## Flow 1: Sign in

| Step | Where |
|---|---|
| User submits the form | [Login.jsx `submit`](../frontend/src/pages/Login.jsx#L36) |
| Request | `POST /api/auth/login` through [`api()`](../frontend/src/lib/api.js#L114) |
| Throttle check (8 failures / 10 min) | [security.py `LoginThrottle`](../backend/app/security.py#L148) |
| Password check (bcrypt) | [auth.py `login`](../backend/app/routers/auth.py#L46) → [`verify_password`](../backend/app/security.py#L29) |
| Token issued (JWT HS256, 12 h) | [`create_access_token`](../backend/app/security.py#L85) |
| Token stored and sent on every request | [api.js `tokenStore`](../frontend/src/lib/api.js#L11), [auth.jsx `AppProviders`](../frontend/src/lib/auth.jsx#L9) |
| Every protected request | [`get_current_user`](../backend/app/security.py#L113), [`require_roles`](../backend/app/security.py#L162) |
| Tables | `users`, `activity_logs` |

## Flow 2: Answering a question by QR (Lens scanner, tap to choose, then confirm)

| Step | Where |
|---|---|
| Scan page opens the full-screen Lens camera at once (`autoStart`) | [ScanAnswer.jsx](../frontend/src/pages/ScanAnswer.jsx#L100) → [QrScanner.jsx](../frontend/src/components/QrScanner.jsx#L19) → [LensScanner.jsx](../frontend/src/components/LensScanner.jsx#L130) |
| Camera opens (rear, 1920×1080 ideal, continuous focus, hardware zoom/torch if offered) | [`startCamera`](../frontend/src/components/LensScanner.jsx#L350) |
| Every visible QR is found, outlined and given a pill | [detection loop](../frontend/src/components/LensScanner.jsx#L430), [`grab`](../frontend/src/components/LensScanner.jsx#L297), [`detectCanvas`](../frontend/src/components/LensScanner.jsx#L326), [`ingest`](../frontend/src/components/LensScanner.jsx#L240), [`layoutPills`](../frontend/src/components/LensScanner.jsx#L125) |
| Pills read "Select Answer A/B/C/D" (letter only, never correctness) | [`resolveOnce`](../frontend/src/components/LensScanner.jsx#L57) → `POST /api/assessments/scan/identify` for answers, `POST /api/qr/resolve` for other codes → [qrLabel.js `refine`](../frontend/src/lib/qrLabel.js#L33) |
| Intern taps one pill; nothing happens on detection alone | [`choose`](../frontend/src/components/LensScanner.jsx#L626) |
| Preview (no write) | [ScanAnswer.jsx `preview`](../frontend/src/pages/ScanAnswer.jsx#L26) → `GET /api/assessments/scan/preview` → [`scan_preview`](../backend/app/routers/assessments.py#L987) |
| Shared checks: token, participant, session, time, duplicate, rescan | [`_scan_context`](../backend/app/routers/assessments.py#L894), [`_assert_open`](../backend/app/routers/assessments.py#L855), [`_usable_grant`](../backend/app/routers/assessments.py#L884), [`_duplicate_error`](../backend/app/routers/assessments.py#L950) |
| Confirm screen with countdown | [`ConfirmTimed`](../frontend/src/pages/ScanAnswer.jsx#L181) |
| Confirm → submit (all checks run again) | [ScanAnswer.jsx `submit`](../frontend/src/pages/ScanAnswer.jsx#L36) → `POST /api/assessments/scan` → [`submit`](../backend/app/routers/assessments.py#L1007) |
| Tables | `answer_options` (token lookup), `questions`, `assessments`, `submissions`, `rescan_grants`, `activity_logs` |

## Flow 2b: The Lens scanner in detail (used by every camera scan)

One component, [LensScanner.jsx](../frontend/src/components/LensScanner.jsx), is used by the global **Scan QR**
button, the answer page, employee and intern attendance and **QR Tools**. [QrScanner.jsx](../frontend/src/components/QrScanner.jsx#L19)
wraps it with the **Upload image** and hardware **Scanner** (keyboard-wedge) tabs.

| Step | Where |
|---|---|
| Full screen (Fullscreen API, otherwise a fixed full-viewport layer); page scroll locked | [LensScanner.jsx](../frontend/src/components/LensScanner.jsx#L95) |
| Engine choice: native `BarcodeDetector` if the browser has it, otherwise a Web Worker | [`hasNativeQr`](../frontend/src/components/LensScanner.jsx#L75) |
| Worker: zxing-wasm (many codes per frame), jsQR multi-pass as last resort | [qrWorker.js `zxing`](../frontend/src/lib/qrWorker.js#L18), [`jsqrMulti`](../frontend/src/lib/qrWorker.js#L26) |
| Visible region of the video copied to a canvas (object-cover crop + digital zoom) | [`grab`](../frontend/src/components/LensScanner.jsx#L297) |
| Corner points mapped to screen; tracks keyed by payload, smoothed each animation frame | [`ingest`](../frontend/src/components/LensScanner.jsx#L240), [rAF smoothing](../frontend/src/components/LensScanner.jsx#L175) |
| Rounded white outline per code | [`outlinePath`](../frontend/src/components/LensScanner.jsx#L99) |
| Pill placement, real text width, compact pills when crowded | [`textWidth`](../frontend/src/components/LensScanner.jsx#L118), [`layoutPills`](../frontend/src/components/LensScanner.jsx#L125) |
| Labels and safety (unsafe schemes blocked; no tokens shown) | [qrLabel.js `classify`](../frontend/src/lib/qrLabel.js#L13), [`refine`](../frontend/src/lib/qrLabel.js#L35), [`safeHttpUrl`](../frontend/src/lib/qrLabel.js#L51) |
| Pinch, trackpad pinch, wheel, Safari gesture events, keyboard | [gesture effect](../frontend/src/components/LensScanner.jsx#L371), [`applyZoom`](../frontend/src/components/LensScanner.jsx#L484) |
| Shutter freezes the frame (thorough decode, codes stay tappable) | [`freezeOn`](../frontend/src/components/LensScanner.jsx#L587) |
| Upload image (several codes → a choice list) | [qrFile.js `decodeImageFile`](../frontend/src/lib/qrFile.js#L3), [QrScanner.jsx `onFile`](../frontend/src/components/QrScanner.jsx#L30) |
| Server label lookup (answer letter, own ID card) | [misc.py `resolve`](../backend/app/routers/misc.py#L374) |
| Desktop: large centred 16:9 modal over a blurred page, optional full screen; phones: immersive | [layout](../frontend/src/components/LensScanner.jsx#L462), [`toggleFull`](../frontend/src/components/LensScanner.jsx#L530) |
| Attendance mode: own ID processed automatically once; others labelled "Not your ID card" | [`fire`](../frontend/src/components/LensScanner.jsx#L190), [qrLabel.js `refine`](../frontend/src/lib/qrLabel.js#L33), [Attendance.jsx `autoProcess`](../frontend/src/pages/Attendance.jsx#L67) |
| General mode: tap routes directly (profile, room, answer confirm, link, text preview) | [UniversalScan.jsx](../frontend/src/components/layout/UniversalScan.jsx) |
| Hardware (keyboard-wedge) scanner inside the camera view | [wedge listener](../frontend/src/components/LensScanner.jsx#L352) |

## Flow 2c: Interns without a record, Add intern, demo intern

| Step | Where |
|---|---|
| Legacy demo `student` renamed to `intern` in place + complete AISINT demo record (start-up, idempotent) | [seed.py `upgrade_demo_intern`](../backend/app/seed.py), called from [main.py `bootstrap`](../backend/app/main.py) |
| `student` still signs in (alias to the demo intern) | [auth.py `login`](../backend/app/routers/auth.py) |
| Add intern: activation link by default (temporary password only if chosen), same rules as onboarding | [interns.py `create_intern`](../backend/app/routers/interns.py) → [Interns.jsx `CreatedDialog`](../frontend/src/pages/Interns.jsx) (Copy activation link) |
| Intern onboarding e-mail: form → approve → welcome e-mail with red ID card PDF, credential slip PDF, activation link (no password) | [collect.py `approve`](../backend/app/services/collect.py), [onboarding.py `send`](../backend/app/routers/onboarding.py), [delivery.py](../backend/app/services/delivery.py), [activation.py](../backend/app/services/activation.py) |
| Intern accounts with no record; create one (name only, nothing invented); edit details; Add intern | [interns.py `unlinked`, `link_existing`, `update_intern`, `create_intern`](../backend/app/routers/interns.py) → [Interns.jsx `InternForm`](../frontend/src/pages/Interns.jsx) |
| ID card waits for department, designation and both dates | [interns.py `missing_fields`](../backend/app/routers/interns.py), [InternIdCard.jsx](../frontend/src/pages/InternIdCard.jsx) |

## Flow 3: Running a live session (projector)

| Step | Where |
|---|---|
| Lifecycle buttons (Run live / Resume live / Run again / Close) | server decides in [`actions_for`](../backend/app/routers/assessments.py#L403); shown by [AssessmentDetail.jsx](../frontend/src/pages/AssessmentDetail.jsx#L26) |
| Live page polls the server state (every 1 s while a question runs, otherwise every 3 s) | [LiveSession.jsx](../frontend/src/pages/LiveSession.jsx#L27) → [serverClock.js `useServerPoll`](../frontend/src/lib/serverClock.js#L39) → `GET …/live` → [`live_state`](../backend/app/routers/assessments.py#L1478) / [`live_out`](../backend/app/routers/assessments.py#L1426) |
| Start question | [LiveSession.jsx `start`](../frontend/src/pages/LiveSession.jsx#L97) → [`live_start`](../backend/app/routers/assessments.py#L1543) |
| −15 s / +15 s / +1 min | [timer.jsx `AdjustTime`](../frontend/src/components/timer.jsx#L246) → [`live_adjust`](../backend/app/routers/assessments.py#L1641) |
| End now (confirmation dialog) | [LiveSession.jsx `stop`](../frontend/src/pages/LiveSession.jsx#L98) → [`live_stop`](../backend/app/routers/assessments.py#L1625) |
| Countdown display corrected to server time | [`useCountdown`](../frontend/src/lib/serverClock.js#L75), [`noteServerTime`](../frontend/src/lib/serverClock.js#L15) |
| Auto-advance and auto-close when the last question ends | [`advance`](../backend/app/routers/assessments.py#L221), [`_close_finished_live`](../backend/app/routers/assessments.py#L263), background ticker [`_timed_ticker`](../backend/app/main.py#L128) → [`advance_due`](../backend/app/routers/assessments.py#L334) |
| Projector window: key, what it may show, push messages | [projector.py `open_key`](../backend/app/services/projector.py), [projector.py `presentation`](../backend/app/routers/projector.py), [realtime.py `stage_changed`](../backend/app/services/realtime.py) |
| Projector page (own window, no sign-in) | [lib/projector.js `useProjectorFeed`](../frontend/src/lib/projector.js), [Projector.jsx](../frontend/src/pages/Projector.jsx), [ProjectorStage.jsx](../frontend/src/components/ProjectorStage.jsx) |
| Floating preview on every other page | [FloatingAssessment.jsx](../frontend/src/components/FloatingAssessment.jsx), [lib/mini.js](../frontend/src/lib/mini.js) |
| Tables | `assessments` (`projector_view`), `questions` (`opened_at`, `closes_at`) |

## Flow 4: Run again (a new independent session)

| Step | Where |
|---|---|
| Dialog with three choices; all settings on [RunAgain.jsx](../frontend/src/pages/RunAgain.jsx) | [sessions.jsx `RunAgainDialog`](../frontend/src/components/sessions.jsx#L86), [`AudiencePicker`](../frontend/src/components/Audience.jsx#L29) |
| Request | `POST /api/assessments/{id}/run-again` → [sessions.py `run_again`](../backend/app/routers/sessions.py#L68) |
| Copy questions and options with new tokens; next session number | [`copy_assessment`](../backend/app/services/assessment_sessions.py#L145) |
| Old session's QR codes rejected | [`_assert_open`](../backend/app/routers/assessments.py#L855) (`reason: old_session`) |
| Who may answer | [`normalise_audience`](../backend/app/services/assessment_sessions.py#L37), [`assert_participant`](../backend/app/services/assessment_sessions.py#L102) |
| Session history and CSV per session | [`SessionsDialog`](../frontend/src/components/sessions.jsx#L78) → [sessions.py `sessions`](../backend/app/routers/sessions.py#L100) |
| Tables | `assessments` (`series_id`, `session_no`, `session_label`, `audience`), `questions`, `answer_options` |

## Flow 5: Rescan request and approval

| Step | Where |
|---|---|
| Intern asks, with a reason | [InternAssessment.jsx `RescanControls`](../frontend/src/pages/InternAssessment.jsx#L97), [sessions.jsx `RequestRescanDialog`](../frontend/src/components/sessions.jsx#L277) → [`request_rescan`](../backend/app/routers/sessions.py#L316) |
| No duplicate open request | unique `rescan_grants.open_key`, [`find_open`](../backend/app/services/assessment_sessions.py#L204) |
| Trainer sees requests; approves or rejects | [Rescans.jsx](../frontend/src/pages/Rescans.jsx#L7), [`RescanManager`](../frontend/src/components/sessions.jsx#L115), [`DecideDialog`](../frontend/src/components/sessions.jsx#L147) → [`decide`](../backend/app/routers/sessions.py#L360) |
| Direct grant by staff | [`GrantRescanDialog`](../frontend/src/components/sessions.jsx#L180) → [`grant`](../backend/app/routers/sessions.py#L386) |
| Individual time window | [`window_for`](../backend/app/services/assessment_sessions.py#L226), [`grant_window_valid`](../backend/app/services/assessment_sessions.py#L185) |
| Intern scans again; grant used once, atomically | [`submit`](../backend/app/routers/assessments.py#L1007) → [`consume`](../backend/app/services/assessment_sessions.py#L208); original kept by [`snapshot_original`](../backend/app/services/assessment_sessions.py#L220) |
| Expiry (window passed, results released) | [`refresh`](../backend/app/services/assessment_sessions.py#L195) |
| Tables | `rescan_grants`, `submissions`, `activity_logs` |

## Flow 6: AI wrong options (Mode A) and AI question generation (Mode B)

| Step | Where |
|---|---|
| Trainer types question and answer, clicks AI | [AssessmentEditor.jsx `AssistPanel`](../frontend/src/pages/AssessmentEditor.jsx#L178) → [`ai_distractors`](../backend/app/routers/assessments.py#L1692) |
| Simple arithmetic is computed locally (no AI) | [distractors.py `simple_arithmetic`](../backend/app/services/distractors.py#L468), [`numeric_near_misses`](../backend/app/services/distractors.py#L403) |
| Classify question type; filter equivalent or duplicate options | [`classify`](../backend/app/services/distractors.py#L176), [`Candidates`](../backend/app/services/distractors.py#L292) |
| Call Gemini with model fallback and bounded retries | [ai.py `generate_structured`](../backend/app/services/ai.py#L587), [`gemini_chain`](../backend/app/services/ai.py#L253), [`cool_down`](../backend/app/services/ai.py#L224) |
| Full generation with verify and repair | [AssessmentEditor.jsx `GeneratePanel`](../frontend/src/pages/AssessmentEditor.jsx#L243) → `POST /api/assessments/ai/generate/jobs` → [question_gen.py `generate`](../backend/app/services/question_gen.py#L181) |
| Model actually used is shown | response fields `provider`, `model`, `note`; [`ai_status`](../backend/app/services/ai.py#L283) (`chain`, `last_model`) |

## Flow 7: QR + GPS attendance

| Step | Where |
|---|---|
| Browser gets GPS position | [Attendance.jsx `getPosition`](../frontend/src/pages/Attendance.jsx#L26) |
| Employee scans their own ID QR | [`SelfAttendance`](../frontend/src/pages/Attendance.jsx#L40) → `POST /api/attendance/scan` → [`scan`](../backend/app/routers/attendance.py#L89) |
| Window check (IST 10:00–10:30, 14:00–14:30, 17:30–18:00 by default) | [services/attendance.py `current_window`](../backend/app/services/attendance.py#L23) |
| Distance to the nearest office (haversine) | [`haversine_m`](../backend/app/services/attendance.py#L70), [`nearest_office`](../backend/app/services/attendance.py#L78) |
| Tables | `attendance_records` (unique employee + day + window), `office_locations`, `employees` |

## Flow 8: Room booking

| Step | Where |
|---|---|
| Room list with live state | [rooms.py `list_rooms`](../backend/app/routers/rooms.py#L77) → [services/rooms.py `room_states`](../backend/app/services/rooms.py#L39) (one query for all rooms) |
| Book | `POST /api/rooms/bookings` → [`create_booking`](../backend/app/routers/rooms.py#L308) |
| Overlap blocked by the database | trigger in [database.py](../backend/app/database.py#L59) (SQLite) and [PostgreSQL trigger](../backend/app/database.py#L173) |
| AI room finder | [`ai_find`](../backend/app/routers/rooms.py#L417) → [`find_free_rooms`](../backend/app/services/rooms.py#L94) |
| Tables | `meeting_rooms`, `room_bookings` |

## Flow 8b: Room entry ticket (cinema style)

| Step | Where |
|---|---|
| Owner opens the ticket | [MyBookings.jsx](../frontend/src/pages/MyBookings.jsx) → [tickets.jsx `TicketDialog`](../frontend/src/components/tickets.jsx) → `GET /api/room-entry/bookings/{id}/ticket` → [room_entry.py `get_ticket`](../backend/app/routers/room_entry.py) → [services/room_tickets.py `ensure_token`](../backend/app/services/room_tickets.py) |
| Printable ticket | [`ticket_image`, `ticket_pdf`](../backend/app/services/room_tickets.py) (Pillow; same logo helper as ID cards) |
| Operator console | [RoomEntry.jsx](../frontend/src/pages/RoomEntry.jsx) (room choice, Entry / Exit mode, USB scanner box, result panel, log, operators) |
| Continuous camera mode | [LensScanner.jsx](../frontend/src/components/LensScanner.jsx) `intent="room_entry"`: tickets are sent automatically, with a 4 s cooldown per ticket, then the scanner returns to ready |
| Verification | `POST /api/room-entry/verify` → [room_tickets.py `verify`](../backend/app/services/room_tickets.py): check order, server clock, 5 s duplicate window, every attempt logged |
| Exit / end early | `POST /api/room-entry/exit` → [`record_exit`](../backend/app/services/room_tickets.py); `POST /api/rooms/bookings/{id}/end` → [rooms.py `end_booking_early`](../backend/app/routers/rooms.py) |
| General scanner | [qrLabel.js](../frontend/src/lib/qrLabel.js) kind `ticket` → [TicketView.jsx](../frontend/src/pages/TicketView.jsx) (read-only) |
| Tests | [tests/test_room_entry.py](../backend/tests/test_room_entry.py) |
| Tables | `room_bookings.ticket_token`, `room_bookings.ended_early_at`, `room_entry_events` |

## Flow 8c: Mobile exam and monitoring
1. Trainer publishes: `publish()` in `routers/assessments.py` → `announce()` → `call_participants()` → `realtime.commit()` sends
   `assessment_started` to the assigned people who are signed in.
2. `lib/live.jsx` opens `/assessments/:id/exam` (mobile) or `/scan?assessment=:id` (QR).
3. `pages/Exam.jsx` → `useProctor().join()` → `routers/exam.py` creates or continues the attempt.
4. Each tap → `PUT /answers` → `attempts.save_answers()`.
5. Leaving the page → `Monitor.begin()` → beacon `/api/exam/report` → `attempts.record()` → warning or lock → push to the
   phone and to `pages/Monitor.jsx`.
   QR assessments: the same monitor runs in `lib/qrSession.jsx` above the pages. `lib/blackout.js` hides the content first.
   Full screen: `Monitor.gate()` in `lib/proctor.js` shows the start and resume pages.
   Privacy scanner: `components/LensScanner.jsx` asks `POST /scan/identify` for the letter only; `lib/scanGuide.js` places marks and hints.
   Single QR per question: `components/SingleQrStage.jsx` (big screen) shows the code of `services/question_codes.py`;
   `components/SingleAnswer.jsx` (phone) scans → `POST /scan/question` → letters → `POST /scan/answer` → waits for
   `tell_question()` or `GET /scan/status`.
   Scan first: `live_start()` opens scanning → `_note_scan()` → `live_reveal()` → `scan/status` gives the permission to answer.
   QR-Only scanner: `lib/qrPath.js` draws the code from its checked content.
6. Advanced level: `lib/live.jsx` keeps the person on the assessment page and remembers the lock across a refresh;
   `attempts.held_in()` and `security.py` answer 423 for other data.
7. Live camera: `lib/camera.js` → `faceDetect.js` → `faceRules.js` → event. Video: `lib/rtc.js` ↔ `_camera_signal()` in
   `routers/exam.py` (connection data only) ↔ `components/CameraGrid.jsx`.
8. Participants: `components/Audience.jsx` → `services/audience.py`; the list is frozen at publishing.
9. Trainer actions → `warn`, `terminate`, `decision` in `routers/exam.py`. Reports → `services/assessment_reports.py`.

## Flow 9: Start-up of the server

| Step | Where |
|---|---|
| Import timing captured | top and bottom of [main.py](../backend/app/main.py) (`_IMPORT_T0`, `_IMPORTS_DONE`), [`_boot_timing`](../backend/app/main.py#L189) |
| Schema created or upgraded (skipped if fingerprint unchanged) | [`lifespan`](../backend/app/main.py#L202) → [`bootstrap`](../backend/app/main.py#L46) → [`create_schema`](../backend/app/database.py#L146), [`schema_fingerprint`](../backend/app/database.py#L173) |
| Background tasks: timer ticker, health sampling | [`_timed_ticker`](../backend/app/main.py#L128), [`_health_loop`](../backend/app/main.py#L154) |
| Health endpoints | [`health`](../backend/app/main.py#L328), [`ready`](../backend/app/main.py#L333) |

---

# Part 2: Every API call by file (generated)

Each row: the line in the frontend file, the request it sends, and the backend function that handles it.

#### [AIAssistant.jsx](../frontend/src/pages/AIAssistant.jsx) — `AIAssistant`

| Line | Request | Backend function |
|---:|---|---|
| [22](../frontend/src/pages/AIAssistant.jsx#L22) | `GET /api/ai/status` | `get_ai_status()` — [misc.py:207](../backend/app/routers/misc.py#L207) |
| [23](../frontend/src/pages/AIAssistant.jsx#L23) | `GET /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |
| [38](../frontend/src/pages/AIAssistant.jsx#L38) | `POST /api/ai/assistant` | `assistant()` — [misc.py:255](../backend/app/routers/misc.py#L255) |

#### [Account.jsx](../frontend/src/pages/Account.jsx) — `Account`

| Line | Request | Backend function |
|---:|---|---|
| [18](../frontend/src/pages/Account.jsx#L18) | `POST /api/auth/change-password` | `change_password()` — [auth.py:82](../backend/app/routers/auth.py#L82) |

#### [AssessmentDetail.jsx](../frontend/src/pages/AssessmentDetail.jsx) — `AssessmentDetail`

| Line | Request | Backend function |
|---:|---|---|
| [34](../frontend/src/pages/AssessmentDetail.jsx#L34) | `GET /api/assessments/${id}` | `get_one()` — [assessments.py:622](../backend/app/routers/assessments.py#L622) |
| [35](../frontend/src/pages/AssessmentDetail.jsx#L35) | `GET /api/assessments/${id}/results` | `results()` — [assessments.py:816](../backend/app/routers/assessments.py#L816) |
| [48](../frontend/src/pages/AssessmentDetail.jsx#L48) | `POST /api/assessments/${id}/duplicate` | `duplicate()` — [sessions.py:134](../backend/app/routers/sessions.py#L134) |
| [51](../frontend/src/pages/AssessmentDetail.jsx#L51) | `POST /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [82](../frontend/src/pages/AssessmentDetail.jsx#L82) | `GET /api/assessments/${id}/results.csv` | `results_csv()` — [assessments.py:823](../backend/app/routers/assessments.py#L823) |
| [86](../frontend/src/pages/AssessmentDetail.jsx#L86) | `DELETE /api/assessments/${id}` | `delete()` — [assessments.py:736](../backend/app/routers/assessments.py#L736) |
| [185](../frontend/src/pages/AssessmentDetail.jsx#L185) | `GET /api/assessments/${a.id}/live` | `live_state()` — [assessments.py:1478](../backend/app/routers/assessments.py#L1478) |
| [220](../frontend/src/pages/AssessmentDetail.jsx#L220) | `GET /api/assessments/${a.id}/live` | `live_state()` — [assessments.py:1478](../backend/app/routers/assessments.py#L1478) |
| [302](../frontend/src/pages/AssessmentDetail.jsx#L302) | `PATCH /api/assessments/${a.id}/schedule` | `schedule()` — [assessments.py:647](../backend/app/routers/assessments.py#L647) |
| [319](../frontend/src/pages/AssessmentDetail.jsx#L319) | `GET /api/assessments/${id}/live` | `live_state()` — [assessments.py:1478](../backend/app/routers/assessments.py#L1478) |
| [330](../frontend/src/pages/AssessmentDetail.jsx#L330) | `POST /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |

#### [AssessmentEditor.jsx](../frontend/src/pages/AssessmentEditor.jsx) — `AssessmentEditor`

| Line | Request | Backend function |
|---:|---|---|
| [39](../frontend/src/pages/AssessmentEditor.jsx#L39) | `GET /api/ai/status` | `get_ai_status()` — [misc.py:207](../backend/app/routers/misc.py#L207) |
| [56](../frontend/src/pages/AssessmentEditor.jsx#L56) | `GET /api/assessments/${id}` | `get_one()` — [assessments.py:622](../backend/app/routers/assessments.py#L622) |
| [95](../frontend/src/pages/AssessmentEditor.jsx#L95) | `POST /api/assessment-audience/preview` | `audience_preview()` — [sessions.py:183](../backend/app/routers/sessions.py#L183) |
| [103](../frontend/src/pages/AssessmentEditor.jsx#L103) | `PUT /api/assessments/${id}` | `update()` — [assessments.py:629](../backend/app/routers/assessments.py#L629) |
| [103](../frontend/src/pages/AssessmentEditor.jsx#L103) | `PUT /api/assessments` | `list_assessments()` — [assessments.py:514](../backend/app/routers/assessments.py#L514) |
| [104](../frontend/src/pages/AssessmentEditor.jsx#L104) | `POST /api/assessments/${a.id}/publish` | `publish()` — [assessments.py:671](../backend/app/routers/assessments.py#L671) |
| [242](../frontend/src/pages/AssessmentEditor.jsx#L242) | `POST /api/assessments/ai/distractors` | `ai_distractors()` — [assessments.py:1692](../backend/app/routers/assessments.py#L1692) |
| [304](../frontend/src/pages/AssessmentEditor.jsx#L304) | `GET /api/assessments/ai/generate/jobs/${job.id}` | `ai_generate_job_status()` — [assessments.py:1829](../backend/app/routers/assessments.py#L1829) |
| [328](../frontend/src/pages/AssessmentEditor.jsx#L328) | `POST /api/assessments/ai/generate/jobs` | `ai_generate_job()` — [assessments.py:1777](../backend/app/routers/assessments.py#L1777) |
| [332](../frontend/src/pages/AssessmentEditor.jsx#L332) | `POST /api/assessments/ai/generate/jobs/${job.id}/cancel` | `ai_generate_job_cancel()` — [assessments.py:1837](../backend/app/routers/assessments.py#L1837) |

#### [AssessmentResults.jsx](../frontend/src/pages/AssessmentResults.jsx) — `AssessmentResults`

| Line | Request | Backend function |
|---:|---|---|
| [11](../frontend/src/pages/AssessmentResults.jsx#L11) | `GET /api/assessments/my-results` | `my_results()` — [assessments.py:557](../backend/app/routers/assessments.py#L557) |

#### [Assessments.jsx](../frontend/src/pages/Assessments.jsx) — `Assessments`

| Line | Request | Backend function |
|---:|---|---|
| [23](../frontend/src/pages/Assessments.jsx#L23) | `GET /api/assessments` | `list_assessments()` — [assessments.py:514](../backend/app/routers/assessments.py#L514) |
| [24](../frontend/src/pages/Assessments.jsx#L24) | `GET /api/rescans/summary` | `rescan_summary()` — [sessions.py:447](../backend/app/routers/sessions.py#L447) |
| [57](../frontend/src/pages/Assessments.jsx#L57) | `GET /api/assessments` | `list_assessments()` — [assessments.py:514](../backend/app/routers/assessments.py#L514) |

#### [Attendance.jsx](../frontend/src/pages/Attendance.jsx) — `Attendance`

| Line | Request | Backend function |
|---:|---|---|
| [40](../frontend/src/pages/Attendance.jsx#L40) | `GET /api/attendance` | — |
| [210](../frontend/src/pages/Attendance.jsx#L210) | `GET /api/attendance/summary` | `daily_summary()` — [attendance.py:229](../backend/app/routers/attendance.py#L229) |
| [211](../frontend/src/pages/Attendance.jsx#L211) | `GET /api/attendance/trend` | `trend()` — [attendance.py:256](../backend/app/routers/attendance.py#L256) |
| [212](../frontend/src/pages/Attendance.jsx#L212) | `GET /api/attendance/report` | `report()` — [attendance.py:293](../backend/app/routers/attendance.py#L293) |
| [213](../frontend/src/pages/Attendance.jsx#L213) | `GET /api/attendance/records` | `records()` — [attendance.py:318](../backend/app/routers/attendance.py#L318) |
| [214](../frontend/src/pages/Attendance.jsx#L214) | `GET /api/attendance/offices` | `list_offices()` — [attendance.py:369](../backend/app/routers/attendance.py#L369) |

#### [ChangeTempPassword.jsx](../frontend/src/pages/ChangeTempPassword.jsx) — `ChangeTempPassword`

| Line | Request | Backend function |
|---:|---|---|
| [22](../frontend/src/pages/ChangeTempPassword.jsx#L22) | `POST /api/auth/change-password` | `change_password()` — [auth.py:82](../backend/app/routers/auth.py#L82) |

#### [CollectShare.jsx](../frontend/src/pages/CollectShare.jsx) — `CollectShare`

| Line | Request | Backend function |
|---:|---|---|
| [66](../frontend/src/pages/CollectShare.jsx#L66) | `GET /api/collect/fields` | `fields()` — [collect.py:112](../backend/app/routers/collect.py#L112) |
| [67](../frontend/src/pages/CollectShare.jsx#L67) | `GET /api/collect/forms` | `list_forms()` — [collect.py:189](../backend/app/routers/collect.py#L189) |
| [141](../frontend/src/pages/CollectShare.jsx#L141) | `GET /api/collect/templates/${audience}.${fmt}` | `template()` — [collect.py:135](../backend/app/routers/collect.py#L135) |
| [153](../frontend/src/pages/CollectShare.jsx#L153) | `GET /api/collect/templates/${audience}.xlsx` | `template()` — [collect.py:135](../backend/app/routers/collect.py#L135) |
| [154](../frontend/src/pages/CollectShare.jsx#L154) | `GET /api/collect/templates/${audience}.csv` | `template()` — [collect.py:135](../backend/app/routers/collect.py#L135) |
| [174](../frontend/src/pages/CollectShare.jsx#L174) | `GET /api/collect/forms/${form.id}/qr.png` | `form_qr()` — [collect.py:278](../backend/app/routers/collect.py#L278) |
| [189](../frontend/src/pages/CollectShare.jsx#L189) | `POST /api/collect/forms/${form.id}/${action}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [193](../frontend/src/pages/CollectShare.jsx#L193) | `DELETE /api/collect/forms/${form.id}` | `delete_form()` — [collect.py:266](../backend/app/routers/collect.py#L266) |
| [248](../frontend/src/pages/CollectShare.jsx#L248) | `PUT /api/collect/forms/${form.id}` | `update_form()` — [collect.py:219](../backend/app/routers/collect.py#L219) |
| [248](../frontend/src/pages/CollectShare.jsx#L248) | `PUT /api/collect/forms` | `list_forms()` — [collect.py:189](../backend/app/routers/collect.py#L189) |
| [298](../frontend/src/pages/CollectShare.jsx#L298) | `GET /api/collect/forms/${form.id}/submissions` | `list_submissions()` — [collect.py:300](../backend/app/routers/collect.py#L300) |
| [299](../frontend/src/pages/CollectShare.jsx#L299) | `GET /api/collect/forms/${form.id}` | `get_form()` — [collect.py:214](../backend/app/routers/collect.py#L214) |
| [314](../frontend/src/pages/CollectShare.jsx#L314) | `POST /api/collect/forms/${form.id}/approve` | `approve()` — [collect.py:543](../backend/app/routers/collect.py#L543) |
| [335](../frontend/src/pages/CollectShare.jsx#L335) | `POST /api/collect/forms/${form.id}/upload` | `upload()` — [collect.py:693](../backend/app/routers/collect.py#L693) |
| [340](../frontend/src/pages/CollectShare.jsx#L340) | `POST /api/collect/forms/${form.id}/google-sync` | `google_sync()` — [collect.py:713](../backend/app/routers/collect.py#L713) |
| [375](../frontend/src/pages/CollectShare.jsx#L375) | `GET /api/collect/forms/${form.id}/exports/qr.zip` | `export_ids()` — [collect.py:743](../backend/app/routers/collect.py#L743) |
| [376](../frontend/src/pages/CollectShare.jsx#L376) | `GET /api/collect/forms/${form.id}/exports/id-cards.zip` | `export_ids()` — [collect.py:743](../backend/app/routers/collect.py#L743) |
| [407](../frontend/src/pages/CollectShare.jsx#L407) | `GET /api/collect/fields` | `fields()` — [collect.py:112](../backend/app/routers/collect.py#L112) |
| [412](../frontend/src/pages/CollectShare.jsx#L412) | `PATCH /api/collect/submissions/${sub.id}` | `edit_submission()` — [collect.py:335](../backend/app/routers/collect.py#L335) |
| [413](../frontend/src/pages/CollectShare.jsx#L413) | `POST /api/collect/submissions/${sub.id}/reject` | `reject()` — [collect.py:615](../backend/app/routers/collect.py#L615) |
| [414](../frontend/src/pages/CollectShare.jsx#L414) | `POST /api/collect/submissions/${sub.id}/restore` | `restore()` — [collect.py:630](../backend/app/routers/collect.py#L630) |
| [460](../frontend/src/pages/CollectShare.jsx#L460) | `GET /api/collect/submissions/${sub.id}/photo` | `submission_photo()` — [collect.py:365](../backend/app/routers/collect.py#L365) |
| [466](../frontend/src/pages/CollectShare.jsx#L466) | `DELETE /api/collect/submissions/${sub.id}/photo` | `remove_submission_photo()` — [collect.py:395](../backend/app/routers/collect.py#L395) |
| [468](../frontend/src/pages/CollectShare.jsx#L468) | `POST /api/collect/submissions/${sub.id}/photo` | `replace_submission_photo()` — [collect.py:378](../backend/app/routers/collect.py#L378) |
| [471](../frontend/src/pages/CollectShare.jsx#L471) | `DELETE /api/collect/submissions/${sub.id}/profile-photo` | `remove_profile_photo()` — [collect.py:433](../backend/app/routers/collect.py#L433) |
| [473](../frontend/src/pages/CollectShare.jsx#L473) | `POST /api/collect/submissions/${sub.id}/profile-photo` | `replace_profile_photo()` — [collect.py:419](../backend/app/routers/collect.py#L419) |
| [475](../frontend/src/pages/CollectShare.jsx#L475) | `POST /api/collect/submissions/${sub.id}/photo-visibility` | `photo_visibility()` — [collect.py:451](../backend/app/routers/collect.py#L451) |
| [501](../frontend/src/pages/CollectShare.jsx#L501) | `GET /api/collect/photo-requests` | `photo_requests()` — [collect.py:475](../backend/app/routers/collect.py#L475) |
| [507](../frontend/src/pages/CollectShare.jsx#L507) | `POST /api/collect/photo-requests/${r.id}/${action}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [525](../frontend/src/pages/CollectShare.jsx#L525) | `GET /api/collect/photo-requests/${r.id}/photo` | `photo_request_photo()` — [collect.py:491](../backend/app/routers/collect.py#L491) |

#### [Company.jsx](../frontend/src/pages/Company.jsx) — `Company`

| Line | Request | Backend function |
|---:|---|---|
| [18](../frontend/src/pages/Company.jsx#L18) | `GET /api/company` | `get_info()` — [company.py:147](../backend/app/routers/company.py#L147) |
| [19](../frontend/src/pages/Company.jsx#L19) | `GET /api/ai/status` | `get_ai_status()` — [misc.py:207](../backend/app/routers/misc.py#L207) |
| [20](../frontend/src/pages/Company.jsx#L20) | `GET /api/company/ai/proposals` | `proposals()` — [company.py:265](../backend/app/routers/company.py#L265) |
| [21](../frontend/src/pages/Company.jsx#L21) | `GET /api/company/history` | `history()` — [company.py:182](../backend/app/routers/company.py#L182) |
| [35](../frontend/src/pages/Company.jsx#L35) | `POST /api/company/ai/propose` | `propose()` — [company.py:244](../backend/app/routers/company.py#L244) |
| [206](../frontend/src/pages/Company.jsx#L206) | `POST /api/company/branding/${slot}` | `upload_logo()` — [company.py:218](../backend/app/routers/company.py#L218) |
| [210](../frontend/src/pages/Company.jsx#L210) | `DELETE /api/company/branding/${s.slot}` | `remove_logo()` — [company.py:230](../backend/app/routers/company.py#L230) |
| [227](../frontend/src/pages/Company.jsx#L227) | `POST /api/company/branding/${s.slot}/builtin` | `builtin_logo()` — [company.py:235](../backend/app/routers/company.py#L235) |
| [239](../frontend/src/pages/Company.jsx#L239) | `GET /api/company/public-view` | `public_view()` — [company.py:177](../backend/app/routers/company.py#L177) |
| [271](../frontend/src/pages/Company.jsx#L271) | `POST /api/company/preview` | `preview()` — [company.py:172](../backend/app/routers/company.py#L172) |
| [277](../frontend/src/pages/Company.jsx#L277) | `PUT /api/company` | `update_info()` — [company.py:159](../backend/app/routers/company.py#L159) |

#### [Dashboard.jsx](../frontend/src/pages/Dashboard.jsx) — `Dashboard`

| Line | Request | Backend function |
|---:|---|---|
| [29](../frontend/src/pages/Dashboard.jsx#L29) | `GET /api/dashboard/admin` | `admin_dashboard()` — [misc.py:83](../backend/app/routers/misc.py#L83) |
| [146](../frontend/src/pages/Dashboard.jsx#L146) | `GET /api/attendance/me/today` | `my_today()` — [attendance.py:166](../backend/app/routers/attendance.py#L166) |
| [147](../frontend/src/pages/Dashboard.jsx#L147) | `GET /api/attendance/me/month` | `my_month()` — [attendance.py:196](../backend/app/routers/attendance.py#L196) |
| [148](../frontend/src/pages/Dashboard.jsx#L148) | `GET /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |
| [149](../frontend/src/pages/Dashboard.jsx#L149) | `GET /api/employees/me` | `my_employee()` — [employees.py:170](../backend/app/routers/employees.py#L170) |
| [211](../frontend/src/pages/Dashboard.jsx#L211) | `GET /api/dashboard/trainer` | `trainer_dashboard()` — [misc.py:144](../backend/app/routers/misc.py#L144) |
| [311](../frontend/src/pages/Dashboard.jsx#L311) | `GET /api/assessments` | `list_assessments()` — [assessments.py:514](../backend/app/routers/assessments.py#L514) |

#### [EmployeeImport.jsx](../frontend/src/pages/EmployeeImport.jsx) — `EmployeeImport`

| Line | Request | Backend function |
|---:|---|---|
| [33](../frontend/src/pages/EmployeeImport.jsx#L33) | `GET /api/employee-import/fields` | `fields()` — [employee_import.py:49](../backend/app/routers/employee_import.py#L49) |
| [112](../frontend/src/pages/EmployeeImport.jsx#L112) | `GET /api/employee-import/google/status` | `google_status()` — [employee_import.py:89](../backend/app/routers/employee_import.py#L89) |
| [157](../frontend/src/pages/EmployeeImport.jsx#L157) | `GET /api/employee-import/template.csv` | `template_csv()` — [employee_import.py:58](../backend/app/routers/employee_import.py#L58) |
| [158](../frontend/src/pages/EmployeeImport.jsx#L158) | `GET /api/employee-import/template.xlsx` | `template_xlsx()` — [employee_import.py:64](../backend/app/routers/employee_import.py#L64) |
| [195](../frontend/src/pages/EmployeeImport.jsx#L195) | `POST /api/employee-import/parse` | `parse()` — [employee_import.py:75](../backend/app/routers/employee_import.py#L75) |
| [200](../frontend/src/pages/EmployeeImport.jsx#L200) | `POST /api/employee-import/google/worksheets` | `google_worksheets()` — [employee_import.py:106](../backend/app/routers/employee_import.py#L106) |
| [204](../frontend/src/pages/EmployeeImport.jsx#L204) | `POST /api/employee-import/google/fetch` | `google_fetch()` — [employee_import.py:114](../backend/app/routers/employee_import.py#L114) |
| [281](../frontend/src/pages/EmployeeImport.jsx#L281) | `POST /api/employee-import/google/test` | `google_test()` — [employee_import.py:98](../backend/app/routers/employee_import.py#L98) |
| [310](../frontend/src/pages/EmployeeImport.jsx#L310) | `POST /api/employee-import/parse` | `parse()` — [employee_import.py:75](../backend/app/routers/employee_import.py#L75) |
| [362](../frontend/src/pages/EmployeeImport.jsx#L362) | `POST /api/employee-import/validate` | `validate()` — [employee_import.py:152](../backend/app/routers/employee_import.py#L152) |
| [510](../frontend/src/pages/EmployeeImport.jsx#L510) | `POST /api/employee-import/commit` | `commit()` — [employee_import.py:190](../backend/app/routers/employee_import.py#L190) |
| [616](../frontend/src/pages/EmployeeImport.jsx#L616) | `GET /api/employee-import/exports/qr.zip?batch_id=${b.id}` | `export_qr()` — [employee_import.py:414](../backend/app/routers/employee_import.py#L414) |
| [617](../frontend/src/pages/EmployeeImport.jsx#L617) | `GET /api/employee-import/exports/id-cards.zip?batch_id=${b.id}` | `export_cards()` — [employee_import.py:424](../backend/app/routers/employee_import.py#L424) |
| [618](../frontend/src/pages/EmployeeImport.jsx#L618) | `GET /api/employee-import/batches/${b.id}/summary.xlsx` | `batch_summary()` — [employee_import.py:369](../backend/app/routers/employee_import.py#L369) |
| [619](../frontend/src/pages/EmployeeImport.jsx#L619) | `GET /api/employee-import/batches/${b.id}/rejected.xlsx` | `batch_rejected()` — [employee_import.py:383](../backend/app/routers/employee_import.py#L383) |
| [620](../frontend/src/pages/EmployeeImport.jsx#L620) | `GET /api/employee-import/exports/directory.xlsx` | `export_directory()` — [employee_import.py:440](../backend/app/routers/employee_import.py#L440) |
| [646](../frontend/src/pages/EmployeeImport.jsx#L646) | `GET /api/employee-import/batches` | `batches()` — [employee_import.py:343](../backend/app/routers/employee_import.py#L343) |
| [664](../frontend/src/pages/EmployeeImport.jsx#L664) | `GET /api/employee-import/batches/${b.id}/summary.xlsx` | `batch_summary()` — [employee_import.py:369](../backend/app/routers/employee_import.py#L369) |
| [665](../frontend/src/pages/EmployeeImport.jsx#L665) | `GET /api/employee-import/batches/${b.id}/rejected.csv` | `batch_rejected()` — [employee_import.py:383](../backend/app/routers/employee_import.py#L383) |
| [666](../frontend/src/pages/EmployeeImport.jsx#L666) | `GET /api/employee-import/exports/qr.zip?batch_id=${b.id}` | `export_qr()` — [employee_import.py:414](../backend/app/routers/employee_import.py#L414) |
| [667](../frontend/src/pages/EmployeeImport.jsx#L667) | `GET /api/employee-import/exports/id-cards.zip?batch_id=${b.id}` | `export_cards()` — [employee_import.py:424](../backend/app/routers/employee_import.py#L424) |

#### [Employees.jsx](../frontend/src/pages/Employees.jsx) — `Employees`

| Line | Request | Backend function |
|---:|---|---|
| [26](../frontend/src/pages/Employees.jsx#L26) | `GET /api/employees` | `list_employees()` — [employees.py:150](../backend/app/routers/employees.py#L150) |
| [27](../frontend/src/pages/Employees.jsx#L27) | `GET /api/company` | `get_info()` — [company.py:147](../backend/app/routers/company.py#L147) |
| [87](../frontend/src/pages/Employees.jsx#L87) | `GET /api/employee-import/exports/directory.xlsx` | `export_directory()` — [employee_import.py:440](../backend/app/routers/employee_import.py#L440) |
| [88](../frontend/src/pages/Employees.jsx#L88) | `GET /api/employee-import/exports/directory.csv` | `export_directory()` — [employee_import.py:440](../backend/app/routers/employee_import.py#L440) |
| [89](../frontend/src/pages/Employees.jsx#L89) | `GET /api/employee-import/exports/qr.zip` | `export_qr()` — [employee_import.py:414](../backend/app/routers/employee_import.py#L414) |
| [90](../frontend/src/pages/Employees.jsx#L90) | `GET /api/employee-import/exports/id-cards.zip` | `export_cards()` — [employee_import.py:424](../backend/app/routers/employee_import.py#L424) |
| [151](../frontend/src/pages/Employees.jsx#L151) | `PATCH /api/employees/${employee.id}` | `update_employee()` — [employees.py:273](../backend/app/routers/employees.py#L273) |
| [152](../frontend/src/pages/Employees.jsx#L152) | `POST /api/employees` | `create_employee()` — [employees.py:246](../backend/app/routers/employees.py#L246) |
| [156](../frontend/src/pages/Employees.jsx#L156) | `POST /api/employees/${saved.id}/photo` | `upload_photo()` — [employees.py:342](../backend/app/routers/employees.py#L342) |
| [158](../frontend/src/pages/Employees.jsx#L158) | `DELETE /api/employees/${saved.id}/photo` | `remove_photo()` — [employees.py:355](../backend/app/routers/employees.py#L355) |
| [233](../frontend/src/pages/Employees.jsx#L233) | `POST /api/employees/${e.id}/status` | `set_status()` — [employees.py:295](../backend/app/routers/employees.py#L295) |
| [240](../frontend/src/pages/Employees.jsx#L240) | `POST /api/employees/${e.id}/regenerate-qr` | `regenerate_qr()` — [employees.py:368](../backend/app/routers/employees.py#L368) |
| [291](../frontend/src/pages/Employees.jsx#L291) | `POST /api/employees/${e.id}/account` | `create_login_account()` — [employees.py:328](../backend/app/routers/employees.py#L328) |

#### [Exam.jsx](../frontend/src/pages/Exam.jsx) — `ExamPage`

| Line | Request | Backend function |
|---:|---|---|
| [35](../frontend/src/pages/Exam.jsx#L35) | `GET /api/exam/${id}` | `intro()` — [exam.py:251](../backend/app/routers/exam.py#L251) |
| [174](../frontend/src/pages/Exam.jsx#L174) | `PUT /api/exam/${id}/answers` | `answers()` — [exam.py:313](../backend/app/routers/exam.py#L313) |
| [222](../frontend/src/pages/Exam.jsx#L222) | `POST /api/exam/${id}/submit` | `submit()` — [exam.py:369](../backend/app/routers/exam.py#L369) |

#### [Groups.jsx](../frontend/src/pages/Groups.jsx) — `Groups`

| Line | Request | Backend function |
|---:|---|---|
| [19](../frontend/src/pages/Groups.jsx#L19) | `GET /api/groups` | `list_groups()` — [groups.py:125](../backend/app/routers/groups.py#L125) |
| [52](../frontend/src/pages/Groups.jsx#L52) | `GET /api/groups/trainers` | `trainers()` — [groups.py:142](../backend/app/routers/groups.py#L142) |
| [59](../frontend/src/pages/Groups.jsx#L59) | `GET /api/groups/${group.id}` | `detail()` — [groups.py:170](../backend/app/routers/groups.py#L170) |
| [59](../frontend/src/pages/Groups.jsx#L59) | `GET /api/groups` | `list_groups()` — [groups.py:125](../backend/app/routers/groups.py#L125) |
| [75](../frontend/src/pages/Groups.jsx#L75) | `GET /api/groups/${id}` | `detail()` — [groups.py:170](../backend/app/routers/groups.py#L170) |
| [84](../frontend/src/pages/Groups.jsx#L84) | `POST /api/groups/${id}/members/remove` | `remove_members()` — [groups.py:214](../backend/app/routers/groups.py#L214) |
| [85](../frontend/src/pages/Groups.jsx#L85) | `POST /api/groups/${id}/archive?archived=${on}` | `archive()` — [groups.py:189](../backend/app/routers/groups.py#L189) |
| [136](../frontend/src/pages/Groups.jsx#L136) | `GET /api/groups/people` | `people()` — [groups.py:151](../backend/app/routers/groups.py#L151) |
| [141](../frontend/src/pages/Groups.jsx#L141) | `POST /api/groups/${group.id}/members` | `add_members()` — [groups.py:202](../backend/app/routers/groups.py#L202) |
| [167](../frontend/src/pages/Groups.jsx#L167) | `POST /api/groups/${group.id}/import` | `import_members()` — [groups.py:233](../backend/app/routers/groups.py#L233) |
| [168](../frontend/src/pages/Groups.jsx#L168) | `GET /api/groups/${group.id}` | `detail()` — [groups.py:170](../backend/app/routers/groups.py#L170) |

#### [Help.jsx](../frontend/src/pages/Help.jsx) — `Help`

| Line | Request | Backend function |
|---:|---|---|
| [72](../frontend/src/pages/Help.jsx#L72) | `POST /api/help/assistant` | `ask()` — [help.py:46](../backend/app/routers/help.py#L46) |
| [187](../frontend/src/pages/Help.jsx#L187) | `GET /api/support/tickets` | `list_tickets()` — [support.py:234](../backend/app/routers/support.py#L234) |
| [230](../frontend/src/pages/Help.jsx#L230) | `GET /api/support/tickets` | `list_tickets()` — [support.py:234](../backend/app/routers/support.py#L234) |
| [267](../frontend/src/pages/Help.jsx#L267) | `GET /api/help/articles` | `articles()` — [help.py:22](../backend/app/routers/help.py#L22) |
| [268](../frontend/src/pages/Help.jsx#L268) | `GET /api/help/error-codes` | `error_codes()` — [help.py:30](../backend/app/routers/help.py#L30) |
| [332](../frontend/src/pages/Help.jsx#L332) | `GET /api/support/feedback/mine` | `my_feedback()` — [support.py:714](../backend/app/routers/support.py#L714) |
| [339](../frontend/src/pages/Help.jsx#L339) | `POST /api/support/feedback` | `send_feedback()` — [support.py:695](../backend/app/routers/support.py#L695) |
| [377](../frontend/src/pages/Help.jsx#L377) | `GET /api/support/notifications` | `notifications()` — [support.py:647](../backend/app/routers/support.py#L647) |
| [378](../frontend/src/pages/Help.jsx#L378) | `POST /api/support/notifications/read` | `mark_read()` — [support.py:667](../backend/app/routers/support.py#L667) |
| [379](../frontend/src/pages/Help.jsx#L379) | `POST /api/support/notifications/read` | `mark_read()` — [support.py:667](../backend/app/routers/support.py#L667) |

#### [IncidentDetail.jsx](../frontend/src/pages/IncidentDetail.jsx) — `IncidentDetail`

| Line | Request | Backend function |
|---:|---|---|
| [14](../frontend/src/pages/IncidentDetail.jsx#L14) | `GET /api/system/incidents/${id}` | `incident()` — [system.py:262](../backend/app/routers/system.py#L262) |
| [28](../frontend/src/pages/IncidentDetail.jsx#L28) | `GET /api/system/incidents/${i.id}/report.md` | `incident_report_md()` — [system.py:518](../backend/app/routers/system.py#L518) |
| [73](../frontend/src/pages/IncidentDetail.jsx#L73) | `POST /api/system/incidents/${i.id}/analyse` | `analyse()` — [system.py:436](../backend/app/routers/system.py#L436) |
| [126](../frontend/src/pages/IncidentDetail.jsx#L126) | `GET /api/system/staff` | `incident_staff()` — [system.py:186](../backend/app/routers/system.py#L186) |
| [137](../frontend/src/pages/IncidentDetail.jsx#L137) | `PATCH /api/system/incidents/${i.id}` | `update_incident()` — [system.py:314](../backend/app/routers/system.py#L314) |
| [175](../frontend/src/pages/IncidentDetail.jsx#L175) | `POST /api/system/incidents/${i.id}/notes` | `add_note()` — [system.py:391](../backend/app/routers/system.py#L391) |

#### [InternAssessment.jsx](../frontend/src/pages/InternAssessment.jsx) — `InternAssessment`

| Line | Request | Backend function |
|---:|---|---|
| [20](../frontend/src/pages/InternAssessment.jsx#L20) | `GET /api/assessments/${id}/me` | `my_assessment()` — [assessments.py:1294](../backend/app/routers/assessments.py#L1294) |

#### [InternAttendance.jsx](../frontend/src/pages/InternAttendance.jsx) — `InternAttendance`

| Line | Request | Backend function |
|---:|---|---|
| [15](../frontend/src/pages/InternAttendance.jsx#L15) | `GET /api/intern-attendance` | — |
| [32](../frontend/src/pages/InternAttendance.jsx#L32) | `GET /api/attendance/offices` | `list_offices()` — [attendance.py:369](../backend/app/routers/attendance.py#L369) |

#### [InternIdCard.jsx](../frontend/src/pages/InternIdCard.jsx) — `InternIdCard`

| Line | Request | Backend function |
|---:|---|---|
| [13](../frontend/src/pages/InternIdCard.jsx#L13) | `GET /api/interns/me` | `me()` — [interns.py:75](../backend/app/routers/interns.py#L75) |
| [14](../frontend/src/pages/InternIdCard.jsx#L14) | `GET /api/public/company` | `company_public()` — [public.py:37](../backend/app/routers/public.py#L37) |
| [20](../frontend/src/pages/InternIdCard.jsx#L20) | `GET /api/interns/me/id-card.pdf` | `my_card()` — [interns.py:80](../backend/app/routers/interns.py#L80) |

#### [Interns.jsx](../frontend/src/pages/Interns.jsx) — `Interns`

| Line | Request | Backend function |
|---:|---|---|
| [24](../frontend/src/pages/Interns.jsx#L24) | `GET /api/interns` | `list_interns()` — [interns.py:94](../backend/app/routers/interns.py#L94) |
| [25](../frontend/src/pages/Interns.jsx#L25) | `GET /api/public/company` | `company_public()` — [public.py:37](../backend/app/routers/public.py#L37) |
| [37](../frontend/src/pages/Interns.jsx#L37) | `GET /api/interns/unlinked` | `unlinked()` — [interns.py:196](../backend/app/routers/interns.py#L196) |
| [48](../frontend/src/pages/Interns.jsx#L48) | `POST /api/interns/link` | `link_existing()` — [interns.py:206](../backend/app/routers/interns.py#L206) |
| [63](../frontend/src/pages/Interns.jsx#L63) | `GET /api/interns/exports/qr.zip` | `export_qr()` — [interns.py:122](../backend/app/routers/interns.py#L122) |
| [64](../frontend/src/pages/Interns.jsx#L64) | `GET /api/interns/exports/id-cards.zip` | `export_cards()` — [interns.py:131](../backend/app/routers/interns.py#L131) |
| [158](../frontend/src/pages/Interns.jsx#L158) | `POST /api/interns` | `create_intern()` — [interns.py:230](../backend/app/routers/interns.py#L230) |
| [159](../frontend/src/pages/Interns.jsx#L159) | `POST /api/interns/link` | `link_existing()` — [interns.py:206](../backend/app/routers/interns.py#L206) |
| [160](../frontend/src/pages/Interns.jsx#L160) | `PATCH /api/interns/${person.id}` | `update_intern()` — [interns.py:270](../backend/app/routers/interns.py#L270) |

#### [LiveSession.jsx](../frontend/src/pages/LiveSession.jsx) — `LiveSession`

| Line | Request | Backend function |
|---:|---|---|
| [36](../frontend/src/pages/LiveSession.jsx#L36) | `GET /api/assessments/${id}/live` | `live_state()` — [assessments.py:1478](../backend/app/routers/assessments.py#L1478) |
| [70](../frontend/src/pages/LiveSession.jsx#L70) | `GET /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [71](../frontend/src/pages/LiveSession.jsx#L71) | `GET /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [136](../frontend/src/pages/LiveSession.jsx#L136) | `POST /api/assessments/${id}/close` | `close()` — [assessments.py:695](../backend/app/routers/assessments.py#L695) |

#### [Monitor.jsx](../frontend/src/pages/Monitor.jsx) — `Monitor`

| Line | Request | Backend function |
|---:|---|---|
| [33](../frontend/src/pages/Monitor.jsx#L33) | `GET /api/assessments/${id}/report.${fmt}` | `report_file()` — [exam.py:578](../backend/app/routers/exam.py#L578) |
| [44](../frontend/src/pages/Monitor.jsx#L44) | `GET /api/assessments/${id}/monitor` | `monitor()` — [exam.py:422](../backend/app/routers/exam.py#L422) |
| [82](../frontend/src/pages/Monitor.jsx#L82) | `POST /api/assessments/${id}/close` | `close()` — [assessments.py:695](../backend/app/routers/assessments.py#L695) |
| [83](../frontend/src/pages/Monitor.jsx#L83) | `POST /api/assessments/${id}/announce` | `announce()` — [exam.py:455](../backend/app/routers/exam.py#L455) |
| [161](../frontend/src/pages/Monitor.jsx#L161) | `GET /api/assessments/${aid}/monitor/${uid}` | `monitor_person()` — [exam.py:437](../backend/app/routers/exam.py#L437) |
| [165](../frontend/src/pages/Monitor.jsx#L165) | `POST /api/assessments/${aid}/people/${uid}/decision` | `decision()` — [exam.py:548](../backend/app/routers/exam.py#L548) |
| [166](../frontend/src/pages/Monitor.jsx#L166) | `POST /api/assessments/${aid}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [195](../frontend/src/pages/Monitor.jsx#L195) | `GET /api/assessments/${aid}/people/${uid}/report.pdf` | `person_file()` — [exam.py:590](../backend/app/routers/exam.py#L590) |
| [222](../frontend/src/pages/Monitor.jsx#L222) | `GET /api/assessments/${aid}/people/${person.user_id}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |

#### [MyBookings.jsx](../frontend/src/pages/MyBookings.jsx) — `MyBookings`

| Line | Request | Backend function |
|---:|---|---|
| [15](../frontend/src/pages/MyBookings.jsx#L15) | `GET /api/rooms/bookings/mine` | `my_bookings()` — [rooms.py:128](../backend/app/routers/rooms.py#L128) |
| [16](../frontend/src/pages/MyBookings.jsx#L16) | `GET /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |

#### [Profile.jsx](../frontend/src/pages/Profile.jsx) — `Profile`

| Line | Request | Backend function |
|---:|---|---|
| [13](../frontend/src/pages/Profile.jsx#L13) | `GET /api/employees/me` | `my_employee()` — [employees.py:170](../backend/app/routers/employees.py#L170) |
| [14](../frontend/src/pages/Profile.jsx#L14) | `GET /api/public/company` | `company_public()` — [public.py:37](../backend/app/routers/public.py#L37) |
| [57](../frontend/src/pages/Profile.jsx#L57) | `GET /api/employees/me/photo-request` | `my_photo_request()` — [employees.py:190](../backend/app/routers/employees.py#L190) |
| [62](../frontend/src/pages/Profile.jsx#L62) | `GET /api/employees/me/photo-request/photo` | `my_photo_request_photo()` — [employees.py:195](../backend/app/routers/employees.py#L195) |
| [67](../frontend/src/pages/Profile.jsx#L67) | `POST /api/employees/me/photo-request` | `request_photo()` — [employees.py:206](../backend/app/routers/employees.py#L206) |
| [74](../frontend/src/pages/Profile.jsx#L74) | `DELETE /api/employees/me/photo-request` | `cancel_photo_request()` — [employees.py:225](../backend/app/routers/employees.py#L225) |

#### [QrTools.jsx](../frontend/src/pages/QrTools.jsx) — `QrTools`

| Line | Request | Backend function |
|---:|---|---|
| [24](../frontend/src/pages/QrTools.jsx#L24) | `POST /api/qr/encode` | `encode()` — [misc.py:361](../backend/app/routers/misc.py#L361) |
| [31](../frontend/src/pages/QrTools.jsx#L31) | `POST /api/qr/resolve` | `resolve()` — [misc.py:375](../backend/app/routers/misc.py#L375) |

#### [Reports.jsx](../frontend/src/pages/Reports.jsx) — `Reports`

| Line | Request | Backend function |
|---:|---|---|
| [33](../frontend/src/pages/Reports.jsx#L33) | `GET /api/assessments` | `list_assessments()` — [assessments.py:514](../backend/app/routers/assessments.py#L514) |
| [35](../frontend/src/pages/Reports.jsx#L35) | `GET /api/rooms/bookings` | `bookings()` — [rooms.py:115](../backend/app/routers/rooms.py#L115) |
| [43](../frontend/src/pages/Reports.jsx#L43) | `GET /api/attendance/export.csv?start=${start}&end=${end}` | `export_csv()` — [attendance.py:331](../backend/app/routers/attendance.py#L331) |
| [51](../frontend/src/pages/Reports.jsx#L51) | `GET /api/assessments/${aid}/results.csv` | `results_csv()` — [assessments.py:823](../backend/app/routers/assessments.py#L823) |
| [69](../frontend/src/pages/Reports.jsx#L69) | `GET /api/activity` | `activity()` — [misc.py:46](../backend/app/routers/misc.py#L46) |

#### [RoomDetail.jsx](../frontend/src/pages/RoomDetail.jsx) — `RoomDetail`

| Line | Request | Backend function |
|---:|---|---|
| [25](../frontend/src/pages/RoomDetail.jsx#L25) | `GET /api/rooms/by-token/${token}` | `by_token()` — [rooms.py:86](../backend/app/routers/rooms.py#L86) |
| [25](../frontend/src/pages/RoomDetail.jsx#L25) | `GET /api/rooms/${id}` | `get_room()` — [rooms.py:163](../backend/app/routers/rooms.py#L163) |
| [27](../frontend/src/pages/RoomDetail.jsx#L27) | `GET /api/rooms/bookings` | `bookings()` — [rooms.py:115](../backend/app/routers/rooms.py#L115) |
| [30](../frontend/src/pages/RoomDetail.jsx#L30) | `GET /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |
| [40](../frontend/src/pages/RoomDetail.jsx#L40) | `POST /api/rooms/${r.id}/regenerate-qr` | `room_regen()` — [rooms.py:207](../backend/app/routers/rooms.py#L207) |

#### [RoomEntry.jsx](../frontend/src/pages/RoomEntry.jsx) — `RoomEntry`

| Line | Request | Backend function |
|---:|---|---|
| [15](../frontend/src/pages/RoomEntry.jsx#L15) | `GET /api/room-entry/access` | `access()` — [room_entry.py:132](../backend/app/routers/room_entry.py#L132) |
| [75](../frontend/src/pages/RoomEntry.jsx#L75) | `POST /api/room-entry/exit` | `record_exit()` — [room_entry.py:162](../backend/app/routers/room_entry.py#L162) |
| [76](../frontend/src/pages/RoomEntry.jsx#L76) | `POST /api/room-entry/verify` | `verify()` — [room_entry.py:147](../backend/app/routers/room_entry.py#L147) |
| [98](../frontend/src/pages/RoomEntry.jsx#L98) | `POST /api/room-entry/exit` | `record_exit()` — [room_entry.py:162](../backend/app/routers/room_entry.py#L162) |
| [126](../frontend/src/pages/RoomEntry.jsx#L126) | `POST /api/room-entry/exit` | `record_exit()` — [room_entry.py:162](../backend/app/routers/room_entry.py#L162) |
| [207](../frontend/src/pages/RoomEntry.jsx#L207) | `GET /api/room-entry/logs` | `logs()` — [room_entry.py:210](../backend/app/routers/room_entry.py#L210) |
| [229](../frontend/src/pages/RoomEntry.jsx#L229) | `GET /api/room-entry/logs.csv` | `logs_csv()` — [room_entry.py:222](../backend/app/routers/room_entry.py#L222) |
| [241](../frontend/src/pages/RoomEntry.jsx#L241) | `GET /api/room-entry/operators` | `get_operators()` — [room_entry.py:265](../backend/app/routers/room_entry.py#L265) |
| [249](../frontend/src/pages/RoomEntry.jsx#L249) | `PUT /api/room-entry/operators` | `put_operators()` — [room_entry.py:270](../backend/app/routers/room_entry.py#L270) |

#### [Rooms.jsx](../frontend/src/pages/Rooms.jsx) — `Rooms`

| Line | Request | Backend function |
|---:|---|---|
| [22](../frontend/src/pages/Rooms.jsx#L22) | `GET /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |
| [27](../frontend/src/pages/Rooms.jsx#L27) | `GET /api/rooms/bookings` | `bookings()` — [rooms.py:115](../backend/app/routers/rooms.py#L115) |
| [145](../frontend/src/pages/Rooms.jsx#L145) | `POST /api/rooms/ai/find` | `ai_find()` — [rooms.py:417](../backend/app/routers/rooms.py#L417) |

#### [RunAgain.jsx](../frontend/src/pages/RunAgain.jsx) — `RunAgain`

| Line | Request | Backend function |
|---:|---|---|
| [38](../frontend/src/pages/RunAgain.jsx#L38) | `GET /api/assessments/${id}` | `get_one()` — [assessments.py:622](../backend/app/routers/assessments.py#L622) |
| [72](../frontend/src/pages/RunAgain.jsx#L72) | `POST /api/assessments/${id}/run-again` | `run_again()` — [sessions.py:93](../backend/app/routers/sessions.py#L93) |

#### [ScanAnswer.jsx](../frontend/src/pages/ScanAnswer.jsx) — `ScanAnswer`

| Line | Request | Backend function |
|---:|---|---|
| [67](../frontend/src/pages/ScanAnswer.jsx#L67) | `GET /api/assessments/scan/preview` | `scan_preview()` — [assessments.py:987](../backend/app/routers/assessments.py#L987) |
| [79](../frontend/src/pages/ScanAnswer.jsx#L79) | `POST /api/assessments/scan` | `submit()` — [assessments.py:1007](../backend/app/routers/assessments.py#L1007) |

#### [Settings.jsx](../frontend/src/pages/Settings.jsx) — `SettingsPage`

| Line | Request | Backend function |
|---:|---|---|
| [18](../frontend/src/pages/Settings.jsx#L18) | `GET /api/settings` | `get_settings_route()` — [misc.py:304](../backend/app/routers/misc.py#L304) |
| [34](../frontend/src/pages/Settings.jsx#L34) | `PUT /api/settings` | `put_settings()` — [misc.py:321](../backend/app/routers/misc.py#L321) |
| [70](../frontend/src/pages/Settings.jsx#L70) | `GET /api/attendance/offices` | `list_offices()` — [attendance.py:369](../backend/app/routers/attendance.py#L369) |
| [78](../frontend/src/pages/Settings.jsx#L78) | `PUT /api/settings` | `put_settings()` — [misc.py:321](../backend/app/routers/misc.py#L321) |
| [81](../frontend/src/pages/Settings.jsx#L81) | `DELETE /api/attendance/offices/${o.id}` | `delete_office()` — [attendance.py:399](../backend/app/routers/attendance.py#L399) |
| [153](../frontend/src/pages/Settings.jsx#L153) | `PUT /api/attendance/offices/${office.id}` | `update_office()` — [attendance.py:385](../backend/app/routers/attendance.py#L385) |
| [153](../frontend/src/pages/Settings.jsx#L153) | `PUT /api/attendance/offices` | `list_offices()` — [attendance.py:369](../backend/app/routers/attendance.py#L369) |
| [187](../frontend/src/pages/Settings.jsx#L187) | `GET /api/users` | `list_users()` — [users.py:94](../backend/app/routers/users.py#L94) |
| [194](../frontend/src/pages/Settings.jsx#L194) | `PATCH /api/users/${u.id}` | `update_user()` — [users.py:140](../backend/app/routers/users.py#L140) |
| [244](../frontend/src/pages/Settings.jsx#L244) | `GET /api/employees/departments` | `departments()` — [employees.py:165](../backend/app/routers/employees.py#L165) |
| [245](../frontend/src/pages/Settings.jsx#L245) | `GET /api/employees` | `list_employees()` — [employees.py:150](../backend/app/routers/employees.py#L150) |
| [263](../frontend/src/pages/Settings.jsx#L263) | `POST /api/users` | `create_user()` — [users.py:127](../backend/app/routers/users.py#L127) |
| [349](../frontend/src/pages/Settings.jsx#L349) | `PATCH /api/users/${user.id}` | `update_user()` — [users.py:140](../backend/app/routers/users.py#L140) |
| [378](../frontend/src/pages/Settings.jsx#L378) | `POST /api/users/${user.id}/reset-password` | `reset_password()` — [users.py:172](../backend/app/routers/users.py#L172) |
| [394](../frontend/src/pages/Settings.jsx#L394) | `POST /api/ai/test` | `ai_test()` — [misc.py:217](../backend/app/routers/misc.py#L217) |

#### [SupportDesk.jsx](../frontend/src/pages/SupportDesk.jsx) — `SupportDesk`

| Line | Request | Backend function |
|---:|---|---|
| [30](../frontend/src/pages/SupportDesk.jsx#L30) | `GET /api/support/export.csv` | `export_csv()` — [support.py:611](../backend/app/routers/support.py#L611) |
| [31](../frontend/src/pages/SupportDesk.jsx#L31) | `GET /api/support/export.xlsx` | `export_xlsx()` — [support.py:622](../backend/app/routers/support.py#L622) |
| [48](../frontend/src/pages/SupportDesk.jsx#L48) | `GET /api/support/tickets` | `list_tickets()` — [support.py:234](../backend/app/routers/support.py#L234) |
| [97](../frontend/src/pages/SupportDesk.jsx#L97) | `GET /api/support/stats` | `stats()` — [support.py:532](../backend/app/routers/support.py#L532) |
| [170](../frontend/src/pages/SupportDesk.jsx#L170) | `GET /api/support/feedback` | `all_feedback()` — [support.py:720](../backend/app/routers/support.py#L720) |
| [199](../frontend/src/pages/SupportDesk.jsx#L199) | `PATCH /api/support/feedback/${f.id}` | `review_feedback()` — [support.py:743](../backend/app/routers/support.py#L743) |

#### [SystemHealth.jsx](../frontend/src/pages/SystemHealth.jsx) — `SystemHealth`

| Line | Request | Backend function |
|---:|---|---|
| [47](../frontend/src/pages/SystemHealth.jsx#L47) | `GET /api/system/health` | `get_health()` — [system.py:49](../backend/app/routers/system.py#L49) |
| [55](../frontend/src/pages/SystemHealth.jsx#L55) | `POST /api/system/diagnostics` | `run_diagnostics()` — [system.py:99](../backend/app/routers/system.py#L99) |
| [77](../frontend/src/pages/SystemHealth.jsx#L77) | `GET /api/system/report.md` | `system_report_md()` — [system.py:528](../backend/app/routers/system.py#L528) |
| [146](../frontend/src/pages/SystemHealth.jsx#L146) | `POST /api/system/tickets` | `tech_ticket()` — [system.py:560](../backend/app/routers/system.py#L560) |
| [169](../frontend/src/pages/SystemHealth.jsx#L169) | `GET /api/system/incidents` | `incidents()` — [system.py:249](../backend/app/routers/system.py#L249) |
| [200](../frontend/src/pages/SystemHealth.jsx#L200) | `POST /api/system/incidents` | `create_incident()` — [system.py:276](../backend/app/routers/system.py#L276) |
| [221](../frontend/src/pages/SystemHealth.jsx#L221) | `GET /api/system/errors` | `errors()` — [system.py:136](../backend/app/routers/system.py#L136) |
| [242](../frontend/src/pages/SystemHealth.jsx#L242) | `GET /api/system/errors/${id}` | `error_detail()` — [system.py:150](../backend/app/routers/system.py#L150) |
| [265](../frontend/src/pages/SystemHealth.jsx#L265) | `GET /api/system/logs` | `logs()` — [system.py:158](../backend/app/routers/system.py#L158) |
| [295](../frontend/src/pages/SystemHealth.jsx#L295) | `GET /api/system/recoveries` | `recoveries()` — [system.py:164](../backend/app/routers/system.py#L164) |
| [319](../frontend/src/pages/SystemHealth.jsx#L319) | `GET /api/system/monitor` | `monitor()` — [system.py:171](../backend/app/routers/system.py#L171) |
| [326](../frontend/src/pages/SystemHealth.jsx#L326) | `POST /api/system/monitor/sync` | `monitor_sync_now()` — [system.py:178](../backend/app/routers/system.py#L178) |

#### [TicketDetail.jsx](../frontend/src/pages/TicketDetail.jsx) — `TicketDetail`

| Line | Request | Backend function |
|---:|---|---|
| [17](../frontend/src/pages/TicketDetail.jsx#L17) | `GET /api/support/tickets/${id}` | `get_ticket()` — [support.py:257](../backend/app/routers/support.py#L257) |
| [54](../frontend/src/pages/TicketDetail.jsx#L54) | `POST /api/support/tickets/${t.id}/confirm` | `confirm()` — [support.py:385](../backend/app/routers/support.py#L385) |
| [55](../frontend/src/pages/TicketDetail.jsx#L55) | `POST /api/support/tickets/${t.id}/status` | `change_status()` — [support.py:355](../backend/app/routers/support.py#L355) |
| [56](../frontend/src/pages/TicketDetail.jsx#L56) | `POST /api/support/tickets/${t.id}/rating` | `rate()` — [support.py:476](../backend/app/routers/support.py#L476) |
| [104](../frontend/src/pages/TicketDetail.jsx#L104) | `POST /api/support/tickets/${t.id}/messages` | `add_message()` — [support.py:267](../backend/app/routers/support.py#L267) |
| [105](../frontend/src/pages/TicketDetail.jsx#L105) | `GET /api/support/tickets/${t.id}` | `get_ticket()` — [support.py:257](../backend/app/routers/support.py#L257) |
| [190](../frontend/src/pages/TicketDetail.jsx#L190) | `POST /api/support/tickets/${t.id}/status` | `change_status()` — [support.py:355](../backend/app/routers/support.py#L355) |
| [195](../frontend/src/pages/TicketDetail.jsx#L195) | `POST /api/support/tickets/${t.id}/take` | `take()` — [support.py:428](../backend/app/routers/support.py#L428) |
| [206](../frontend/src/pages/TicketDetail.jsx#L206) | `POST /api/support/tickets/${t.id}/assign` | `assign()` — [support.py:410](../backend/app/routers/support.py#L410) |
| [219](../frontend/src/pages/TicketDetail.jsx#L219) | `POST /api/support/tickets/${t.id}/escalate` | `escalate()` — [support.py:445](../backend/app/routers/support.py#L445) |
| [263](../frontend/src/pages/TicketDetail.jsx#L263) | `GET /api/support/tickets/${id}/audit` | `ticket_audit()` — [support.py:515](../backend/app/routers/support.py#L515) |

#### [TicketView.jsx](../frontend/src/pages/TicketView.jsx) — `TicketView`

| Line | Request | Backend function |
|---:|---|---|
| [10](../frontend/src/pages/TicketView.jsx#L10) | `GET /api/room-entry/tickets/${encodeURIComponent(token)}` | `ticket_info()` — [room_entry.py:110](../backend/app/routers/room_entry.py#L110) |

#### [Activate.jsx](../frontend/src/pages/public/Activate.jsx) — `Activate`

| Line | Request | Backend function |
|---:|---|---|
| [27](../frontend/src/pages/public/Activate.jsx#L27) | `POST /api/auth/activation/check` | `activation_check()` — [auth.py:120](../backend/app/routers/auth.py#L120) |
| [36](../frontend/src/pages/public/Activate.jsx#L36) | `POST /api/auth/activate` | `activate()` — [auth.py:137](../backend/app/routers/auth.py#L137) |

#### [EmployeeProfile.jsx](../frontend/src/pages/public/EmployeeProfile.jsx) — `EmployeeProfile`

| Line | Request | Backend function |
|---:|---|---|
| [22](../frontend/src/pages/public/EmployeeProfile.jsx#L22) | `GET /api/public/employees/${token}` | `public_employee()` — [public.py:61](../backend/app/routers/public.py#L61) |

#### [InternProfile.jsx](../frontend/src/pages/public/InternProfile.jsx) — `InternProfile`

| Line | Request | Backend function |
|---:|---|---|
| [15](../frontend/src/pages/public/InternProfile.jsx#L15) | `GET /api/public/interns/${token}` | `public_intern()` — [collect.py:862](../backend/app/routers/collect.py#L862) |

#### [OnboardingForm.jsx](../frontend/src/pages/public/OnboardingForm.jsx) — `OnboardingForm`

| Line | Request | Backend function |
|---:|---|---|
| [29](../frontend/src/pages/public/OnboardingForm.jsx#L29) | `GET /api/public/forms/${token}` | `public_form()` — [collect.py:775](../backend/app/routers/collect.py#L775) |
| [50](../frontend/src/pages/public/OnboardingForm.jsx#L50) | `POST /api/public/forms/${token}/submit` | `public_submit()` — [collect.py:819](../backend/app/routers/collect.py#L819) |

#### [AccountManager.jsx](../frontend/src/components/AccountManager.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [59](../frontend/src/components/AccountManager.jsx#L59) | `GET /api/onboarding/accounts/${uid}/credential-slip.pdf` | `account_slip()` — [onboarding.py:259](../backend/app/routers/onboarding.py#L259) |
| [62](../frontend/src/components/AccountManager.jsx#L62) | `GET /api/onboarding/accounts/${uid}/id-card.pdf` | `account_card()` — [onboarding.py:271](../backend/app/routers/onboarding.py#L271) |
| [67](../frontend/src/components/AccountManager.jsx#L67) | `POST /api/onboarding/accounts/${uid}/send` | `account_send()` — [onboarding.py:238](../backend/app/routers/onboarding.py#L238) |
| [82](../frontend/src/components/AccountManager.jsx#L82) | `POST /api/onboarding/accounts/${uid}/activation-link` | `account_link()` — [onboarding.py:250](../backend/app/routers/onboarding.py#L250) |
| [90](../frontend/src/components/AccountManager.jsx#L90) | `POST /api/onboarding/accounts/${uid}/temporary-password` | `account_temp_password()` — [onboarding.py:280](../backend/app/routers/onboarding.py#L280) |
| [93](../frontend/src/components/AccountManager.jsx#L93) | `POST /api/onboarding/deliveries/${did}/retry` | `retry()` — [onboarding.py:162](../backend/app/routers/onboarding.py#L162) |
| [125](../frontend/src/components/AccountManager.jsx#L125) | `GET /api/onboarding/accounts/${userId}` | `account()` — [onboarding.py:219](../backend/app/routers/onboarding.py#L219) |

#### [Audience.jsx](../frontend/src/components/Audience.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [30](../frontend/src/components/Audience.jsx#L30) | `GET /api/assessment-audience` | `audience_options()` — [sessions.py:213](../backend/app/routers/sessions.py#L213) |
| [93](../frontend/src/components/Audience.jsx#L93) | `POST /api/assessment-audience/preview` | `audience_preview()` — [sessions.py:183](../backend/app/routers/sessions.py#L183) |

#### [Brand.jsx](../frontend/src/components/Brand.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [30](../frontend/src/components/Brand.jsx#L30) | `GET /api/public/branding` | `branding_info()` — [public.py:42](../backend/app/routers/public.py#L42) |

#### [FloatingAssessment.jsx](../frontend/src/components/FloatingAssessment.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [36](../frontend/src/components/FloatingAssessment.jsx#L36) | `GET /api/assessments/${id}/projector` | `preview()` — [projector.py:103](../backend/app/routers/projector.py#L103) |

#### [LensScanner.jsx](../frontend/src/components/LensScanner.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [58](../frontend/src/components/LensScanner.jsx#L58) | `POST /api/qr/resolve` | `resolve()` — [misc.py:375](../backend/app/routers/misc.py#L375) |
| [67](../frontend/src/components/LensScanner.jsx#L67) | `POST /api/assessments/scan/identify` | `identify()` — [assessments.py:966](../backend/app/routers/assessments.py#L966) |

#### [LiveBar.jsx](../frontend/src/components/LiveBar.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [40](../frontend/src/components/LiveBar.jsx#L40) | `GET /api/assessments/${id}/live` | `live_state()` — [assessments.py:1478](../backend/app/routers/assessments.py#L1478) |
| [56](../frontend/src/components/LiveBar.jsx#L56) | `POST /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |
| [56](../frontend/src/components/LiveBar.jsx#L56) | `POST /api/assessments/${id}/${path}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |

#### [OnboardingDelivery.jsx](../frontend/src/components/OnboardingDelivery.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [18](../frontend/src/components/OnboardingDelivery.jsx#L18) | `GET /api/onboarding/settings` | `get_settings_()` — [onboarding.py:34](../backend/app/routers/onboarding.py#L34) |
| [25](../frontend/src/components/OnboardingDelivery.jsx#L25) | `POST /api/onboarding/mail-check` | `mail_check()` — [onboarding.py:61](../backend/app/routers/onboarding.py#L61) |
| [63](../frontend/src/components/OnboardingDelivery.jsx#L63) | `PUT /api/onboarding/settings` | `put_settings()` — [onboarding.py:47](../backend/app/routers/onboarding.py#L47) |
| [67](../frontend/src/components/OnboardingDelivery.jsx#L67) | `POST /api/onboarding/test-email` | `test_email()` — [onboarding.py:75](../backend/app/routers/onboarding.py#L75) |
| [111](../frontend/src/components/OnboardingDelivery.jsx#L111) | `GET /api/onboarding/forms/${form.id}/people` | `people()` — [onboarding.py:113](../backend/app/routers/onboarding.py#L113) |
| [126](../frontend/src/components/OnboardingDelivery.jsx#L126) | `POST /api/onboarding/send` | `send()` — [onboarding.py:139](../backend/app/routers/onboarding.py#L139) |
| [161](../frontend/src/components/OnboardingDelivery.jsx#L161) | `GET /api/collect/forms/${form.id}/exports/${kind}.zip?ids=${ids}` | `export_ids()` — [collect.py:743](../backend/app/routers/collect.py#L743) |
| [212](../frontend/src/components/OnboardingDelivery.jsx#L212) | `GET /api/onboarding/deliveries` | `history()` — [onboarding.py:188](../backend/app/routers/onboarding.py#L188) |

#### [PdfPanel.jsx](../frontend/src/components/PdfPanel.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [43](../frontend/src/components/PdfPanel.jsx#L43) | `POST /api/assessments/ai/pdf/jobs` | `ai_pdf_job()` — [assessments.py:1796](../backend/app/routers/assessments.py#L1796) |
| [48](../frontend/src/components/PdfPanel.jsx#L48) | `GET /api/assessments/ai/generate/jobs/${j.id}` | `ai_generate_job_status()` — [assessments.py:1829](../backend/app/routers/assessments.py#L1829) |
| [57](../frontend/src/components/PdfPanel.jsx#L57) | `POST /api/assessments/ai/generate/jobs/${job.id}/cancel` | `ai_generate_job_cancel()` — [assessments.py:1837](../backend/app/routers/assessments.py#L1837) |

#### [ProposalReview.jsx](../frontend/src/components/ProposalReview.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [45](../frontend/src/components/ProposalReview.jsx#L45) | `POST /api/company/ai/proposals/${proposal.id}/apply` | `apply()` — [company.py:282](../backend/app/routers/company.py#L282) |
| [49](../frontend/src/components/ProposalReview.jsx#L49) | `POST /api/company/ai/proposals/${proposal.id}/reject` | `reject()` — [company.py:303](../backend/app/routers/company.py#L303) |

#### [ResultsAction.jsx](../frontend/src/components/ResultsAction.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [23](../frontend/src/components/ResultsAction.jsx#L23) | `POST /api/assessments/${a.id}/release` | `release()` — [assessments.py:718](../backend/app/routers/assessments.py#L718) |

#### [SignInHelp.jsx](../frontend/src/components/SignInHelp.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [21](../frontend/src/components/SignInHelp.jsx#L21) | `GET /api/help/public` | `public_help()` — [help.py:56](../backend/app/routers/help.py#L56) |
| [28](../frontend/src/components/SignInHelp.jsx#L28) | `POST /api/help/access-request` | `access_request()` — [help.py:78](../backend/app/routers/help.py#L78) |

#### [SingleAnswer.jsx](../frontend/src/components/SingleAnswer.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [31](../frontend/src/components/SingleAnswer.jsx#L31) | `GET /api/assessments/scan/status?assessment_id=${aid}` | `scan_status()` — [assessments.py:1236](../backend/app/routers/assessments.py#L1236) |
| [59](../frontend/src/components/SingleAnswer.jsx#L59) | `POST /api/assessments/scan/question` | `open_question()` — [assessments.py:1173](../backend/app/routers/assessments.py#L1173) |
| [80](../frontend/src/components/SingleAnswer.jsx#L80) | `POST /api/assessments/scan/answer` | `answer_question()` — [assessments.py:1191](../backend/app/routers/assessments.py#L1191) |
| [146](../frontend/src/components/SingleAnswer.jsx#L146) | `POST /api/assessments/scan/ready` | `ready()` — [assessments.py:1219](../backend/app/routers/assessments.py#L1219) |

#### [bulk.jsx](../frontend/src/components/bulk.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [16](../frontend/src/components/bulk.jsx#L16) | `POST /api/onboarding/accounts/${p.user_id}/send` | `account_send()` — [onboarding.py:238](../backend/app/routers/onboarding.py#L238) |

#### [groups.jsx](../frontend/src/components/groups.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [15](../frontend/src/components/groups.jsx#L15) | `GET /api/groups` | `list_groups()` — [groups.py:125](../backend/app/routers/groups.py#L125) |
| [24](../frontend/src/components/groups.jsx#L24) | `POST /api/groups/${gid}/members` | `add_members()` — [groups.py:202](../backend/app/routers/groups.py#L202) |

#### [proctor.jsx](../frontend/src/components/proctor.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [99](../frontend/src/components/proctor.jsx#L99) | `POST /api/exam/${aid}/leave` | `leave()` — [exam.py:386](../backend/app/routers/exam.py#L386) |

#### [rooms.jsx](../frontend/src/components/rooms.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [32](../frontend/src/components/rooms.jsx#L32) | `GET /api/rooms/bookings` | `bookings()` — [rooms.py:115](../backend/app/routers/rooms.py#L115) |
| [45](../frontend/src/components/rooms.jsx#L45) | `PUT /api/rooms/bookings/${initial.id}` | `update_booking()` — [rooms.py:329](../backend/app/routers/rooms.py#L329) |
| [45](../frontend/src/components/rooms.jsx#L45) | `PUT /api/rooms/bookings` | `update_room()` — [rooms.py:181](../backend/app/routers/rooms.py#L181) |
| [122](../frontend/src/components/rooms.jsx#L122) | `PUT /api/rooms/${room.id}` | `update_room()` — [rooms.py:181](../backend/app/routers/rooms.py#L181) |
| [122](../frontend/src/components/rooms.jsx#L122) | `PUT /api/rooms` | `list_rooms()` — [rooms.py:77](../backend/app/routers/rooms.py#L77) |
| [123](../frontend/src/components/rooms.jsx#L123) | `POST /api/rooms/${r.id}/image` | `room_image()` — [rooms.py:195](../backend/app/routers/rooms.py#L195) |
| [202](../frontend/src/components/rooms.jsx#L202) | `POST /api/rooms/bookings/${b.id}/cancel` | `cancel_booking()` — [rooms.py:353](../backend/app/routers/rooms.py#L353) |

#### [sessions.jsx](../frontend/src/components/sessions.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [28](../frontend/src/components/sessions.jsx#L28) | `PATCH /api/assessments/${a.id}/audience` | `set_audience()` — [sessions.py:166](../backend/app/routers/sessions.py#L166) |
| [51](../frontend/src/components/sessions.jsx#L51) | `POST /api/assessments/${a.id}/run-again` | `run_again()` — [sessions.py:93](../backend/app/routers/sessions.py#L93) |
| [80](../frontend/src/components/sessions.jsx#L80) | `GET /api/assessments/${a.id}/sessions` | `sessions()` — [sessions.py:146](../backend/app/routers/sessions.py#L146) |
| [94](../frontend/src/components/sessions.jsx#L94) | `GET /api/assessments/${x.id}/results.csv` | `results_csv()` — [assessments.py:823](../backend/app/routers/assessments.py#L823) |
| [117](../frontend/src/components/sessions.jsx#L117) | `GET /api/rescans` | `list_rescans()` — [sessions.py:280](../backend/app/routers/sessions.py#L280) |
| [137](../frontend/src/components/sessions.jsx#L137) | `POST /api/rescans/${g.id}/cancel` | `cancel()` — [sessions.py:426](../backend/app/routers/sessions.py#L426) |
| [157](../frontend/src/components/sessions.jsx#L157) | `POST /api/rescans/${g.id}/decide` | `decide()` — [sessions.py:360](../backend/app/routers/sessions.py#L360) |
| [181](../frontend/src/components/sessions.jsx#L181) | `GET /api/assessment-audience` | `audience_options()` — [sessions.py:213](../backend/app/routers/sessions.py#L213) |
| [191](../frontend/src/components/sessions.jsx#L191) | `POST /api/rescans/grant` | `grant()` — [sessions.py:386](../backend/app/routers/sessions.py#L386) |
| [230](../frontend/src/components/sessions.jsx#L230) | `POST /api/rescans` | `request_rescan()` — [sessions.py:316](../backend/app/routers/sessions.py#L316) |

#### [support.jsx](../frontend/src/components/support.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [54](../frontend/src/components/support.jsx#L54) | `GET /api/support/meta` | `meta()` — [support.py:98](../backend/app/routers/support.py#L98) |
| [123](../frontend/src/components/support.jsx#L123) | `POST /api/support/tickets/${ticketId}/attachments` | `add_attachment()` — [support.py:307](../backend/app/routers/support.py#L307) |
| [145](../frontend/src/components/support.jsx#L145) | `POST /api/support/classify` | `classify_preview()` — [support.py:121](../backend/app/routers/support.py#L121) |
| [155](../frontend/src/components/support.jsx#L155) | `POST /api/support/tickets` | `create_ticket()` — [support.py:178](../backend/app/routers/support.py#L178) |
| [228](../frontend/src/components/support.jsx#L228) | `GET /api/support/notifications/unread-count` | `unread_count()` — [support.py:656](../backend/app/routers/support.py#L656) |
| [229](../frontend/src/components/support.jsx#L229) | `GET /api/support/notifications` | `notifications()` — [support.py:647](../backend/app/routers/support.py#L647) |
| [242](../frontend/src/components/support.jsx#L242) | `POST /api/support/notifications/read` | `mark_read()` — [support.py:667](../backend/app/routers/support.py#L667) |
| [244](../frontend/src/components/support.jsx#L244) | `POST /api/support/notifications/read` | `mark_read()` — [support.py:667](../backend/app/routers/support.py#L667) |

#### [tickets.jsx](../frontend/src/components/tickets.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [39](../frontend/src/components/tickets.jsx#L39) | `POST /api/rooms/bookings/${b.id}/end` | `end_booking_early()` — [rooms.py:365](../backend/app/routers/rooms.py#L365) |
| [46](../frontend/src/components/tickets.jsx#L46) | `GET /api/room-entry/bookings/${bookingId}/ticket` | `get_ticket()` — [room_entry.py:60](../backend/app/routers/room_entry.py#L60) |
| [57](../frontend/src/components/tickets.jsx#L57) | `POST /api/room-entry/bookings/${bookingId}/ticket/reissue` | `reissue_ticket()` — [room_entry.py:98](../backend/app/routers/room_entry.py#L98) |
| [59](../frontend/src/components/tickets.jsx#L59) | `GET /api/room-entry/bookings/${bookingId}/ticket.${fmt}` | one of several actions on this resource, chosen at run time (see the rows for the same file) |

#### [auth.jsx](../frontend/src/lib/auth.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [16](../frontend/src/lib/auth.jsx#L16) | `GET /api/public/config` | `config()` — [public.py:22](../backend/app/routers/public.py#L22) |
| [22](../frontend/src/lib/auth.jsx#L22) | `GET /api/auth/me` | `me()` — [auth.py:76](../backend/app/routers/auth.py#L76) |
| [43](../frontend/src/lib/auth.jsx#L43) | `POST /api/auth/login` | `login()` — [auth.py:47](../backend/app/routers/auth.py#L47) |

#### [live.jsx](../frontend/src/lib/live.jsx)

| Line | Request | Backend function |
|---:|---|---|
| [91](../frontend/src/lib/live.jsx#L91) | `GET /api/exam/active` | `active()` — [exam.py:210](../backend/app/routers/exam.py#L210) |
| [137](../frontend/src/lib/live.jsx#L137) | `GET /api/live/ws` | — |
| [161](../frontend/src/lib/live.jsx#L161) | `GET /api/auth/me` | `me()` — [auth.py:76](../backend/app/routers/auth.py#L76) |

#### [api.js](../frontend/src/lib/api.js)

| Line | Request | Backend function |
|---:|---|---|
| [74](../frontend/src/lib/api.js#L74) | `GET /api/support/client-errors` | `client_error()` — [support.py:787](../backend/app/routers/support.py#L787) |
| [74](../frontend/src/lib/api.js#L74) | `GET /api/exam/` | — |
| [84](../frontend/src/lib/api.js#L84) | `GET /api/health` | `health()` — [main.py:295](../backend/app/main.py#L295) |

#### [monitor.js](../frontend/src/lib/monitor.js)

| Line | Request | Backend function |
|---:|---|---|
| [32](../frontend/src/lib/monitor.js#L32) | `POST /api/support/client-errors` | `client_error()` — [support.py:787](../backend/app/routers/support.py#L787) |

#### [proctor.js](../frontend/src/lib/proctor.js)

| Line | Request | Backend function |
|---:|---|---|
| [341](../frontend/src/lib/proctor.js#L341) | `POST /api/exam/${aid}/heartbeat` | `heartbeat()` — [exam.py:326](../backend/app/routers/exam.py#L326) |
| [360](../frontend/src/lib/proctor.js#L360) | `POST /api/exam/${aid}/join` | `join()` — [exam.py:262](../backend/app/routers/exam.py#L262) |
| [371](../frontend/src/lib/proctor.js#L371) | `POST /api/exam/${aid}/leave` | `leave()` — [exam.py:386](../backend/app/routers/exam.py#L386) |
| [395](../frontend/src/lib/proctor.js#L395) | `POST /api/exam/${aid}/warnings/${id}/seen` | `warning_seen()` — [exam.py:396](../backend/app/routers/exam.py#L396) |

#### [projector.js](../frontend/src/lib/projector.js)

| Line | Request | Backend function |
|---:|---|---|
| [17](../frontend/src/lib/projector.js#L17) | `POST /api/assessments/${id}/projector` | `open_projector()` — [projector.py:108](../backend/app/routers/projector.py#L108) |
| [63](../frontend/src/lib/projector.js#L63) | `GET /api/projector` | `projector_state()` — [projector.py:152](../backend/app/routers/projector.py#L152) |
| [90](../frontend/src/lib/projector.js#L90) | `GET /api/projector/ws` | — |

#### [rtc.js](../frontend/src/lib/rtc.js)

| Line | Request | Backend function |
|---:|---|---|
| [22](../frontend/src/lib/rtc.js#L22) | `GET /api/exam/ice` | `ice()` — [exam.py:229](../backend/app/routers/exam.py#L229) |
