# Live demonstration guide

A step-by-step script for presenting QR IntelliScan, with preparation, a suggested split between four presenters,
what to do if something goes wrong, and the checks to run on real phones beforehand.

## 1. Preparation (the day before and 15 minutes before)

**The day before**
- [ ] Run the manual device checks in section 6 on at least one Android phone and one iPhone, and note the results.
- [ ] Prepare the dummy demo data: one trainer account, one or two intern accounts and one short live assessment
      (2–3 questions, 4 options, 60–90 s each). Use dummy names only.
- [ ] Charge every phone. Install nothing; the app runs in the browser.
- [ ] Decide who presents each part (section 3) and rehearse the hand-overs once.

**15 minutes before**
- [ ] Open https://qr-intelliscan-frontend.onrender.com on the presenting laptop and **sign in**. The free server
      sleeps after about 15 minutes without use, and the first load can take 15–20 s or more. A "waking the server"
      message is normal.
- [ ] Sign in on the intern phone(s) and allow camera access once.
- [ ] Laptop: set the projector display to **extend**, not mirror (Windows: Win + P, Mac: System Settings, Displays). Turn screen brightness up; turn notifications off.
- [ ] Keep these tabs open on the laptop: Dashboard (admin), the demo assessment's detail page (trainer), and
      Rescans.
- [ ] Have the local copy ready as a backup (section 5).

## 1b. Intern onboarding e-mail (optional)
Approve an intern onboarding submission (or use **Add intern** with "Activation link"), then **E-mail ID card &
account details**. The e-mail holds the red ID card PDF, the credential slip PDF and an activation link, and no
password. Use only your own test address.

## 2. Accounts used in the demo

| Account (username) | Use |
|---|---|
| Admin (`admin`) | Dashboard, employees, interns (Add intern, Complete details), attendance reports, rooms, System Health |
| Trainer (`trainer`) | Assessments, live projector, rescans, intern attendance (if allowed) |
| Intern (`intern`, "Demo Intern", phone) | Scanning answers, requesting a rescan, My ID Card (red), intern attendance, Assessment Results |
| Employee (`employee`, optional) | QR + GPS attendance (works only inside an attendance window and near the office location) |

The demo intern's details are demo data (college "Demo data - not a real person"). `student` still signs in to the
same demo intern account.

Do not show passwords on the projector. Sign in before the session starts.

## 3. Suggested split for four presenters

The parts below are a suggestion. Assign them among yourselves; times are approximate for a 20–25 minute slot.

| Part | Content | Time |
|---|---|---|
| **Presenter 1: Introduction and architecture** | Problem and goals; the roles; architecture diagram (React → FastAPI → PostgreSQL/Supabase, Gemini); technology list; free-tier deployment | 4–5 min |
| **Presenter 2: Identity, attendance and rooms** | Employee QR and public verification page; ID card; attendance windows + geofence; room door QR, availability and booking (double booking refused) | 5–6 min |
| **Presenter 3: Assessments live** | Create/AI-generate questions; Run live on the projector; intern scans with capture + confirm; End now / ±15 s; results release | 7–8 min |
| **Presenter 4: Reliability, rescans, sessions and testing** | Rescan request → approval → one extra answer; Run again → Session 2 with new QR codes; AI fallback (model shown); performance before/after; tests and limitations | 5–6 min |

## 4. Demonstration script

### 4.1 Dashboard and architecture (admin)
1. Show the admin dashboard: headcount, attendance today and room status. Each number comes from the database,
   with no placeholder values.
2. Mention the roles and that every rule is enforced on the server.

### 4.2 Employee QR identity
1. **Employees** → open one dummy employee → show the QR code and ID card.
2. Scan the employee QR with any phone camera. The public verification page opens and shows only approved fields.
3. In the app, press **Scan QR** (a large window on the laptop, full screen on a phone). Tap **View Employee** on the
   card: the profile opens directly, with no extra pop-up. Attendance is never recorded from here.
4. Attendance: sign in as `employee` (or `intern`), open **Attendance** → **Open camera** and show your own ID card.
   It is recorded automatically (green tick with the time) and the camera closes. A colleague's card shows
   "Not your ID card". Location must be allowed and inside the office radius, during an open window.

