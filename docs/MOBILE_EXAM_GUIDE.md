# Secure mobile assessments and live monitoring

How to create, run, monitor and review assessments in the two modes, and what the monitoring can and cannot show.

## 1. The two modes

| | QR live assessment | Secure mobile assessment |
|---|---|---|
| Where the questions are | On the projector | On each person's phone |
| How people answer | Scan the QR code beside the answer, then confirm | Tap an option |
| Who can take part | Employees and interns you assign | Employees and interns you assign |
| Changing an answer | Never: the first confirmed answer is final | Until submission, unless you turn off going back |
| Default monitoring for new assessments | Review later (recorded only) | Hybrid, limit 3 |

Assessments created before this release keep working exactly as before: no monitoring and no automatic opening.

## 2. For the trainer

### Create
1. **Assessments → New assessment**, then choose the mode at the top.
2. Choose the **participants**: interns, employees, both, departments, classes, programmes, or individual people.
3. Set the exam options (duration, pass mark, marks, negative marks, shuffling, going back, full screen, phones only,
   when the score is shown) and the monitoring options.
4. Add questions by hand, with AI, or from a PDF.
5. **Publish.** Without a start time it starts at once, and you go to the live dashboard.

### Questions from a PDF (panel "C · PDF")

| | Study material | Question paper |
|---|---|---|
| What it does | AI writes new questions using only the document | Copies the questions already in the document |
| Amount | 1 to 100 questions, 2 to 10 options | Up to 100 questions |
| Answers | Each question must quote its evidence from the document and passes a second answer check; failures are dropped | From the answer key in the paper |
| No answer key | – | AI suggests answers, marked **AI answer: verify** |
| Too little material | You get fewer questions and a message saying so | – |

- You **cannot publish** while an answer is unverified or missing. Choose the correct option or press
  **Answer is correct**.
- Limits: 10 MB and 200 pages. Scanned pages are read with Gemini, up to 40 pages. Check the wording of scanned
  questions, because text recognition can drop or change a word.
- Text in the PDF is treated as data. Instructions hidden in a document are not followed.
- **Privacy:** after you choose a file, a warning explains what goes to Google Gemini (free tier). Nothing is sent until
  you tick the confirmation, and the server enforces this. Study material always needs it. A question paper can be
  imported without it: scanned pages are then skipped and you mark missing answers yourself. Do not upload
  confidential documents. The app does not store the PDF.

### What happens when someone leaves the page

| Setting | The person | You |
|---|---|---|
| **Hybrid** (recommended) | Warned; exam submitted and locked at the limit | Alerted each time; you can step in at any point |
| **Automatic** | Warned; exam submitted and locked at the limit | See it on the dashboard |
| **Manual** | Nothing until you act | Alerted each time; you warn or end the attempt |
| **Review later** | Nothing | Decide after the exam |
| **No monitoring** | Nothing | – |

With a limit of 3: switch 1 gives a warning, switch 2 a final warning, and switch 3 submits the saved answers and
locks the exam. The limit can be 1 to 50, or "Monitoring only".

### During the assessment
**Monitor live** shows everyone with their progress, switches, time outside, warnings and latest event. It updates
by itself.

- **Green:** writing, or finished without events. **Yellow:** a warning or an interruption. **Red:** limit reached,
  ended or disqualified. **Grey:** not joined or disconnected.
- Click a person for the full history, to **Warn** them, or to **End attempt** (needs a reason; their saved answers
  are kept and nobody else is affected).
- **Call participants** opens the page again for assigned people who are signed in and have not finished.
- **End assessment** submits everyone's saved answers.

### Afterwards
- Open a person to **approve**, **flag** or **disqualify** (reason required). A disqualified result is left out of
  rankings, averages and pass/fail. Marks and answers are kept, and **Restore result** reverses it.
- Download the **PDF, Excel or CSV report**. It shows original and official marks side by side and the violation
  timeline. Each person also has their own PDF.
- **Release results** when you are ready. Correct answers are never sent to participants before that.

## 3. For participants
1. Sign in on your phone before the start, and keep the page open. The exam or the scanner opens by itself. If you
   sign in later, it opens then. A banner on every page also leads back to it.
2. Turn on "Do not disturb" and charge your phone. Press **Start exam**.
3. Answers are saved as you tap. If the connection drops, keep going: answers stay on the phone and are sent when
   you are back online.
4. Refreshing, signing in again or using another phone continues the **same** attempt with the same clock. Only one
   tab or phone can be used at a time.
5. Press **Submit**. If the time ends first, your saved answers are submitted for you.

## 4. What the browser can and cannot do

- **A page switch means only that the exam page was hidden or left.** A browser cannot tell another tab from another
  app, a phone call or a locked screen, and never learns what was opened. An event is not proof of cheating.
- **Closed browsers cannot be opened from outside.** The page must be open and the person signed in. Otherwise the
  assessment opens at their next sign-in.
