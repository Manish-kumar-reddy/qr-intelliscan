# Database and API guide

This guide explains how QR IntelliScan stores its data and how the browser talks to the server. The tables in
sections 6 and 7 are generated from the source code (`backend/app/models.py` and `backend/app/routers/*.py`), so
names and line numbers match the code they describe.

## 1. Two databases, one schema

| | Local (development) | Cloud (deployed) |
|---|---|---|
| Engine | SQLite file `backend/qr_intelliscan.db`, WAL mode, foreign keys on | PostgreSQL 17 on Supabase (free plan, Tokyo region) |
| Driver | Python's built-in `sqlite3` | `psycopg` 3 (binary), through Supabase's session pooler |
| Chosen by | no `DATABASE_URL` set | `DATABASE_URL=postgresql://…` in Render's environment |
| Connection pool | not needed | `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=3` |

The application code is identical for both. SQLAlchemy 2 (ORM) builds the SQL for whichever engine is configured.
The test suite runs on both engines: `pytest` uses SQLite, and `TEST_DATABASE_URL=postgresql://… pytest` uses
PostgreSQL.

### How the schema is created and upgraded

At start-up, [`create_schema()`](../backend/app/database.py) does the following:

1. `Base.metadata.create_all()` creates any missing table. This is how `rescan_grants` was added.
2. Missing columns on existing tables are added with `ALTER TABLE … ADD COLUMN` (`_upgrade_sqlite` /
   `_upgrade_postgres`). This is how `assessments` gained `series_id`, `session_no`, `session_label` and
   `audience`. Every new column is nullable or has a default, so existing rows stay valid.
3. On PostgreSQL, a **schema fingerprint** (a hash of the expected tables and columns) is stored. When it has not
   changed, step 2 is skipped, which saves several seconds on a cold start.

There are no destructive migrations: nothing is dropped or renamed automatically. Before the sessions/rescans
migration, the cloud database was backed up to
`~/Downloads/qr-intelliscan-backups/supabase-20261210-130200.json.gz` (29 tables, 2,117 rows; this file is not in
the ZIP).

## 2. Rules the database itself enforces

These rules hold even if application code has a bug, because the database rejects the write.

| Rule | How |
|---|---|
| One answer per intern per question | `UniqueConstraint("intern_id", "question_id")` on `submissions` (`uq_one_answer_per_question`) |
| One attendance mark per employee, day and window | unique constraint on `attendance_records` |
| A booking must end after it starts | `CHECK end_at > start_at` on `room_bookings` |
| No overlapping bookings of the same room | trigger `trg_booking_no_overlap` (PostgreSQL) / `trg_booking_no_overlap_insert` and `_update` (SQLite) |
| At most one open rescan request per intern and question | `rescan_grants.open_key` is `UNIQUE`; it holds `"<intern>:<question>"` while the request is pending or approved, and `NULL` afterwards |
| Valid roles only | `CHECK role IN ('admin','employee','trainer','intern','tech_support')` on `users` |
| One option per position in a question | `UniqueConstraint("question_id", "position")` on `answer_options` |
| Deleting an assessment removes its questions, options, answers and rescans | `ON DELETE CASCADE` foreign keys |

## 3. The assessment data model

```
assessments (one row per SESSION)
 ├─ series_id ── groups the sessions of one reusable assessment (the id of session 1; NULL = stand-alone)
 ├─ session_no, session_label, audience (who may take it)
 ├─ status: draft | published | closed      delivery: self_paced | live | timed
 ├─ starts_at, ends_at, results_released
 └─ questions (snapshot copied per session)
      ├─ token (unique, random) ─ part of every answer QR URL
      ├─ time_limit_s, opened_at, closes_at (server-time countdown)
      └─ answer_options (A, B, C …; is_correct is never sent to interns before release)
            └─ token (unique) ─ the URL inside each answer QR code

submissions ── (intern_id, question_id) UNIQUE ── option_id, submitted_at, channel
rescan_grants ── one extra answer for one intern, one question, one session
```

**Why one row per session.** "Run again" copies the assessment, including its questions and options with *new*
random tokens. The new session therefore has its own QR codes, timers, participants, answers, rescans, scores and
result release. A QR code printed for session 1 is rejected in session 2, and editing session 2 cannot change what
session 1 interns saw (question snapshots).

### Rescan lifecycle (`rescan_grants.status`)

```
intern asks ─► pending ──approve──► approved ──intern scans──► used
                   │                    │
                   ├─reject──► rejected ├─window passes / results released──► expired
                   └─withdraw► cancelled└─staff withdraws──► cancelled
staff can also create a grant directly (origin = staff, status = approved)
```