### 4.3 Rooms
1. **Rooms**: point out the live status of each room.
2. Book a room for a free slot.
3. Try to book the same room for an overlapping time. The booking is refused, because the database itself blocks
   overlaps.

### 4.3b Room entry ticket (cinema style)
1. Sign in as `trainer` and book a room. In **My Bookings**, choose **View QR Ticket**: it shows the room, slot, QR,
   validity and countdown, with full screen, PNG and PDF. Before the start it shows *Valid · not started yet*.
2. In a second window, sign in as `admin` and open **Room Entry**. Choose the same room and **Start camera scanner**,
   then show the ticket.
   - **During the slot:** a green *Access granted* with the owner, end time and remaining time. The scanner is ready
     again after about 3 s. Show it again later: re-entry is allowed.
   - **Before the slot:** red *Booking not started*. At another room: *Wrong room*.
3. **Record exit without ticket.** Exits are never refused.
4. Back as `trainer`, while the meeting is running: **End meeting early** → scan again → *Meeting ended early*. The room
   is free at once.
5. **Room Entry → Entry log:** filter, then export CSV. Point out the note that a scan is not proof of occupancy.

### 4.4 Assessment: AI assistance
1. **Assessments → New**.
2. Type "What is 7 x 8?" with answer "56" and ask for wrong options. They appear instantly and the label says
   *simple arithmetic is computed locally*.
3. Type a normal question ("Which planet is known as the Red Planet?" with answer "Mars") and ask the AI. The
   status line shows which model answered. If Google is overloaded, it says so and names the fallback model.
4. (Optional) **Generate** 2–3 questions on a topic. They are checked and shown for review, never published
   automatically.

### 4.5 Live session on the projector
1. Open the demo assessment, click **Run live**, then **Open Projector View**. Drag the new window to the projector and
   press **F**. Use the rest of the application on the laptop: the assessment stays in the corner as a small window.
2. Start question 1. Each option shows its own QR code and a countdown.
3. On the intern phone, follow these steps:
   - Tap **Scan**. The full-screen camera opens.
   - Point it at the projector. Every option QR gets a white outline and a pill: **Select Answer A**, **B**, … Point
     out that nothing happens yet: detection never chooses for the user.
   - If needed, pinch to zoom (on Android, the torch too), or press the shutter to freeze the picture.
   - Tap the pill of the chosen answer.
   - The confirm screen shows the question, the option letter and text, and the time left.
   - Tap **Confirm**. The success screen does not reveal whether the answer is right.
4. On the laptop, press **+15 s**. Every screen's countdown moves together, because the server holds the
   deadline.
5. Press **End now** and confirm. Answers close immediately.
6. Go to the next question. After the last one, the session ends by itself. Show that it no longer says "Live" and
   now offers **Run again**.

> New assessments use **Single QR per question**: scan the one code, choose a letter and confirm. The steps above with a code
> beside each answer apply to **Multiple QR per question**, the second format in the assessment settings.

### 4.6 Rescan with approval
1. On the intern phone, scan the same question again. It is locked and offers **Request rescan**.
2. Request a rescan with a reason, for example "Scanned option C by mistake".
3. On the laptop, open **Rescan requests**. Show the intern, question, original answer and reason, then click
   **Approve**. Choose a window such as 2 minutes, because the question has closed.
4. The intern scans again and confirms. The answer is replaced once. Try again: the permission cannot be reused.
5. Show the history: the original answer, who approved it and when.

### 4.7 Run again (new session)
1. On the ended assessment, click **Run again** → **Customize and Run Again**. Name the session "Class B", choose
   participants, and click **Start new session**.
2. Show that the new session has **new QR codes**. Scanning a code from session 1 is refused as an earlier
   session.
3. Open **Sessions** to see the history, with a CSV per session.

### 4.7b Secure mobile exam with live monitoring (two phones)
1. New assessment → **Secure mobile assessment** → panel **C · PDF** → *Question paper* → upload a short paper with an
   answer key. Show the imported questions and the verification badges.