- **Keeping the screen on** stops automatic dimming only. Anyone can still lock the phone with its button. It needs
  HTTPS and a recent browser (Safari 16.4 or later, Chrome, Edge); battery saver can refuse it. The page shows the state.
- **The camera needs permission.** The first time, the browser asks, and the person must allow it.
- **Full screen** is not available to web pages on iPhones. Those phones are not blocked by the setting.
- **"Phones and tablets only"**, copy blocking and all monitoring run in the participant's browser or rely on what it
  reports. A skilled person can get around them. Time limits, answers, marks, the switch limit and locks are enforced
  on the server.
- **A second device** or another person in the room cannot be detected.
- **Leaving for up to 5 seconds by reloading the page** is recorded as a technical event and not counted.
- **Lost connection** shows as "Disconnected" after 45 seconds. It is never counted as a switch. A switch made while
  offline is reported on reconnecting.
- In QR mode, choosing a photo instead of the live camera can hide the page and be recorded.
- PDF reports show names in all major Indian scripts. Searching or copying such a name from the PDF may not work,
  because joined letters are stored as shapes; use Excel or CSV for that.

## 5. How it works

| Part | File |
|---|---|
| Settings and defaults | `backend/app/services/exam_settings.py` |
| Attempts, answers, incidents, warnings, locks, decisions | `backend/app/services/attempts.py` |
| Exam, monitoring and report endpoints, WebSocket | `backend/app/routers/exam.py` |
| PDF reading, OCR, parsing and generation | `backend/app/services/pdf_questions.py` |
| Reports | `backend/app/services/assessment_reports.py`, fonts in `pdf_fonts.py` (Noto Sans, SIL Open Font License) |
| WebSocket hub | `backend/app/services/realtime.py` |
| Automatic opening | `frontend/src/lib/live.jsx` |
| Switch detection and heartbeat | `frontend/src/lib/proctor.js` |
| Keeping the screen on | `frontend/src/lib/wakeLock.js` |
| Exam, dashboard | `frontend/src/pages/Exam.jsx`, `frontend/src/pages/Monitor.jsx` |

- **One absence counts once.** Each absence has one id, however many browser events it causes. It is sent at once
  with `sendBeacon`, kept on the phone, and repeated with the next heartbeat (every 15 s) until the server confirms
  it. The server ignores repeated ids.
- **One attempt per person** is a unique rule in the database. Every change to an attempt locks its row first, so an
  answer and a termination cannot cross.
- **WebSocket messages are hints.** Screens reload from the API and also poll, so a lost message only causes a delay.
  The server must run as a single process, as it does now.
- **Data:** tables `assessment_attempts`, `attempt_answers`, `proctor_events` and `proctor_actions`; new columns
  `assessments.mode`, `exam_settings`, `announced_at` and `questions.answer_check`. The upgrade runs at start-up and
  changes no existing row.
- **Retention:** switch events and network details are deleted after `PROCTOR_RETENTION_DAYS` (180; at least 7; 0 keeps them).
  Attempts, answers and results stay.

## 6. Manual test on real devices (not yet performed)

Use one computer for the trainer and at least two phones (one Android with Chrome, one iPhone with Safari), over
HTTPS. Use demo accounts, not real staff.

**Preparation.** Trainer: sign in on the computer. Participants: sign in on the phones and stay on any page.

| # | Trainer | Participant | Expected |
|---|---|---|---|
| 1 | Publish a mobile assessment with 5 questions, hybrid, limit 3 | Watch the phone | The exam page opens by itself within a few seconds |
| 2 | Open Monitor live | Press Start exam and answer 2 questions | Progress changes without a reload |
| 3 | – | Do not touch the phone for longer than its auto-lock time | The screen stays on if the badge says "Screen stays on" |
| 4 | Watch the row | Open another app for 5 seconds and return | One switch, a warning on the phone, the row turns yellow |
| 5 | – | Reload the page | Same question set, same clock, answers kept, switch count unchanged |
| 6 | – | Turn on flight mode, answer one question, turn it off | "Kept on this phone", then "All saved" |
| 7 | – | Lock the phone with its button and unlock it | Counted as the second switch, final warning |
| 8 | – | Switch apps once more | The exam is submitted and locked; answers are kept |
| 9 | End another person's attempt with a reason | Watch that phone | It locks at once and shows the reason; others continue |
| 10 | Disqualify, then restore | – | The person leaves and returns to the ranking |
| 11 | Download the three reports | – | Marks and timeline match the dashboard |
| 12 | Publish a QR assessment | Watch the phone | The scanner opens and asks for or starts the camera |
| 13 | Present the questions | Scan and confirm an answer | Recorded once; a second scan of the question is refused |
| 14 | Publish while a phone is signed out | Sign in afterwards | The assessment opens after sign-in |
| 15 | – | Receive a call during an exam | Note how it is recorded on this phone model |

**iPhone: also check** that reloading the page (step 5) is not counted. Safari may order its page events differently
from Chrome. If it is counted, use "Manual" or "Review later" for classes with iPhones and report it.