- **Using a grant is atomic:**
  `UPDATE rescan_grants SET status='used' … WHERE id=:id AND status='approved'`, then the code checks that exactly
  one row changed ([`consume()`](../backend/app/services/assessment_sessions.py#L208)). Two scans at the same
  moment cannot both use one grant.
- **The original answer is kept:** `original_option_id`, `original_letter`, `original_text` and
  `original_submitted_at` record it. The replacement is recorded too, along with who approved it and when.
- **The score counts the latest answer only:** the existing `submissions` row is updated in place, so there is
  never a second row to double count.
- **Individual window:** if the question has already closed for everyone, the grant gets its own `window_until`
  (default 2 minutes, 30 s – 60 min) for that one intern. The question is not reopened for anyone else.

## 4. Time

All timestamps are stored in UTC (naive `DateTime` columns holding UTC) and shown in IST (`APP_TIMEZONE`). The
server's clock is the only clock that matters: the browser never sends a timestamp. Countdowns in the browser are
corrected by the offset measured from the server's `Date` header (`frontend/src/lib/serverClock.js`).

## 5. How the API is organised

- **Base URL:** local `http://localhost:8000`; cloud `https://qr-intelliscan-backend.onrender.com`. Every path
  starts with `/api/`.
- **Interactive documentation:** FastAPI's Swagger UI at `/docs`, local development only.
- **Authentication:**
  - `POST /api/auth/login` returns a JWT (HS256, 12-hour lifetime).
  - The browser sends it as `Authorization: Bearer <token>`.
  - [`get_current_user`](../backend/app/security.py#L113) validates it on every protected request, and
    `require_roles(...)` checks the role.
- **Errors:** always JSON with a readable `detail` message. Conflicts also carry a machine-readable `reason` (for
  example `duplicate`, `old_session` or `not_participant`). 401 means not signed in, 403 means
  not allowed, 404 means not found, 409 means a conflict with the current state (for example, already answered or
  time is up), 422 means invalid input, 429 means too many requests, and 503/504 means an AI provider was
  unavailable.
- **Validation:** every request body is a Pydantic model, so wrong types, lengths and ranges are rejected with a
  422 before the handler runs.
- **Brute-force protection:** sign-in is throttled to 8 failed attempts per IP address and username every 10
  minutes.

### Example: answering a question by QR

```http
GET /api/assessments/scan/preview?payload=https://…/a/<option-token>
Authorization: Bearer <intern token>

200 {"assessment": {...,"session_no": 2,"session_label": "Class B"},
     "question": {"number": 1,"total": 2,"text": "…"},
     "option": {"letter": "B","text": "Bravo"},
     "timing": {"closes_at": "…","individual": false},
     "rescan": null}                          ← nothing about correctness

POST /api/assessments/scan   {"qr_payload": "https://…/a/<option-token>", "channel": "camera"}
200 {"ok": true, "assessment": {...}, "question_number": 1, "replaced": false, "question_id": 17, ...}
409 {"detail": "You already answered question 1 with option … use “Request rescan” …", "reason": "duplicate"}
409 {"detail": "Time is up for question 1. Answers closed at …"}
409 {"detail": "This QR code belongs to an earlier session of “…” …", "reason": "old_session"}
```

The preview runs the same checks as the submit, through the shared helper `_scan_context`, but writes nothing.
The submit repeats every check, because the time may have run out between preview and confirm.


## 6. Tables (generated from `backend/app/models.py`)

Columns are listed without relationships. Every table has an integer primary key `id`.

| Table | Model | Columns |
|---|---|---|
| `users` | [`User`](../backend/app/models.py#L33) | id, username, full_name, email, password_hash, role, is_active, password_changed_at, must_change_password, temp_password_expires_at, last_login_at, created_at |
| `employees` | [`Employee`](../backend/app/models.py#L55) | id, employee_code, user_id, full_name, designation, department, branch, work_email, work_phone, personal_phone, show_email_public, show_phone_public, personal_email_public, show_photo_public, photo_path, qr_token, joined_on, blood_group, is_active, created_at, updated_at |
| `company_info` | [`CompanyInfo`](../backend/app/models.py#L87) | id, name, tagline, description, website, contact_email, contact_phone, headquarters, reported_headcount, branches, services, hiring, legal_name, mission, vision, careers_url, products, social_links, logo_path, logo_dark_path, icon_path, show_headcount_public, public_sections, updated_at |
| `ai_proposals` | [`AIProposal`](../backend/app/models.py#L119) | id, kind, instruction, payload, status, provider, model, created_by, created_at, decided_at |
| `office_locations` | [`OfficeLocation`](../backend/app/models.py#L135) | id, name, latitude, longitude, radius_m, is_active, created_at |
| `attendance_records` | [`AttendanceRecord`](../backend/app/models.py#L147) | id, employee_id, work_date, window, scanned_at, latitude, longitude, accuracy_m, distance_m, office_id, location_status, note |
| `intern_attendance_records` | [`InternAttendanceRecord`](../backend/app/models.py#L170) | id, intern_id, work_date, window, scanned_at, latitude, longitude, accuracy_m, distance_m, office_id, location_status, note |
| `assessments` | [`Assessment`](../backend/app/models.py#L194) | id, title, description, topic, difficulty, creation_mode, status, starts_at, ends_at, results_released, delivery, created_by, created_at, published_at, series_id, session_no, session_label, audience, mode, exam_settings, announced_at, participants_frozen_at, projector_view |
| `questions` | [`Question`](../backend/app/models.py#L241) | id, assessment_id, position, text, explanation, source, time_limit_s, opened_at, closes_at, scan_opened_at, answer_check |
| `answer_options` | [`AnswerOption`](../backend/app/models.py#L266) | id, question_id, position, text, is_correct, qr_token |
| `submissions` | [`Submission`](../backend/app/models.py#L285) | id, assessment_id, question_id, option_id, intern_id, is_correct, submitted_at, channel |
| `rescan_grants` | [`RescanGrant`](../backend/app/models.py#L302) | id, assessment_id, question_id, intern_id, status, origin, reason, requested_at, decided_by, decided_at, decision_note, window_until, original_option_id, original_letter, original_text, original_submitted_at, replacement_option_id, replacement_letter, replacement_text, used_at, open_key |
| `participant_groups` | [`ParticipantGroup`](../backend/app/models.py#L340) | id, name, description, trainer_id, is_active, archived_at, created_by, created_at, updated_at |
| `group_members` | [`GroupMember`](../backend/app/models.py#L357) | id, group_id, user_id, added_by, added_at |
| `assessment_participants` | [`AssessmentParticipant`](../backend/app/models.py#L368) | id, assessment_id, user_id, via, created_at, released_at, release_reason, camera_exempt |
| `question_scans` | [`QuestionScan`](../backend/app/models.py#L385) | id, assessment_id, question_id, user_id, scanned_at |
| `assessment_attempts` | [`AssessmentAttempt`](../backend/app/models.py#L397) | id, assessment_id, user_id, status, end_reason, end_note, ended_by, started_at, deadline_at, finished_at, layout, report_key, tab_id, last_seen_at, page_state, switch_count, outside_ms, warnings, counters, camera_consent_at, camera_state, camera_faces, correct, incorrect, unanswered, marks, max_marks, percentage, passed, decision, decision_reason, decided_by, decided_at, rev |
| `attempt_answers` | [`AttemptAnswer`](../backend/app/models.py#L451) | id, attempt_id, question_id, option_id, marked, locked, updated_at |
| `proctor_events` | [`ProctorEvent`](../backend/app/models.py#L465) | id, attempt_id, assessment_id, user_id, event_uid, kind, category, started_at, returned_at, duration_ms, counted, number, signals, tallied, details, review, reviewed_by, reviewed_at, late, received_at |
| `proctor_actions` | [`ProctorAction`](../backend/app/models.py#L501) | id, attempt_id, assessment_id, user_id, kind, reason, event_id, actor_id, created_at, seen_at |
| `meeting_rooms` | [`MeetingRoom`](../backend/app/models.py#L520) | id, name, room_number, floor, capacity, facilities, image_path, qr_token, is_active, created_at |
| `room_bookings` | [`RoomBooking`](../backend/app/models.py#L535) | id, room_id, purpose, organizer, attendees, start_at, end_at, status, created_by, booked_by_name, booked_by_role, created_at, updated_at, cancelled_at, cancelled_by, ticket_token, ended_early_at |
| `room_entry_events` | [`RoomEntryEvent`](../backend/app/models.py#L571) | id, room_id, booking_id, owner_id, operator_id, kind, result, reason, message, token_hash, source, created_at |
| `app_settings` | [`AppSetting`](../backend/app/models.py#L599) | key, value |
| `activity_logs` | [`ActivityLog`](../backend/app/models.py#L606) | id, actor_id, action, entity_type, entity_id, summary, details, ip_address, created_at |
| `import_batches` | [`ImportBatch`](../backend/app/models.py#L622) | id, created_by, created_at, source, filename, total, created, updated, linked, skipped, rejected, results, rejected_rows |
| `intern_profiles` | [`InternProfile`](../backend/app/models.py#L643) | id, user_id, intern_code, full_name, program, batch, institution, roll_number, phone, department, designation, joined_on, end_on, blood_group, photo_path, show_photo_public, qr_token, created_at |
| `collection_forms` | [`CollectionForm`](../backend/app/models.py#L669) | id, audience, title, description, token, status, field_config, deadline, max_responses, google_form_url, google_sheet_url, revocations, created_by, created_at, updated_at, closed_at |
| `form_submissions` | [`FormSubmission`](../backend/app/models.py#L695) | id, form_id, reference, status, source, source_ref, values, errors, duplicates, submitted_at, photo_path, photo_public, reviewed_by, reviewed_at, review_note, user_id, employee_id, intern_id |
| `photo_requests` | [`PhotoRequest`](../backend/app/models.py#L722) | id, employee_id, requested_by, photo_path, status, note, created_at, reviewed_by, reviewed_at |
| `incidents` | [`Incident`](../backend/app/models.py#L745) | id, number, fingerprint, title, category, module, severity, status, source, occurrences, first_seen, last_seen, assignee_id, affected_versions, fixed_version, root_cause, resolution_notes, verification_evidence, ai_analysis, ai_analysed_at, reopen_count, resolved_at, closed_at, created_at |
| `incident_notes` | [`IncidentNote`](../backend/app/models.py#L780) | id, incident_id, author_id, kind, body, created_at |
| `error_events` | [`ErrorEvent`](../backend/app/models.py#L794) | id, occurred_at, source, category, module, severity, status_code, method, path, message, stack, request_id, app_version, user_id, user_role, fingerprint, incident_id |
| `recovery_events` | [`RecoveryEvent`](../backend/app/models.py#L817) | id, at, kind, component, outcome, attempts, detail, incident_id |
| `health_samples` | [`HealthSample`](../backend/app/models.py#L830) | id, at, component, status, latency_ms, detail, trigger |
| `support_tickets` | [`SupportTicket`](../backend/app/models.py#L842) | id, number, requester_id, requester_role, guest_name, guest_contact, subject, description, category, module, priority, status, team, assignee_id, routing_reason, related_assessment_id, incident_id, diagnostics, source, client_token, created_at, updated_at, first_response_at, resolved_at, closed_at, reopen_count, escalated, rating, rating_comment, resolution_confirmed |
| `ticket_messages` | [`TicketMessage`](../backend/app/models.py#L887) | id, ticket_id, author_id, author_role, kind, internal, body, created_at |
| `ticket_attachments` | [`TicketAttachment`](../backend/app/models.py#L903) | id, ticket_id, message_id, uploaded_by, path, filename, size, width, height, created_at |
| `notifications` | [`Notification`](../backend/app/models.py#L920) | id, user_id, kind, title, body, link, read_at, created_at |
| `feedback` | [`Feedback`](../backend/app/models.py#L933) | id, user_id, user_role, kind, module, rating, message, status, admin_note, created_at |
| `id_sequences` | [`IdSequence`](../backend/app/models.py#L950) | key, next_value, updated_at |
| `account_activations` | [`AccountActivation`](../backend/app/models.py#L960) | id, user_id, token_hash, created_at, expires_at, used_at, revoked_at, created_by |
| `credential_deliveries` | [`CredentialDelivery`](../backend/app/models.py#L977) | id, user_id, submission_id, channel, kind, status, recipient, attempts, last_error, provider, provider_ref, open_key, activation_id, requested_by, created_at, updated_at, sent_at |

## 7. Endpoints (generated from `backend/app/routers/*.py`)

The role requirement of each endpoint is set by its `Depends(...)` guard in the linked function (for example
`require_staff_trainer`, `require_roles("admin")` or `get_current_user`). Public endpoints (`/api/public/...`,
`/api/auth/login`, `/api/health`) need no token.

| Method | Path | Handler | Summary |
|---|---|---|---|
| GET | `/api/assessments` | [`list_assessments`](../backend/app/routers/assessments.py#L514) | List assessments (role-aware) |
| GET | `/api/assessments/my-results` | [`my_results`](../backend/app/routers/assessments.py#L557) | My released assessment results (intern) |
| POST | `/api/assessments` | [`create`](../backend/app/routers/assessments.py#L605) | Create assessment (draft) |
| GET | `/api/assessments/{aid}` | [`get_one`](../backend/app/routers/assessments.py#L622) | Assessment details (trainer view with answer key) |
| PUT | `/api/assessments/{aid}` | [`update`](../backend/app/routers/assessments.py#L629) | Replace assessment content (draft only) |
| PATCH | `/api/assessments/{aid}/schedule` | [`schedule`](../backend/app/routers/assessments.py#L647) | Change start/end time |
| POST | `/api/assessments/{aid}/publish` | [`publish`](../backend/app/routers/assessments.py#L671) | Publish assessment |
| POST | `/api/assessments/{aid}/close` | [`close`](../backend/app/routers/assessments.py#L695) | Close assessment (stop accepting answers) |
| POST | `/api/assessments/{aid}/release` | [`release`](../backend/app/routers/assessments.py#L718) | Release or hide results for interns |
| DELETE | `/api/assessments/{aid}` | [`delete`](../backend/app/routers/assessments.py#L736) | Delete assessment and its submissions |
| GET | `/api/assessments/{aid}/results` | [`results`](../backend/app/routers/assessments.py#L816) | Live results and analytics (trainer) |
| GET | `/api/assessments/{aid}/results.csv` | [`results_csv`](../backend/app/routers/assessments.py#L823) | Export results as CSV (trainer) |
| POST | `/api/assessments/scan/identify` | [`identify`](../backend/app/routers/assessments.py#L966) | Letter of an answer QR seen by the scanner (never its text) |
| GET | `/api/assessments/scan/preview` | [`scan_preview`](../backend/app/routers/assessments.py#L987) | Describe a scanned answer QR before submitting (intern) |
| POST | `/api/assessments/scan` | [`submit`](../backend/app/routers/assessments.py#L1007) | Submit a confirmed answer (intern) |
| POST | `/api/assessments/scan/question` | [`open_question`](../backend/app/routers/assessments.py#L1173) | Open a scanned question: the letters to choose from, never any text |
| POST | `/api/assessments/scan/answer` | [`answer_question`](../backend/app/routers/assessments.py#L1191) | Confirm a letter for the scanned question |
| POST | `/api/assessments/scan/ready` | [`ready`](../backend/app/routers/assessments.py#L1219) | Board Question and Answers: I am waiting for this question (no code to scan) |
| GET | `/api/assessments/scan/status` | [`scan_status`](../backend/app/routers/assessments.py#L1236) | Which question is open for me now (numbers and letters only) |
| GET | `/api/assessments/{aid}/me` | [`my_assessment`](../backend/app/routers/assessments.py#L1294) | Intern progress and (if released) results |
| GET | `/api/assessments/{aid}/live` | [`live_state`](../backend/app/routers/assessments.py#L1478) | Live session state with server time (trainer) |
| PATCH | `/api/assessments/{aid}/questions/{qid}/duration` | [`set_duration`](../backend/app/routers/assessments.py#L1483) | Set one question's countdown (any 1-5999 s) |
| POST | `/api/assessments/{aid}/durations` | [`apply_duration_to_all`](../backend/app/routers/assessments.py#L1498) | Apply one countdown to every question that has not started yet |
| PATCH | `/api/assessments/{aid}/delivery` | [`set_delivery`](../backend/app/routers/assessments.py#L1517) | Switch between self-paced and live timed delivery |
| POST | `/api/assessments/{aid}/live/start` | [`live_start`](../backend/app/routers/assessments.py#L1543) | Start a question's countdown (server timestamps) |
| POST | `/api/assessments/{aid}/live/reveal` | [`live_reveal`](../backend/app/routers/assessments.py#L1590) | “Scan first”: end scanning, show the question and start its countdown |
| POST | `/api/assessments/{aid}/live/stop` | [`live_stop`](../backend/app/routers/assessments.py#L1625) | End the running question now |
| POST | `/api/assessments/{aid}/live/adjust` | [`live_adjust`](../backend/app/routers/assessments.py#L1641) | Add/remove time on the running question, or set its remaining time |
| POST | `/api/assessments/{aid}/live/reset` | [`live_reset`](../backend/app/routers/assessments.py#L1668) | Return a started question to 'not started' (only if it has no answers) |
| POST | `/api/assessments/ai/distractors` | [`ai_distractors`](../backend/app/routers/assessments.py#L1692) | Mode A: AI generates incorrect options for a trainer's question |
| POST | `/api/assessments/ai/generate` | [`ai_generate`](../backend/app/routers/assessments.py#L1754) | Mode B: AI generates a complete, verified assessment draft (waits for it) |
| POST | `/api/assessments/ai/generate/jobs` | [`ai_generate_job`](../backend/app/routers/assessments.py#L1777) | Mode B with live progress: start a generation job |
| POST | `/api/assessments/ai/pdf/jobs` | [`ai_pdf_job`](../backend/app/routers/assessments.py#L1796) | Questions from a PDF: generate from study material, or import a paper |
| GET | `/api/assessments/ai/generate/jobs/{job_id}` | [`ai_generate_job_status`](../backend/app/routers/assessments.py#L1829) | Progress of a generation job (accepted questions so far) |
| POST | `/api/assessments/ai/generate/jobs/{job_id}/cancel` | [`ai_generate_job_cancel`](../backend/app/routers/assessments.py#L1837) | Stop a generation job; accepted questions are kept |
| POST | `/api/attendance/scan` | [`scan`](../backend/app/routers/attendance.py#L89) | Record attendance by scanning your own employee ID QR |
| GET | `/api/attendance/me/today` | [`my_today`](../backend/app/routers/attendance.py#L166) | Today's checkpoints for the signed-in employee |
| GET | `/api/attendance/me/month` | [`my_month`](../backend/app/routers/attendance.py#L196) | Monthly attendance calendar for the signed-in employee |
| GET | `/api/attendance/me/history` | [`my_history`](../backend/app/routers/attendance.py#L216) | Personal attendance scan history |
| GET | `/api/attendance/summary` | [`daily_summary`](../backend/app/routers/attendance.py#L229) | Daily attendance overview (admin) |
| GET | `/api/attendance/trend` | [`trend`](../backend/app/routers/attendance.py#L256) | Daily attendance trend (admin) |
| GET | `/api/attendance/report` | [`report`](../backend/app/routers/attendance.py#L293) | Employee-wise attendance report for a date range (admin) |
| GET | `/api/attendance/records` | [`records`](../backend/app/routers/attendance.py#L318) | Raw scan records for a date range (admin) |
| GET | `/api/attendance/export.csv` | [`export_csv`](../backend/app/routers/attendance.py#L331) | CSV export of attendance (admin) |
| GET | `/api/attendance/offices` | [`list_offices`](../backend/app/routers/attendance.py#L369) | Office geofences |
| POST | `/api/attendance/offices` | [`add_office`](../backend/app/routers/attendance.py#L374) | Add office geofence (admin) |
| PUT | `/api/attendance/offices/{oid}` | [`update_office`](../backend/app/routers/attendance.py#L385) | Update office geofence (admin) |
| DELETE | `/api/attendance/offices/{oid}` | [`delete_office`](../backend/app/routers/attendance.py#L399) | Delete office geofence (admin) |
| POST | `/api/auth/login` | [`login`](../backend/app/routers/auth.py#L47) | Sign in and receive a JWT access token |
| GET | `/api/auth/me` | [`me`](../backend/app/routers/auth.py#L76) | Current user profile |
| POST | `/api/auth/change-password` | [`change_password`](../backend/app/routers/auth.py#L82) | Change own password |
| POST | `/api/auth/activation/check` | [`activation_check`](../backend/app/routers/auth.py#L120) | Validate an activation link (shows whose account it is) |
| POST | `/api/auth/activate` | [`activate`](../backend/app/routers/auth.py#L137) | Activate an account: choose a password with a single-use link |
| GET | `/api/collect/fields` | [`fields`](../backend/app/routers/collect.py#L112) | Fields per audience and Google connection status |
| GET | `/api/collect/templates/{audience}.{fmt}` | [`template`](../backend/app/routers/collect.py#L135) | Blank template for employees or interns (CSV / Excel) |
| GET | `/api/public/templates/{audience}.{fmt}` | [`public_template`](../backend/app/routers/collect.py#L140) | Blank template (no data) - safe to share |
| GET | `/api/collect/forms` | [`list_forms`](../backend/app/routers/collect.py#L189) | Collection forms (optionally for one audience) |
| POST | `/api/collect/forms` | [`create_form`](../backend/app/routers/collect.py#L198) | Create a collection form (the audience decides the account role) |
| GET | `/api/collect/forms/{fid}` | [`get_form`](../backend/app/routers/collect.py#L214) | One form with its counts and share link |
| PUT | `/api/collect/forms/{fid}` | [`update_form`](../backend/app/routers/collect.py#L219) | Update title, required fields, deadline, limit and Google links |
| POST | `/api/collect/forms/{fid}/close` | [`close_form`](../backend/app/routers/collect.py#L251) | Stop accepting submissions |
| POST | `/api/collect/forms/{fid}/reopen` | [`reopen_form`](../backend/app/routers/collect.py#L256) | Accept submissions again |
| POST | `/api/collect/forms/{fid}/revoke` | [`revoke_form`](../backend/app/routers/collect.py#L261) | Revoke the shared link and issue a new one |
| DELETE | `/api/collect/forms/{fid}` | [`delete_form`](../backend/app/routers/collect.py#L266) | Delete a form and all its submissions (accounts stay) |
| GET | `/api/collect/forms/{fid}/qr.png` | [`form_qr`](../backend/app/routers/collect.py#L278) | QR code for the built-in form link or the Google Form link |
| GET | `/api/collect/forms/{fid}/submissions` | [`list_submissions`](../backend/app/routers/collect.py#L300) | Submissions of a form (private: administrators only) |
| GET | `/api/collect/forms/{fid}/submissions.{fmt}` | [`export_submissions`](../backend/app/routers/collect.py#L309) | Export submissions (CSV / Excel, formula-safe) |
| PATCH | `/api/collect/submissions/{sid}` | [`edit_submission`](../backend/app/routers/collect.py#L335) | Correct a pending submission before approval |
| POST | `/api/collect/submissions/{sid}/recheck` | [`recheck`](../backend/app/routers/collect.py#L354) | Run the duplicate and validity checks again |
| GET | `/api/collect/submissions/{sid}/photo` | [`submission_photo`](../backend/app/routers/collect.py#L365) | A pending submission's photo (private; administrators only) |
| POST | `/api/collect/submissions/{sid}/photo` | [`replace_submission_photo`](../backend/app/routers/collect.py#L378) | Add or replace the photo of a pending submission |
| DELETE | `/api/collect/submissions/{sid}/photo` | [`remove_submission_photo`](../backend/app/routers/collect.py#L395) | Remove the photo of a pending submission |
| POST | `/api/collect/submissions/{sid}/profile-photo` | [`replace_profile_photo`](../backend/app/routers/collect.py#L419) |  |
| DELETE | `/api/collect/submissions/{sid}/profile-photo` | [`remove_profile_photo`](../backend/app/routers/collect.py#L433) | Remove the photo from an approved person's profile |
| POST | `/api/collect/submissions/{sid}/photo-visibility` | [`photo_visibility`](../backend/app/routers/collect.py#L451) |  |
| GET | `/api/collect/photo-requests` | [`photo_requests`](../backend/app/routers/collect.py#L475) | Employees' profile photo update requests |
| GET | `/api/collect/photo-requests/{rid}/photo` | [`photo_request_photo`](../backend/app/routers/collect.py#L491) | The requested photo (private) |
| POST | `/api/collect/photo-requests/{rid}/approve` | [`approve_photo_request`](../backend/app/routers/collect.py#L504) | Use the requested photo (the QR code stays the same) |
| POST | `/api/collect/photo-requests/{rid}/reject` | [`reject_photo_request`](../backend/app/routers/collect.py#L522) | Keep the current photo |
| POST | `/api/collect/forms/{fid}/approve` | [`approve`](../backend/app/routers/collect.py#L543) | Approve submissions: creates accounts + QR identities (role from  |
| POST | `/api/collect/submissions/{sid}/reject` | [`reject`](../backend/app/routers/collect.py#L615) | Reject a pending submission (nothing is created) |
| POST | `/api/collect/submissions/{sid}/restore` | [`restore`](../backend/app/routers/collect.py#L630) | Move a rejected submission back to pending |
| POST | `/api/collect/submissions/{sid}/temporary-password` | [`reissue`](../backend/app/routers/collect.py#L644) |  |
| POST | `/api/collect/forms/{fid}/upload` | [`upload`](../backend/app/routers/collect.py#L693) | Add filled CSV / Excel templates as pending submissions |
| POST | `/api/collect/forms/{fid}/google-sync` | [`google_sync`](../backend/app/routers/collect.py#L713) | Read new Google Form responses (from the linked sheet) |
| GET | `/api/collect/forms/{fid}/exports/{kind}.zip` | [`export_ids`](../backend/app/routers/collect.py#L743) | QR codes or ID cards of the approved people of a form |
| GET | `/api/public/forms/{token}` | [`public_form`](../backend/app/routers/collect.py#L775) | Questions of a shared details form (no submitted data) |
| POST | `/api/public/forms/{token}/submit` | [`public_submit`](../backend/app/routers/collect.py#L819) | Submit details, optionally with a photo  |
| GET | `/api/public/students/{token}` | [`public_intern`](../backend/app/routers/collect.py#L862) |  |
| GET | `/api/public/interns/{token}` | [`public_intern`](../backend/app/routers/collect.py#L862) | Public intern identity opened by scanning an intern QR |
| GET | `/api/company` | [`get_info`](../backend/app/routers/company.py#L147) | Company information |
| PUT | `/api/company` | [`update_info`](../backend/app/routers/company.py#L159) | Update company information manually |
| POST | `/api/company/preview` | [`preview`](../backend/app/routers/company.py#L172) | Public QR profile preview of unsaved company information (nothing is saved) |
| GET | `/api/company/public-view` | [`public_view`](../backend/app/routers/company.py#L177) | The company exactly as the public QR profile shows it now |
| GET | `/api/company/history` | [`history`](../backend/app/routers/company.py#L182) | Audit history of company information changes |
| POST | `/api/company/branding/{slot}` | [`upload_logo`](../backend/app/routers/company.py#L218) | Upload a company logo or icon (PNG, JPG or WebP; validated) |
| DELETE | `/api/company/branding/{slot}` | [`remove_logo`](../backend/app/routers/company.py#L230) | Remove a company logo (the company name is shown instead) |
| POST | `/api/company/branding/{slot}/builtin` | [`builtin_logo`](../backend/app/routers/company.py#L235) | Use the official logo bundled with the application |
| POST | `/api/company/ai/propose` | [`propose`](../backend/app/routers/company.py#L244) | AI: turn a natural-language instruction into a change preview |
| GET | `/api/company/ai/proposals` | [`proposals`](../backend/app/routers/company.py#L265) | AI proposal history |
| POST | `/api/company/ai/proposals/{pid}/apply` | [`apply`](../backend/app/routers/company.py#L282) | Approve and apply an AI proposal |
| POST | `/api/company/ai/proposals/{pid}/reject` | [`reject`](../backend/app/routers/company.py#L303) | Reject an AI proposal |
| GET | `/api/employee-import/fields` | [`fields`](../backend/app/routers/employee_import.py#L49) | Import fields, limits and Google Sheets status |
| GET | `/api/employee-import/template.csv` | [`template_csv`](../backend/app/routers/employee_import.py#L58) | CSV template with sample rows |
| GET | `/api/employee-import/template.xlsx` | [`template_xlsx`](../backend/app/routers/employee_import.py#L64) | Excel template with sample rows and an Instructions sheet |
| POST | `/api/employee-import/parse` | [`parse`](../backend/app/routers/employee_import.py#L75) | Read an uploaded CSV / XLSX file (nothing is saved) |
| GET | `/api/employee-import/google/status` | [`google_status`](../backend/app/routers/employee_import.py#L89) | Google Sheets connection status (no secrets) |
| POST | `/api/employee-import/google/test` | [`google_test`](../backend/app/routers/employee_import.py#L98) | Test the Google connection for real (token, and optionally read a sheet) |
| POST | `/api/employee-import/google/worksheets` | [`google_worksheets`](../backend/app/routers/employee_import.py#L106) | List the worksheets of a Google Sheet shared with the service account |
| POST | `/api/employee-import/google/fetch` | [`google_fetch`](../backend/app/routers/employee_import.py#L114) | Read one worksheet (e.g. Google Form responses) for preview |
| POST | `/api/employee-import/validate` | [`validate`](../backend/app/routers/employee_import.py#L152) | Validate mapped records against the rules and existing data (nothing is saved) |
| POST | `/api/employee-import/commit` | [`commit`](../backend/app/routers/employee_import.py#L190) | Approve and import: creates employees, logins, QR identities (one transaction) |
| GET | `/api/employee-import/batches` | [`batches`](../backend/app/routers/employee_import.py#L343) | Import history |
| GET | `/api/employee-import/batches/{bid}` | [`batch_detail`](../backend/app/routers/employee_import.py#L355) | One import with per-row results (no passwords) |
| GET | `/api/employee-import/batches/{bid}/summary.{fmt}` | [`batch_summary`](../backend/app/routers/employee_import.py#L369) | Download the import summary (CSV or Excel) |
| GET | `/api/employee-import/batches/{bid}/rejected.{fmt}` | [`batch_rejected`](../backend/app/routers/employee_import.py#L383) | Download rejected rows with their errors (fix and re-import) |
| GET | `/api/employee-import/exports/qr.zip` | [`export_qr`](../backend/app/routers/employee_import.py#L414) | Employee QR codes as a ZIP (all active, one import, or chosen ids) |
| GET | `/api/employee-import/exports/id-cards.zip` | [`export_cards`](../backend/app/routers/employee_import.py#L424) | Digital ID cards (PNG per employee + print-ready A4 PDF) |
| GET | `/api/employee-import/exports/directory.{fmt}` | [`export_directory`](../backend/app/routers/employee_import.py#L440) | Employee directory (CSV or Excel; formula-safe) |
| POST | `/api/employee-import/employees/{employee_id}/temporary-password` | [`reissue`](../backend/app/routers/employee_import.py#L459) |  |
| GET | `/api/employee-import/stats` | [`stats`](../backend/app/routers/employee_import.py#L481) | Counts for the Employees page |
| GET | `/api/employees` | [`list_employees`](../backend/app/routers/employees.py#L150) | List and filter employees |
| GET | `/api/employees/departments` | [`departments`](../backend/app/routers/employees.py#L165) | Distinct departments |
| GET | `/api/employees/me` | [`my_employee`](../backend/app/routers/employees.py#L170) | Employee record of the signed-in user |
| GET | `/api/employees/me/photo-request` | [`my_photo_request`](../backend/app/routers/employees.py#L190) | My latest profile photo update request |
| GET | `/api/employees/me/photo-request/photo` | [`my_photo_request_photo`](../backend/app/routers/employees.py#L195) | The photo in my pending request |
| POST | `/api/employees/me/photo-request` | [`request_photo`](../backend/app/routers/employees.py#L206) |  |
| DELETE | `/api/employees/me/photo-request` | [`cancel_photo_request`](../backend/app/routers/employees.py#L225) | Cancel my pending photo request |
| GET | `/api/employees/{employee_id}` | [`get_employee`](../backend/app/routers/employees.py#L237) | Employee details |
| POST | `/api/employees` | [`create_employee`](../backend/app/routers/employees.py#L246) | Create employee (optionally with a login account) |
| PATCH | `/api/employees/{employee_id}` | [`update_employee`](../backend/app/routers/employees.py#L273) | Update employee |
| POST | `/api/employees/{employee_id}/status` | [`set_status`](../backend/app/routers/employees.py#L295) | Activate or deactivate employee |
| POST | `/api/employees/{employee_id}/account` | [`create_login_account`](../backend/app/routers/employees.py#L328) |  |
| POST | `/api/employees/{employee_id}/photo` | [`upload_photo`](../backend/app/routers/employees.py#L342) | Upload profile photo |
| DELETE | `/api/employees/{employee_id}/photo` | [`remove_photo`](../backend/app/routers/employees.py#L355) | Remove the profile photo (initials are shown instead) |
| POST | `/api/employees/{employee_id}/regenerate-qr` | [`regenerate_qr`](../backend/app/routers/employees.py#L368) | Issue a new QR token (invalidates printed ID cards) |
| GET | `/api/exam/active` | [`active`](../backend/app/routers/exam.py#L210) | Assessments that are running for me now (participants) |
| GET | `/api/exam/ice` | [`ice`](../backend/app/routers/exam.py#L229) | Connection servers for the live camera (people who need them only) |
| GET | `/api/exam/{aid}` | [`intro`](../backend/app/routers/exam.py#L251) | Exam introduction and my attempt state (no questions) |
| POST | `/api/exam/{aid}/join` | [`join`](../backend/app/routers/exam.py#L262) | Start or continue my attempt (the newest tab takes over) |
| PUT | `/api/exam/{aid}/answers` | [`answers`](../backend/app/routers/exam.py#L313) | Autosave answers (mobile exam) |
| POST | `/api/exam/{aid}/heartbeat` | [`heartbeat`](../backend/app/routers/exam.py#L326) | I am still here + monitoring events (idempotent per event) |
| POST | `/api/exam/report` | [`report`](../backend/app/routers/exam.py#L340) | Monitoring events from navigator.sendBeacon (page is closing) |
| POST | `/api/exam/{aid}/submit` | [`submit`](../backend/app/routers/exam.py#L369) | Submit my exam (final) |
| POST | `/api/exam/{aid}/leave` | [`leave`](../backend/app/routers/exam.py#L386) | Emergency exit: leave the assessment (confirmed, recorded) |
| POST | `/api/exam/{aid}/warnings/{wid}/seen` | [`warning_seen`](../backend/app/routers/exam.py#L396) | I have read this warning |
| GET | `/api/assessments/{aid}/monitor` | [`monitor`](../backend/app/routers/exam.py#L422) | Live dashboard: totals and one row per participant (trainer) |
| GET | `/api/assessments/{aid}/monitor/{uid}` | [`monitor_person`](../backend/app/routers/exam.py#L437) | One participant: incidents, warnings, decisions |
| POST | `/api/assessments/{aid}/announce` | [`announce`](../backend/app/routers/exam.py#L455) | Call the participants again (opens the assessment page) |
| POST | `/api/assessments/{aid}/people/{uid}/warn` | [`warn`](../backend/app/routers/exam.py#L469) | Send a warning to one participant |
| POST | `/api/assessments/{aid}/people/{uid}/terminate` | [`terminate`](../backend/app/routers/exam.py#L484) | End one participant's attempt now |
| POST | `/api/assessments/{aid}/people/{uid}/readmit` | [`readmit`](../backend/app/routers/exam.py#L497) | Let a person who left a QR assessment continue |
| POST | `/api/assessments/{aid}/people/{uid}/camera-exempt` | [`camera_exempt`](../backend/app/routers/exam.py#L509) | Let one person take it without a camera |
| POST | `/api/assessments/{aid}/events/{eid}/review` | [`review_event`](../backend/app/routers/exam.py#L529) | Mark one incident as reviewed or a false alarm |
| POST | `/api/assessments/{aid}/people/{uid}/decision` | [`decision`](../backend/app/routers/exam.py#L548) | Approve, flag, disqualify or restore a result |
| GET | `/api/assessments/{aid}/report.{fmt}` | [`report_file`](../backend/app/routers/exam.py#L578) | Assessment report as PDF, Excel or CSV (trainer) |
| GET | `/api/assessments/{aid}/people/{uid}/report.pdf` | [`person_file`](../backend/app/routers/exam.py#L590) | One participant's report as PDF (trainer) |
| GET | `/api/groups` | [`list_groups`](../backend/app/routers/groups.py#L125) | Groups I may manage |
| POST | `/api/groups` | [`create`](../backend/app/routers/groups.py#L130) | Create a group |
| GET | `/api/groups/trainers` | [`trainers`](../backend/app/routers/groups.py#L142) | Trainers a group can be assigned to |
| GET | `/api/groups/people` | [`people`](../backend/app/routers/groups.py#L151) | Search employees and interns to add |
| GET | `/api/groups/{gid}` | [`detail`](../backend/app/routers/groups.py#L170) | One group with its members |
| PUT | `/api/groups/{gid}` | [`edit`](../backend/app/routers/groups.py#L175) | Change name, description, trainer or active status |
| POST | `/api/groups/{gid}/archive` | [`archive`](../backend/app/routers/groups.py#L189) | Archive or restore a group (members and past assessments are kept) |
| POST | `/api/groups/{gid}/members` | [`add_members`](../backend/app/routers/groups.py#L202) | Add people (already added people are skipped) |
| POST | `/api/groups/{gid}/members/remove` | [`remove_members`](../backend/app/routers/groups.py#L214) | Remove people from the group (their accounts are not changed) |
| POST | `/api/groups/{gid}/import` | [`import_members`](../backend/app/routers/groups.py#L233) | Add members from a CSV or Excel list of IDs, usernames or e-mail addresses |
| GET | `/api/help/articles` | [`articles`](../backend/app/routers/help.py#L22) | FAQs, guides and troubleshooting for my role |
| GET | `/api/help/error-codes` | [`error_codes`](../backend/app/routers/help.py#L30) | Plain-language meaning of the app's error codes |
| POST | `/api/help/assistant` | [`ask`](../backend/app/routers/help.py#L46) | Ask the AI Support Assistant (Gemini free tier, falls back to the guides) |
| GET | `/api/help/public` | [`public_help`](../backend/app/routers/help.py#L56) | Sign-in help (no account needed) |
| POST | `/api/help/access-request` | [`access_request`](../backend/app/routers/help.py#L78) | Sign-in page: ask an administrator for account help |
| POST | `/api/intern-attendance/scan` | [`scan`](../backend/app/routers/intern_attendance.py#L123) | Record intern attendance by scanning your own intern ID QR |
| GET | `/api/intern-attendance/me/today` | [`my_today`](../backend/app/routers/intern_attendance.py#L196) | Today's checkpoints for the signed-in intern |
| GET | `/api/intern-attendance/me/month` | [`my_month`](../backend/app/routers/intern_attendance.py#L220) | Monthly attendance calendar and percentage for the signed-in intern |
| GET | `/api/intern-attendance/me/history` | [`my_history`](../backend/app/routers/intern_attendance.py#L229) | Personal intern attendance scan history |
| GET | `/api/intern-attendance/summary` | [`daily_summary`](../backend/app/routers/intern_attendance.py#L237) | Daily intern attendance (admin / authorised trainer) |
| GET | `/api/intern-attendance/report` | [`report`](../backend/app/routers/intern_attendance.py#L269) | Intern-wise attendance percentage for a date range (admin / authorised trainer) |
| GET | `/api/intern-attendance/interns/{iid}/month` | [`intern_month`](../backend/app/routers/intern_attendance.py#L293) | One intern's monthly calendar (admin / authorised trainer) |
| GET | `/api/intern-attendance/records` | [`records`](../backend/app/routers/intern_attendance.py#L304) | Raw intern scan records for a date range (admin / authorised trainer) |
| GET | `/api/intern-attendance/export.csv` | [`export_csv`](../backend/app/routers/intern_attendance.py#L316) | CSV report of intern attendance (admin / authorised trainer) |
| GET | `/api/intern-attendance/schedule` | [`get_schedule`](../backend/app/routers/intern_attendance.py#L373) | Intern attendance schedule (admin / authorised trainer) |
| PUT | `/api/intern-attendance/schedule` | [`put_schedule`](../backend/app/routers/intern_attendance.py#L379) | Update the intern attendance schedule (admin) |
| GET | `/api/interns/me` | [`me`](../backend/app/routers/interns.py#L75) | Intern record of the signed-in user |
| GET | `/api/interns/me/id-card.{fmt}` | [`my_card`](../backend/app/routers/interns.py#L80) | My intern ID card (server-rendered PNG or print-ready PDF) |
| GET | `/api/interns` | [`list_interns`](../backend/app/routers/interns.py#L94) | All interns (admin) |
| GET | `/api/interns/exports/qr.zip` | [`export_qr`](../backend/app/routers/interns.py#L122) | Intern QR codes as a ZIP (all active, or chosen ids) |
| GET | `/api/interns/exports/id-cards.zip` | [`export_cards`](../backend/app/routers/interns.py#L131) | Intern ID cards: purple PNG per intern + print-ready A4 PDF |
| GET | `/api/interns/unlinked` | [`unlinked`](../backend/app/routers/interns.py#L196) | Intern accounts that have no intern record yet (admin) |
| POST | `/api/interns/link` | [`link_existing`](../backend/app/routers/interns.py#L206) | Create the intern record for an existing intern account (admin) |
| POST | `/api/interns` | [`create_intern`](../backend/app/routers/interns.py#L230) | Add an intern: account + intern record + QR identity (admin) |
| PATCH | `/api/interns/{intern_id}` | [`update_intern`](../backend/app/routers/interns.py#L270) | Update an intern's details (admin) |
| GET | `/api/activity` | [`activity`](../backend/app/routers/misc.py#L46) | Audit / activity log (admin) |
| GET | `/api/dashboard/admin` | [`admin_dashboard`](../backend/app/routers/misc.py#L83) | Executive dashboard metrics (admin) |
| GET | `/api/dashboard/trainer` | [`trainer_dashboard`](../backend/app/routers/misc.py#L144) | Trainer dashboard metrics |
| GET | `/api/ai/status` | [`get_ai_status`](../backend/app/routers/misc.py#L207) | Configured AI provider (no secrets) |
| POST | `/api/ai/test` | [`ai_test`](../backend/app/routers/misc.py#L217) | Send a tiny test prompt to the configured provider (admin) |
| POST | `/api/ai/assistant` | [`assistant`](../backend/app/routers/misc.py#L255) | AI command centre: routes a request to the right workflow  |
| GET | `/api/settings` | [`get_settings_route`](../backend/app/routers/misc.py#L304) | Application settings (admin) |
| PUT | `/api/settings` | [`put_settings`](../backend/app/routers/misc.py#L321) | Update application settings (admin) |
| POST | `/api/qr/encode` | [`encode`](../backend/app/routers/misc.py#L361) | QR encoder: text/URL to PNG |
| POST | `/api/qr/resolve` | [`resolve`](../backend/app/routers/misc.py#L375) | QR decoder: identify what a scanned QR refers to |
| GET | `/api/onboarding/settings` | [`get_settings_`](../backend/app/routers/onboarding.py#L34) | Delivery settings, e-mail status and the next IDs |
| PUT | `/api/onboarding/settings` | [`put_settings`](../backend/app/routers/onboarding.py#L47) | Change ID formats and delivery settings |
| POST | `/api/onboarding/mail-check` | [`mail_check`](../backend/app/routers/onboarding.py#L61) | Check the e-mail connection (Gmail authorisation); sends nothing |
| POST | `/api/onboarding/test-email` | [`test_email`](../backend/app/routers/onboarding.py#L75) | Send a test e-mail to an authorised address |
| GET | `/api/onboarding/forms/{fid}/people` | [`people`](../backend/app/routers/onboarding.py#L113) | Approved people of a form with activation and delivery status |
| POST | `/api/onboarding/send` | [`send`](../backend/app/routers/onboarding.py#L139) | Send (or resend) welcome e-mails with ID cards; one or many people |
| POST | `/api/onboarding/deliveries/{did}/retry` | [`retry`](../backend/app/routers/onboarding.py#L162) | Retry a failed e-mail delivery |
| POST | `/api/onboarding/activation-link` | [`activation_link`](../backend/app/routers/onboarding.py#L180) | Create a new activation link to copy (single use, expiring) |
| GET | `/api/onboarding/deliveries` | [`history`](../backend/app/routers/onboarding.py#L188) | Delivery history |
| GET | `/api/onboarding/accounts/{uid}` | [`account`](../backend/app/routers/onboarding.py#L219) | Account details, activation status and e-mail delivery history |
| POST | `/api/onboarding/accounts/{uid}/send` | [`account_send`](../backend/app/routers/onboarding.py#L238) | E-mail the ID card and account details (with a fresh activation link) |
| POST | `/api/onboarding/accounts/{uid}/activation-link` | [`account_link`](../backend/app/routers/onboarding.py#L250) | Create a new activation link to copy (single use, expiring) |
| GET | `/api/onboarding/accounts/{uid}/credential-slip.pdf` | [`account_slip`](../backend/app/routers/onboarding.py#L259) | Credential information slip (PDF, no password) |
| GET | `/api/onboarding/accounts/{uid}/id-card.pdf` | [`account_card`](../backend/app/routers/onboarding.py#L271) | ID card as a print-ready PDF |
| POST | `/api/onboarding/accounts/{uid}/temporary-password` | [`account_temp_password`](../backend/app/routers/onboarding.py#L280) |  |
| GET | `/api/assessments/{aid}/projector` | [`preview`](../backend/app/routers/projector.py#L103) | What the projector shows now (for the floating preview) |
| POST | `/api/assessments/{aid}/projector` | [`open_projector`](../backend/app/routers/projector.py#L108) | Key for a read-only projector window |
| POST | `/api/assessments/{aid}/projector/show` | [`show`](../backend/app/routers/projector.py#L126) | Choose a released question, or release its answer there |
| GET | `/api/projector` | [`projector_state`](../backend/app/routers/projector.py#L152) | The presentation, for a projector window (its own key, no sign-in) |
| GET | `/api/public/config` | [`config`](../backend/app/routers/public.py#L22) | Client configuration (no secrets) |
| GET | `/api/public/company` | [`company_public`](../backend/app/routers/public.py#L37) | Public company information (approved sections only) |
| GET | `/api/public/branding` | [`branding_info`](../backend/app/routers/public.py#L42) | Company name and logo URLs for every screen |
| GET | `/api/public/branding/{slot}.png` | [`branding_image`](../backend/app/routers/public.py#L47) | Company logo (logo, logo-dark) or square icon (icon) |
| GET | `/api/public/employees/{token}` | [`public_employee`](../backend/app/routers/public.py#L61) | Public employee profile opened by scanning an ID QR |
| GET | `/api/public/qr/{kind}/{token}.png` | [`qr_image`](../backend/app/routers/public.py#L84) | QR image for an employee (e), intern (s), room (r), answer option (a) or question (q) |
| GET | `/api/room-entry/bookings/{bid}/ticket` | [`get_ticket`](../backend/app/routers/room_entry.py#L60) | Booking ticket: QR, validity, entry and exit history (owner / admin) |
| GET | `/api/room-entry/bookings/{bid}/ticket.png` | [`ticket_png`](../backend/app/routers/room_entry.py#L88) | Ticket as PNG (owner / admin) |
| GET | `/api/room-entry/bookings/{bid}/ticket.pdf` | [`ticket_pdf`](../backend/app/routers/room_entry.py#L93) | Printable ticket PDF (owner / admin) |
| POST | `/api/room-entry/bookings/{bid}/ticket/reissue` | [`reissue_ticket`](../backend/app/routers/room_entry.py#L98) | Replace the ticket QR; earlier copies stop working |
| GET | `/api/room-entry/tickets/{token}` | [`ticket_info`](../backend/app/routers/room_entry.py#L110) | What a scanned ticket refers to (no entry is granted here) |
| GET | `/api/room-entry/access` | [`access`](../backend/app/routers/room_entry.py#L132) | Can the signed-in user operate the room-entry scanner? Rooms to choose from |
| POST | `/api/room-entry/verify` | [`verify`](../backend/app/routers/room_entry.py#L147) | Verify a ticket at a room door (operators). Every attempt is logged. |
| POST | `/api/room-entry/exit` | [`record_exit`](../backend/app/routers/room_entry.py#L162) | Record an exit (operators). Never refused; no ticket needed. |
| GET | `/api/room-entry/logs` | [`logs`](../backend/app/routers/room_entry.py#L210) | Entry / exit log with filters (admin: all; operators: their own scans) |
| GET | `/api/room-entry/logs.csv` | [`logs_csv`](../backend/app/routers/room_entry.py#L222) | Entry / exit log as CSV |
| GET | `/api/room-entry/operators` | [`get_operators`](../backend/app/routers/room_entry.py#L265) | Assigned room operators (admin) |
| PUT | `/api/room-entry/operators` | [`put_operators`](../backend/app/routers/room_entry.py#L270) | Assign room operators (admin) |
| GET | `/api/rooms` | [`list_rooms`](../backend/app/routers/rooms.py#L77) | Rooms with live availability |
| GET | `/api/rooms/by-token/{token}` | [`by_token`](../backend/app/routers/rooms.py#L86) | Room opened by scanning its door QR |
| GET | `/api/rooms/utilization` | [`utilization`](../backend/app/routers/rooms.py#L94) | Booked hours per room over the last N days |
| GET | `/api/rooms/bookings` | [`bookings`](../backend/app/routers/rooms.py#L115) | Bookings in a time range (calendar / timeline) |
| GET | `/api/rooms/bookings/mine` | [`my_bookings`](../backend/app/routers/rooms.py#L128) | Bookings created by the current user (admin / trainer) |
| GET | `/api/rooms/availability` | [`availability`](../backend/app/routers/rooms.py#L154) | Rooms free for an interval |
| GET | `/api/rooms/{rid}` | [`get_room`](../backend/app/routers/rooms.py#L163) | Room details |
| POST | `/api/rooms` | [`create_room`](../backend/app/routers/rooms.py#L168) | Create meeting room (admin) |
| PUT | `/api/rooms/{rid}` | [`update_room`](../backend/app/routers/rooms.py#L181) | Update meeting room (admin) |
| POST | `/api/rooms/{rid}/image` | [`room_image`](../backend/app/routers/rooms.py#L195) | Upload room image (admin) |
| POST | `/api/rooms/{rid}/regenerate-qr` | [`room_regen`](../backend/app/routers/rooms.py#L207) | Issue a new door QR (admin) |
| POST | `/api/rooms/bookings` | [`create_booking`](../backend/app/routers/rooms.py#L308) | Create booking (admin / trainer) |
| PUT | `/api/rooms/bookings/{bid}` | [`update_booking`](../backend/app/routers/rooms.py#L329) | Modify booking (admin: any; trainer: own) |
| POST | `/api/rooms/bookings/{bid}/cancel` | [`cancel_booking`](../backend/app/routers/rooms.py#L353) | Cancel booking (admin: any; trainer: own) |
| POST | `/api/rooms/bookings/{bid}/end` | [`end_booking_early`](../backend/app/routers/rooms.py#L365) | End a meeting early: releases the room now and invalidates the ticket |
| POST | `/api/rooms/ai/find` | [`ai_find`](../backend/app/routers/rooms.py#L417) | AI: natural-language room search against real availability (admin / trainer) |
| POST | `/api/assessments/{aid}/run-again` | [`run_again`](../backend/app/routers/sessions.py#L93) | Run an assessment again as a new session |
| POST | `/api/assessments/{aid}/duplicate` | [`duplicate`](../backend/app/routers/sessions.py#L134) | Copy an assessment into a new editable draft |
| GET | `/api/assessments/{aid}/sessions` | [`sessions`](../backend/app/routers/sessions.py#L146) | Every session (run) of this assessment with its results |
| PATCH | `/api/assessments/{aid}/audience` | [`set_audience`](../backend/app/routers/sessions.py#L166) | Choose who may take this session |
| POST | `/api/assessment-audience/preview` | [`audience_preview`](../backend/app/routers/sessions.py#L183) | Who a selection means: unique people, sources and conflicts |
| GET | `/api/assessment-audience` | [`audience_options`](../backend/app/routers/sessions.py#L213) | Classes, programmes and interns to choose participants from |
| GET | `/api/rescans` | [`list_rescans`](../backend/app/routers/sessions.py#L280) | Rescan requests and grants for assessments you manage (trainer/admin) |
| GET | `/api/rescans/mine` | [`my_rescans`](../backend/app/routers/sessions.py#L295) | Your own rescan requests (intern) |
| POST | `/api/rescans` | [`request_rescan`](../backend/app/routers/sessions.py#L316) | Ask your trainer to allow one rescan of an answer (intern) |
| POST | `/api/rescans/{gid}/decide` | [`decide`](../backend/app/routers/sessions.py#L360) | Approve or reject an intern's rescan request (trainer/admin) |
| POST | `/api/rescans/grant` | [`grant`](../backend/app/routers/sessions.py#L386) | Give one participant permission to rescan one question |
| POST | `/api/rescans/{gid}/cancel` | [`cancel`](../backend/app/routers/sessions.py#L426) | Withdraw a pending request (intern) or an unused permission (staff) |
| GET | `/api/rescans/summary` | [`rescan_summary`](../backend/app/routers/sessions.py#L447) | Count of pending rescan requests (trainer/admin badge) |
| GET | `/api/support/meta` | [`meta`](../backend/app/routers/support.py#L98) | Ticket categories, modules, statuses (and staff for administrators) |
| POST | `/api/support/classify` | [`classify_preview`](../backend/app/routers/support.py#L121) | Suggest category, module, priority and the responsible person |
| POST | `/api/support/tickets` | [`create_ticket`](../backend/app/routers/support.py#L178) | Raise a support ticket (idempotent with client_token) |
| GET | `/api/support/tickets` | [`list_tickets`](../backend/app/routers/support.py#L234) | Tickets visible to me (scope=mine for only my own) |
| GET | `/api/support/tickets/{tid}` | [`get_ticket`](../backend/app/routers/support.py#L257) | Ticket with its conversation |
| POST | `/api/support/tickets/{tid}/messages` | [`add_message`](../backend/app/routers/support.py#L267) | Reply (or add a private note as staff) |
| POST | `/api/support/tickets/{tid}/attachments` | [`add_attachment`](../backend/app/routers/support.py#L307) | Add a screenshot (PNG, JPG or WebP, 5 MB) |
| GET | `/api/support/attachments/{aid}` | [`get_attachment`](../backend/app/routers/support.py#L340) | A screenshot (only for people who can see the ticket) |
| POST | `/api/support/tickets/{tid}/status` | [`change_status`](../backend/app/routers/support.py#L355) | Change the status (staff), or close / reopen (requester) |
| POST | `/api/support/tickets/{tid}/confirm` | [`confirm`](../backend/app/routers/support.py#L385) | Requester: confirm the fix (closes) or say it is not solved (reopens) |
| POST | `/api/support/tickets/{tid}/assign` | [`assign`](../backend/app/routers/support.py#L410) | Override the assignment (administrators) |
| POST | `/api/support/tickets/{tid}/take` | [`take`](../backend/app/routers/support.py#L428) | Technical Support: take a technical ticket |
| POST | `/api/support/tickets/{tid}/escalate` | [`escalate`](../backend/app/routers/support.py#L445) | Escalate: raise the priority and alert administrators |
| POST | `/api/support/tickets/{tid}/rating` | [`rate`](../backend/app/routers/support.py#L476) | Rate the support you received (1-5) |
| POST | `/api/support/tickets/{tid}/incident` | [`link`](../backend/app/routers/support.py#L502) | Link a ticket to an incident (or unlink) |
| GET | `/api/support/tickets/{tid}/audit` | [`ticket_audit`](../backend/app/routers/support.py#L515) | Audit trail of a ticket (support staff) |
| GET | `/api/support/stats` | [`stats`](../backend/app/routers/support.py#L532) | Support dashboard statistics (from stored records only) |
| GET | `/api/support/export.csv` | [`export_csv`](../backend/app/routers/support.py#L611) | Support report (CSV, no message contents) |
| GET | `/api/support/export.xlsx` | [`export_xlsx`](../backend/app/routers/support.py#L622) | Support report (Excel, no message contents) |
| GET | `/api/support/notifications` | [`notifications`](../backend/app/routers/support.py#L647) | My notifications (newest first) |
| GET | `/api/support/notifications/unread-count` | [`unread_count`](../backend/app/routers/support.py#L656) | Unread notification count |
| POST | `/api/support/notifications/read` | [`mark_read`](../backend/app/routers/support.py#L667) | Mark notifications as read |
| POST | `/api/support/feedback` | [`send_feedback`](../backend/app/routers/support.py#L695) | Send feedback or a feature request |
| GET | `/api/support/feedback/mine` | [`my_feedback`](../backend/app/routers/support.py#L714) | Feedback I sent |
| GET | `/api/support/feedback` | [`all_feedback`](../backend/app/routers/support.py#L720) | All feedback and feature requests (administrators) |
| PATCH | `/api/support/feedback/{fid}` | [`review_feedback`](../backend/app/routers/support.py#L743) | Review feedback (administrators) |
| POST | `/api/support/client-errors` | [`client_error`](../backend/app/routers/support.py#L787) | Browser error report (sanitized; no auth required) |
| GET | `/api/system/health` | [`get_health`](../backend/app/routers/system.py#L49) | Latest measured status of every component, metrics and incident summary |
| POST | `/api/system/diagnostics` | [`run_diagnostics`](../backend/app/routers/system.py#L99) | Run every health check now (one Gemini request when live_ai) |
| GET | `/api/system/history` | [`history`](../backend/app/routers/system.py#L115) | Health samples of one component |
| GET | `/api/system/errors` | [`errors`](../backend/app/routers/system.py#L136) | Sanitized error events |
| GET | `/api/system/errors/{eid}` | [`error_detail`](../backend/app/routers/system.py#L150) | One error with its sanitized stack trace |
| GET | `/api/system/logs` | [`logs`](../backend/app/routers/system.py#L158) | Recent sanitized application log lines |
| GET | `/api/system/recoveries` | [`recoveries`](../backend/app/routers/system.py#L164) | Automatic recovery history |
| GET | `/api/system/monitor` | [`monitor`](../backend/app/routers/system.py#L171) | Independent monitor: state and recent events |
| POST | `/api/system/monitor/sync` | [`monitor_sync_now`](../backend/app/routers/system.py#L178) | Import monitor events now |
| GET | `/api/system/staff` | [`incident_staff`](../backend/app/routers/system.py#L186) | People who can own an incident (name and role only) |
| GET | `/api/system/incidents` | [`incidents`](../backend/app/routers/system.py#L249) | Incidents (grouped recurring problems) |
| GET | `/api/system/incidents/{iid}` | [`incident`](../backend/app/routers/system.py#L262) | Incident with errors, tickets, notes and recovery history |
| POST | `/api/system/incidents` | [`create_incident`](../backend/app/routers/system.py#L276) | Open an incident manually (from an error or a ticket) |
| PATCH | `/api/system/incidents/{iid}` | [`update_incident`](../backend/app/routers/system.py#L314) | Update an incident (lifecycle, fix and verification) |
| POST | `/api/system/incidents/{iid}/notes` | [`add_note`](../backend/app/routers/system.py#L391) | Add an investigation note |
| POST | `/api/system/incidents/{iid}/analyse` | [`analyse`](../backend/app/routers/system.py#L436) | AI error analysis (suspected causes only; nothing is applied) |
| GET | `/api/system/incidents/{iid}/report.md` | [`incident_report_md`](../backend/app/routers/system.py#L518) | Download the developer diagnostic report (Markdown) |
| GET | `/api/system/report.md` | [`system_report_md`](../backend/app/routers/system.py#L528) | Download a system diagnostic report (Markdown) |
| POST | `/api/system/tickets` | [`tech_ticket`](../backend/app/routers/system.py#L560) | Create a technical ticket (from the health dashboard) |
| GET | `/api/users` | [`list_users`](../backend/app/routers/users.py#L94) | List users (admin); trainers may list interns |
| POST | `/api/users` | [`create_user`](../backend/app/routers/users.py#L127) | Create a user account (admin) |
| PATCH | `/api/users/{user_id}` | [`update_user`](../backend/app/routers/users.py#L140) | Edit account details, role or status (admin) |
| POST | `/api/users/{user_id}/reset-password` | [`reset_password`](../backend/app/routers/users.py#L172) | Set a new password for a user (admin) |

## 8. Endpoints added for sessions, rescans and the scanner (this release)

| Endpoint | Who | Purpose |
|---|---|---|
| `POST /api/assessments/{id}/run-again` | creator or admin | New independent session: label, delivery, start now or later, participants |
| `POST /api/assessments/{id}/duplicate` | creator or admin | New draft copy to edit |
| `GET /api/assessments/{id}/sessions` | staff | All sessions of the series, with answer counts |
| `PATCH /api/assessments/{id}/audience` | creator or admin | Change participants (409 once the session has ended) |
| `GET /api/assessment-audience` | staff | Interns, batches and programmes to choose from |
| `GET /api/assessments/scan/preview` | intern | Validate a scanned option, no write |
| `POST /api/assessments/scan` | intern | Confirmed answer; also consumes an approved rescan |
| `POST /api/rescans` | intern | Request a rescan with a reason (at least 5 characters) |
| `GET /api/rescans/mine` | intern | Own requests and their status |
| `GET /api/rescans?status=&assessment_id=` | staff | Requests (trainers see only their own assessments) |
| `POST /api/rescans/{id}/decide` | staff | Approve (optional window in seconds) or reject, with a note |
| `POST /api/rescans/grant` | staff | Grant directly without a request |
| `POST /api/rescans/{id}/cancel` | intern (pending) or staff | Withdraw |
| `GET /api/rescans/summary` | staff | Pending count for the badge |

Changed responses: assessment summaries now include `series_id`, `session_no`, `session_label`, `session_count`,
`audience`, `audience_summary`, `actions` (which lifecycle buttons to show) and `live_progress`. AI distractor
responses include the real `provider` and `model` that answered, plus a `note`.

## 9. Onboarding delivery and account management (this release)

New tables: `id_sequences` (next number per ID prefix; allocated with a compare-and-swap `UPDATE`, so two approvals
can never get the same ID), `account_activations` (single-use activation links: SHA-256 token hash, expiry, used /
revoked times - never the token) and `credential_deliveries` (every welcome e-mail: status pending / sending / sent /
failed, attempts, sanitised error, provider; a unique `open_key` allows only one e-mail per person in flight).
New column: `employees.blood_group` (optional, confidential - administrators and the employee only, never public).
`employees.joined_on` (Date of Joining) is required on new form submissions and printed on ID cards as DD/MM/YYYY.

| Method | Path | Purpose |
|---|---|---|
| GET/PUT | `/api/onboarding/settings` | ID formats (prefix, start, digits), credential method, link validity, auto e-mail; e-mail status; next IDs |
| POST | `/api/onboarding/test-email` | Test e-mail to an authorised address |
| GET | `/api/onboarding/forms/{id}/people` | Approved people of a form with activation and e-mail status |
| POST | `/api/onboarding/send` | Send / resend welcome e-mails to one or many (background) |
| POST | `/api/onboarding/deliveries/{id}/retry` | Retry a failed e-mail |
| GET | `/api/onboarding/deliveries` | Delivery history (filter by form, user, status) |
| GET | `/api/onboarding/accounts/{user_id}` | Username, ID, activation status, last sign-in, e-mail history |
| POST | `/api/onboarding/accounts/{user_id}/send` | E-mail ID card + account details (`resend: true` to send again) |
| POST | `/api/onboarding/accounts/{user_id}/activation-link` | New single-use link to copy |
| GET | `/api/onboarding/accounts/{user_id}/credential-slip.pdf` | Credential slip (never contains a password) |
| GET | `/api/onboarding/accounts/{user_id}/id-card.pdf` | ID card PDF |
| POST | `/api/onboarding/accounts/{user_id}/temporary-password` | New temporary password, shown once with its slip PDF |
| POST | `/api/auth/activation/check`, `/api/auth/activate` | Public activation page (`/activate#token`) |

All `/api/onboarding/*` endpoints are administrator-only. Setup: [EMAIL_SETUP.md](EMAIL_SETUP.md).

## 10. Meeting-room entry tickets (this release)

New columns on `room_bookings`:

- `ticket_token`: random, unique index `ux_room_bookings_ticket_token`. It is issued the first time the ticket is
  opened; older bookings get one lazily, and nothing was backfilled.
- `ended_early_at`.

New table `room_entry_events`: one row per door scan, recorded exit or ticket reissue. Columns: `kind`
(entry / exit / reissue), `result` (granted / denied / recorded), `reason`, `message`, `token_hash` (a SHA-256
prefix, never the token), `source` (camera / scanner / manual), room, booking, owner, operator and time.

New setting: `room_operators`, the user ids an administrator assigned. Admins and trainers are always operators.

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/room-entry/bookings/{id}/ticket` | owner, admin | QR (data URL), state, server time, door history |
| GET | `/api/room-entry/bookings/{id}/ticket.png` / `.pdf` | owner, admin | Printable ticket (only while valid) |
| POST | `/api/room-entry/bookings/{id}/ticket/reissue` | owner, admin | New token; old copies answer "Ticket replaced" |
| POST | `/api/rooms/bookings/{id}/end` | owner (trainer), admin | End meeting early: `end_at` = now, room released, ticket invalid |
| GET | `/api/room-entry/tickets/{token}` | signed in | Read-only ticket view; purpose/owner only for owner and operators |
| GET | `/api/room-entry/access` | signed in | Can operate? Rooms to choose from |
| POST | `/api/room-entry/verify` | operators | `{room_id, payload, source}` → granted / denied with reason, owner details; always logged |
| POST | `/api/room-entry/exit` | operators | `{room_id, booking_id?, payload?}` → always recorded, never refused |
| GET | `/api/room-entry/logs`, `/logs.csv` | operators (own) / admin (all) | Filters: `date_from`, `date_to` (IST days), `room_id`, `result`, `kind` |
| GET/PUT | `/api/room-entry/operators` | admin | Assign employee / tech-support accounts as room operators |

`/api/auth/me` and the login response now include `room_operator`. `/api/qr/resolve` recognises `/t/<token>` as
`type: ticket`. Booking objects now include `ended_early_at`, `has_ticket` and `can_end_early`.

## 11. Mobile exams and monitoring (this release)

| Table | Purpose | Rule enforced by the database |
|---|---|---|
| `assessment_attempts` | One person's attempt: order of questions, deadline, status, counters, decision | One per assessment and person |
| `attempt_answers` | Current answer, marked and final flags | One per attempt and question |
| `proctor_events` | Page switches and technical events | One per attempt and incident id |
| `proctor_actions` | Warnings, terminations and decisions, with who, when and why | – |

New columns: `assessments.mode` (`qr` for existing rows), `assessments.exam_settings` and `assessments.announced_at` (empty for
existing rows), `questions.answer_check`. The upgrade only adds; the previous version can still read an upgraded
database. Endpoints: section 7, file `exam.py`. Behaviour: [MOBILE_EXAM_GUIDE.md](MOBILE_EXAM_GUIDE.md).

## 12. Groups, participants, lock and live camera (2.4.0)

| Table | Purpose | Rule enforced by the database |
|---|---|---|
| `participant_groups` | Group with name, description, trainer and state | – |
| `group_members` | Who is in which group | A person is in a group once |
| `assessment_participants` | The list fixed at publishing, with the source, release and camera exemption | A person is on a list once |

New columns: `assessments.participants_frozen_at`; `assessment_attempts.counters`, `camera_consent_at`, `camera_state`,
`camera_faces`; `proctor_events.tallied`, `details`, `review`, `reviewed_by`, `reviewed_at`. The upgrade only adds.

- **423 `assessment_locked`**: answer to other requests while a person is inside an assessment of the level Advanced or higher,
  from its start, also before joining. Only that assessment's own endpoints, scanning, sign-in and notifications answer.
- **403 `camera_consent`**: the exam needs the camera agreement first.
- **WebSocket `/api/live/ws`**: new messages `camera` and `rtc` carry connection data between a phone and a trainer who may
  monitor that assessment. Nothing is stored.
- **`POST /api/assessments/scan/identify`** `{payload, assessment_id}`: says whether a scanned code is a valid answer of this
  assessment, with question number, letter and number of options, never texts. It saves nothing.
- **Privacy scanner** (`exam_settings.scanner` = `privacy`): `scan`, `scan/preview` and `me` leave out question and option texts
  while the assessment runs.
- **Single QR per question** (`exam_settings.qr_format` = `single`; stored settings without this field mean `multiple`). No table
  or column belongs to it: the codes are signed with the server's secret and not stored.
  A code is made from the question and its stored start time (`opened_at`, or `published_at` without a timer), so it is fixed
  while the question is open and different after a reset. After the end, `code` is a second one, only for approved rescans.
  - `POST /api/assessments/scan/question` `{payload, assessment_id}`: checks the code and answers with question number, letters
    and a pass for this person and this run of the question. It saves nothing.
  - `POST /api/assessments/scan/answer` `{answer_pass, letter}`: repeats every check and stores the answer. First one wins.
  - `GET /api/assessments/scan/status`: which question is open for me, time left and my last letter. Never texts.
  - The trainer's live data has `code {url, image}` per question. The address `/q/<code>` is masked in logs.
  - Codes of single options are refused with `single_qr` in this format.
- **WebSocket message `question`**: tells the phones that a question started or ended. It has no content; the phone then asks `status`.
- **Event kind `fullscreen_unavailable`**: the browser offered or allowed no full screen. One note per attempt, never counted.

## 13. Overlay limits, late joining, Run again and scan first (2.4.2)

| Table or column | Purpose |
|---|---|
| `question_scans` (new) | "Scan first": who scanned a question in time. One row per person and question (unique) |
| `questions.scan_opened_at` (new) | When scanning started. `opened_at` is then the moment of the reveal |

The upgrade only adds these. Everything else uses the existing JSON fields.

- **Settings** (`exam_settings`): `security.overlay_mode` (`off`, `automatic`, `manual`, `review`, `hybrid`; empty = as before 2.4.2),
  `overlay_limit`, `overlay_grace_s`; `presentation` (`standard`, `scan_first`, and since 2.5.0 `projector` for "Projector Assessment — No QR"; since 2.6.0 `board_question` for "Board Question — Mobile Shuffled Answers" and `board_letters` for "Board Question and Answers — Mobile Option Letters"); `scanner` (`normal`, `privacy`, `qr_only`); `front_camera`;
  `question_timer` (2.5.0; only for the three kinds without a code: `false` = no countdown, the trainer closes each question).
- **Counters:** `assessment_attempts.counters.overlay` is everything recorded, `overlay_dismissed` the false alarms. Only the
  difference is compared with the limit. At the limit with `automatic` the attempt ends with `overlay_limit`.
- **`POST /api/assessments/{id}/people/{uid}/readmit`** also accepts `overlay_limit`. It marks the event that ended the attempt as a false alarm.
- **Late joining:** `assessment_participants.released_at` and `release_reason` stay when the person joins; the attempt gets a
  `joined_late` entry. WebSocket message `late_join` goes to the trainer.
- **`POST /api/assessments/{id}/run-again`**: every field is optional (`title`, `label`, `description`, `mode`, `exam_settings`, `timers`,
  `audience`, `delivery`, `starts_at`, `ends_at`). What is left out stays as in the source session, which is never changed.
- **Scan first:** `live/start` opens scanning, `POST /api/assessments/{id}/live/reveal` shows the question and starts the time.
  `scan/question` then only notes the scan (no letters, no pass). `scan/status` gives the pass after the reveal, to people with a row in
  `question_scans`. Refusals: `not_revealed`, `scan_closed`, `not_scanned`.

## 14. Projector window (2.4.2)

| Column | Purpose |
|---|---|
| `assessments.projector_view` (new, JSON) | `{"question": id or null, "answers": [ids]}`: what the trainer chose to show, and the answers released for the projector |

- **Key:** `POST /api/assessments/{id}/projector` (creator or admin) returns a JWT with the issuer `qr-intelliscan-projector`, for one
  assessment and at most 12 hours. No other endpoint accepts it, and the projector accepts no sign-in. It is checked on every use: active
  user, unchanged password, role, right to manage the assessment.
- **`GET /api/projector`** (projector key) and **`GET /api/assessments/{id}/projector`** (trainer, for the floating preview) return the same
  data, built in one place (`presentation()` in `routers/projector.py`). It has no people, counts, scores or warnings. Before the start
  there is no question; while scanning only number and code; `is_correct` only after the trainer released the answer.
- **`WS /api/projector/ws`:** first message `{"type": "auth", "key": …}`. Sends only `{"type": "stage"}` ("ask again"). Accepts only
  `ping`. The trainer's own WebSocket gets the same hint with the assessment id, for everybody who watches it.
- **`POST /api/assessments/{id}/projector/show`** `{question_id, show, answer}`: choose a released question, release or hide its answer
  (only when the question is closed).

## 15. Camera quality (2.4.3)

No database change. In the live-camera messages of `WS /api/live/ws`, `quality` is one of `360`, `480`, `720`, `1080` (text), or `low` and
`high` from pages that were opened before 2.4.3. The server passes only these names on; anything else becomes `low`. The sizes, data rates and the
rules for changing them are in `frontend/src/lib/videoQuality.js`; the server never sees the video.