2. Choose the demo employee and demo intern, keep *Hybrid, limit 3*, and publish. The exam opens on both phones.
3. On one phone, switch to another app and return. Show the warning on the phone and the yellow row on the dashboard.
4. End the other attempt with a reason. Only that phone locks.
5. Open the person, show the history, disqualify and restore, then download the PDF report.
6. Say clearly: the system records that the page was left, not what was opened.

Device test list: [MOBILE_EXAM_GUIDE.md](MOBILE_EXAM_GUIDE.md), section 6.

### 4.8 Results
- **Release results**: interns now see their score. Rescan requests can no longer be made.

### 4.9 System Health and testing (closing)
- Open **System Health**: checks, recent errors and incidents.
- Quote the measured numbers:
  - 573 automated tests pass on both SQLite and PostgreSQL;
  - the admin dashboard went from 15.7 s to about 1.2–1.7 s.
- State the limitations honestly: free-tier cold start; Gemini overload is outside our control; camera behaviour
  varies by phone.

## 5. If something goes wrong

| Problem | What to do |
|---|---|
| Site shows "waking the server" for a long time | Wait up to a minute; it is the free tier starting. Keep talking through the architecture. |
| Phone camera will not open | Check the browser's camera permission for the site. As a fallback, use **Upload image** on the scan page, or the phone's own camera app, which opens the `/a/<token>` link. |
| Code not read | Move closer or use zoom. Make sure only one code is inside the box. Increase projector brightness or reduce glare. The app's advice line says what is wrong (dark, bright, blurry, two codes). |
| AI says all models are busy | This is Google's free tier being overloaded. Show the clear message, then use the arithmetic example, which works locally. Type the options by hand if needed. |
| Internet fails | Run the local copy: backend `uvicorn main:app --port 8000`, frontend `npm run dev`, then open http://localhost:5173. For phones on the same Wi-Fi, see README section 5. |
| Assessment is in the wrong state | Use **Run again** to start a fresh session, or create a new 2-question live assessment (about 1 minute). |

## 6. Manual device checks (not yet performed; run them before the demo)

The scanner was tested only in desktop Chrome with a synthetic fake-camera video. Nothing below has been tested on
a physical phone yet. Tick each item on one Android phone (Chrome) and one iPhone (Safari).

**Android (Chrome)**
1. [ ] Scan page opens the **rear** camera, and the picture is sharp (autofocus works).
2. [ ] Zoom changes the picture, and a code read while zoomed in is correct.
3. [ ] The torch button appears and turns the light on and off. It may not exist on some phones.
4. [ ] From the back of the room, a projected option QR is read after pressing the shutter, with zoom if needed.
5. [ ] With all four option codes in view, four outlines and four pills appear (Select Answer A–D), and tapping B
       opens the confirm screen for B. Pinch zoom works and the page itself does not zoom or scroll.
6. [ ] Nothing is submitted before you press **Confirm**, and **Cancel** returns to the camera with no answer saved.
7. [ ] After answering, the camera light/indicator turns off when you leave the page or switch apps.
8. [ ] Request rescan → trainer approves → scanning again replaces the answer exactly once.

**iPhone (Safari)**
1. [ ] Camera permission prompt appears, and the rear camera opens.
2. [ ] Projected codes are outlined and tappable (Safari uses the zxing-wasm worker). Pinch zoom works; Safari
       normally offers no hardware zoom or torch, so those buttons may not appear. The scanner fills the window.
3. [ ] Several codes give several pills; Cancel and Confirm behave as on Android.
4. [ ] The camera is released when leaving the page.
5. [ ] On an iPad or iPhone used as the projector screen: the full-screen view fills the browser window, because Safari
       blocks real full-screen for web pages. Check that the countdown and End now dialog are fully visible.

**Laptop (Chrome or Edge, built-in webcam)**
1. [ ] The scan page opens the webcam full screen; a printed or on-screen code is outlined and opens only after
       clicking its pill.
2. [ ] Trackpad pinch and the mouse wheel zoom the camera, not the page; double-clicking the zoom indicator resets.
3. [ ] A USB/Bluetooth scanner in the **Scanner** tab types the payload and it is accepted.
4. [ ] The projector window enters full screen with F and Escape leaves it.

Record which phone models and browsers were used and any failures. Do not describe the scanner as tested on phones
until these checks are done.
