# Secure mobile assessments and live monitoring

How to create, run, monitor and review assessments in the two modes, and what the monitoring can and cannot show.
Version 2.4.0 adds security levels, the assessment lock, the black screen, groups and optional live cameras. Version 2.4.2
adds limits for suspected overlays, joining after "Not now", Run again with other settings, the QR-Only scanner and
"Scan first, reveal later".

## 1. The two modes

| | QR live assessment | Secure mobile assessment |
|---|---|---|
| Where the questions are | On the projector | On each person's phone |
| How people answer | Scan the question's one QR code, choose a letter, confirm (or scan the code beside the answer, see "QR format") | Tap an option |
| Who can take part | Employees and interns you assign | Employees and interns you assign |
| Changing an answer | Never: the first confirmed answer is final | Until submission, unless you turn off going back |
| Default for new assessments | Advanced level, hybrid, limit 3, black screen on | The same |
| What the phone shows | Privacy scanner (default): only marks and the letters A, B, C… | Questions and answers |
| Full screen | Required from Advanced up | Required from Advanced up |
| Live camera of participants | Only with "Scan first, reveal later" or "Projector Assessment — No QR" | Optional |

Assessments created earlier keep their own settings. Nothing is switched on for them afterwards.

### The seven kinds of assessment

| Choose | Big screen | Phone | Rear camera |
|---|---|---|---|
| QR · Single QR per question · Standard | Question, answers and one code | Scan, then the letters | To scan |
| QR · Single QR per question · Scan first, reveal later | First only the code, then the question | Scan, wait, then the letters | To scan |
| QR · Multiple QR per question | One code beside every answer | Scan the code of the answer | To scan |
| Secure mobile assessment | Nothing (optional) | The whole exam | No |
| QR · **Projector Assessment — No QR** (2.5.0) | Question, answers, number and countdown, no code | Only the letters, in the person's own order | **No** |
| QR · **Board Question — Mobile Shuffled Answers** (2.6.0) | Number, question and countdown, no answers, no code | The answer texts in the person's own order, with the person's own shuffled letters (2.6.2) | **No** |
| QR · **Board Question and Answers — Mobile Option Letters** (2.6.0) | First only the number (people get ready), then question, answers and countdown | Waiting, then only the letters, in places of their own | **No** |

### Projector Assessment — No QR (2.5.0)

Create a QR live assessment and choose **Projector Assessment — No QR** under "QR codes on the big screen". It is always
trainer-paced: you start each question from the live session (or the floating bar), close it, add or take away time and move
to the next one, exactly as with the other live assessments.

- **Participants** are taken to their answer page as soon as you publish (if "Open automatically" is on), or open it from
  Assessments. No code is scanned and no rear-camera permission is asked for. When you start a question, the letter buttons
  (A–B up to A–J, 2 to 10 answers) appear by themselves; between questions the page waits.
- **Only letters reach the phone.** The server never sends the question text, the answer texts or which answer is correct while
  the assessment runs. Each letter means the answer shown beside the same letter on the projector.
- **Own order per person and question.** The buttons are placed in a different order for every person and every question,
  computed on the server from the person and the question, so a refresh, a reconnection or a second tab shows the same order.
- **Choose, then confirm.** The first confirmed answer is final; a second one, an answer after the question closed, an answer for
  somebody else's permission and answers from people not assigned are refused by the server.
- **Timer:** with "Countdown for each question" (default) every question has its own server-side countdown. Turned off, no
  countdown is shown anywhere and a question stays open until you close it (at most 99:59, the longest timer).
- **Monitoring** follows the chosen security level as for the other kinds: page switches, suspected overlays, full screen,
  black screen and, with "Front camera" on, the live front camera (after the person agrees) with the face check. The live
  session shows how many people are on their answer page.
- **Run again**, editing and AI-generated questions keep this kind and its settings like any other setting.

### Board Question — Mobile Shuffled Answers (2.6.0)

Choose it under "QR codes on the big screen". Trainer-paced like the projector assessment: you start, close and adjust every
question from the live session or the floating bar.

- **Big screen:** question number, question and countdown, never the answers and never a code.
- **Phones:** when you start a question, every assigned phone shows the **answer texts** (2 to 10), in an order of its own
  for every person and question. Since 2.6.2 the letters are shuffled too (for example C, A, D, B from top to bottom),
  with a second order of their own, so a phone never simply reads A, B, C, D. The correct answer therefore has a different letter on
  different phones. The question text and which answer is correct are never sent to a phone.
- **Scoring by the answer itself.** The phone sends the letter it showed; the server works out the same order again (from
  a secret, the person and the question) and records the answer behind that letter. A refresh, a reconnection or a second
  tab shows the same order. People see their own letters in their confirmation and, after release, in their results; the
  trainer's results list the answers with their original letters.
- **Showing the answer afterwards:** "Reveal answer" (live page) and "Show answer" on the projector show only the correct
  answer's text, without a letter, because letters differ from phone to phone. The answer counts per letter are not shown on
  the big screen for this kind.

### Board Question and Answers — Mobile Option Letters (2.6.0)

"Scan first, reveal later" without the code. People join from their dashboard (no scanner, no rear camera) and wait.

1. **Start Question:** the big screen shows the question number and "Get ready on your phone"; the phones show a waiting
   screen and report themselves as ready (with the front camera, after the camera notice). You see **N ready** on the live
   page and the floating bar. No time runs.
2. **Reveal Question:** the big screen shows the question and its answers, every phone shows only the letters (A–B up to
   A–J) in places of its own, and the countdown (or, untimed, no countdown) starts now. Every letter means the answer with the
   same letter on the projector.
3. Choose, confirm; the first confirmed answer is final. People who were not on the waiting screen in time (a late phone) may
   still answer while the question runs: unlike scanning, being ready only tells you who is there.

Revealing twice, or again because the first answer was lost, changes nothing. "Cancel question" returns a waiting question to
"not started".

**Both kinds** support timed and untimed questions, the front camera with consent and adaptive quality, AI proctoring, full
screen and overlay rules, the independent projector window, the floating preview, live monitoring, timer controls, results,
editing, AI-generated questions and Run again, exactly as the other kinds.

## 2. For the trainer

### Create
1. **Assessments → New assessment**, then choose the mode at the top.
2. Choose the **participants** in any combination: all employees, all interns, groups, departments, classes, programmes,
   single people, and people to leave out. The box below shows the final number without duplicates. It also names people
   who are already assigned to another assessment that is open.
3. Set the exam options (duration, pass mark, marks, negative marks, shuffling, going back, phones only,
   when the score is shown) and the monitoring options. At Basic level, full screen is a switch.
4. Add questions by hand, with AI, or from a PDF.
5. **Publish.** The confirmation repeats the final number. The list is fixed at this moment: changing a group later does
   not change a published assessment. Without a start time it starts at once, and you go to the live dashboard.

### Groups & Batches
Open **Groups & Batches** in the menu (administrators and trainers).

- A group has a name, description, trainer, members and the state active, inactive or archived. One person can be in
  several groups, and employees and interns can be mixed.
- Add people by searching and ticking them, with **Import list** (CSV or Excel with an ID, username or e-mail column;
  you see the result before anything is saved), or with **Add to group** on the Employees and Interns pages.
- The import only finds existing accounts. It creates nobody and sends no e-mail.
- Trainers see and manage the groups assigned to them. Administrators manage all groups.
- Archived and inactive groups cannot be chosen for new assessments. Earlier assessments keep their participants.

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

### Security level

| Level | What it adds |
|---|---|
| **Basic** | Records page switches and suspected overlays. People can still use the rest of the website |
| **Advanced** (default) | Assigned people stay in the assessment. Other pages of the website are closed to them, on the server too, until they finish, leave or the assessment ends |
| **Live AI proctoring** (mobile only) | Advanced, with the live front camera and a face check on the phone |

The level is separate from the setting below, which decides what happens after an event.

**Black screen** (on by default, can be switched off): questions, answers and the scanner picture turn black as soon as the
browser reports that the page was hidden, lost focus, became much smaller or left full screen. They come back on return.

**QR format for QR Live** (your choice for each assessment):

| | Single QR per question (default for new assessments) | Multiple QR per question |
|---|---|---|
| Big screen | Question, all options and one large code | Question and one code beside each option |
| Phone | Scan once, then choose a letter and confirm | Scan the code of the answer, then confirm |
| Scanner | Privacy, normal or QR-Only scanner | The same three |
| Photo of the code | Works only while the question is open | Works while the question is open |
| Printed question sheet | Not possible: a code is created when its question starts | Possible |

How an assessment with a single code runs:

1. Start the question as before. The code appears when the question starts and is gone when it ends.
2. The scanner is already open on the phones. As soon as it reads the code, it closes and shows only the letters
   (2 to 10). No question or answer text is on the phone; the people read it on the big screen.
3. The person chooses a letter. It can be changed until **Confirm answer**. Nothing is sent before that.
4. The first confirmed answer is final. The phone waits and opens the scanner by itself for the next question.

- **One fixed code (since 2.4.1).** The code is created when the question starts and stays the same until it ends, for 30 seconds
  or for an hour. Reloading the page, changing the timer and new answers do not change it. The next question has another code.
- The code stops working the moment the question ends. If you reset a question and start it again, it gets a new code and the
  old one stays dead. Questions without a timer have one code from publishing until the assessment ends.
- The server checks sign-in, assignment, running question, deadline and earlier answers at the scan and again at the
  confirmation. Codes of other questions and assessments are refused, and the phone says why.
- **While the question is open, a photo of the code works too**, also for somebody who is not in the room, but only for a person who is
  assigned and signed in, and only once. A short timer is the best protection against passing it on.
- An approved rescan opens the scanner for that question again. If the question has ended, open the **question sheet**: it
  shows a separate code that works only for people whose rescan you approved.
- Drafts and assessments created before this change keep multiple codes.

**How a question is presented** (one code per question only):

| | Standard | Scan first, reveal later |
|---|---|---|
| Big screen at first | Question, options and code together | Only the question number, the code and how many are ready |
| When the time starts | At once | When you press **Reveal Question** |
| After that | People scan and answer until the time ends | The code is gone; question, options and countdown appear |
| Who can answer | Every assigned person who scans in time | Only people who scanned before the reveal |

How "Scan first, reveal later" runs:

1. Press **Open Scanning**. The screen shows the code and *ready / not yet / total*.
2. Each person scans. The phone says "You are ready"; it knows neither the question nor its letters.
3. Press **Reveal Question**. The countdown starts on the server, and the letters appear on the phones that are ready.
4. People who did not scan in time read "Wait for the next question". You can give one person a rescan; then no new scan is
   needed. **Cancel scanning** goes back without using up the question.

- Until the reveal, the server sends the question to nobody, not even to the big screen. Reloading the page, calling the
  API directly or an old code does not change that. The code stops working at the reveal.
- It always runs trainer-paced, because you decide when to reveal.

**Front camera after scanning** (optional, only with "Scan first, reveal later"): the rear camera is switched off after the
scan, and the front camera runs while the person waits and answers. It has the rules of section 6: agreement first, live
picture for you, face count on the phone, no recording.

- A browser can normally use one camera at a time. Changing between them takes a moment and is not a violation.
- If the front camera is refused, missing or used by another app, the phone says so and offers another try. The person can still
  answer, and you see the state. **Allow without a camera** works here too.
- All cameras stop when the assessment ends or the person leaves.
- It cannot show what another phone, another camera app or another person does.

**Scanner for QR Live** (your choice in both formats):

| | Privacy scanner (default for new assessments) | QR-Only scanner | Normal scanner |
|---|---|---|---|
| Camera picture | Never shown, also not while it starts or restarts | Never shown | Shown |
| What the person sees | Black page, green marks where codes are, buttons with the letters | Black page with the recognised codes only, drawn again from their content | Picture of the big screen with buttons |
| Question and answer texts on the phone | None, also not on the confirmation. The server does not send them while the assessment runs | None | With one code per answer: shown before confirming. With one code per question: none |
| Circle to Search, Lens, screenshot | Can only read marks and letters | Can only read codes and letters | Can read the question and answers from the picture |

- The **QR-Only scanner** never shows a camera pixel. A code is drawn only after its content was read and checked; everything
  else stays black, also while loading, after an error and after a restart. A drawn code is a real code: it can be photographed
  from the phone, as from the big screen.

- The privacy scanner **hides the content. It does not detect or block Circle to Search.**
- Only answer codes of this assessment that are in view now, and that the server has checked, get a button. A mark
  disappears about half a second after its code leaves the view.
- Nothing is sent by pointing the phone, however many codes are in view. The person taps a letter and then confirms.
- Hints say what to do: move closer, hold still, more light, or which question number is in view. Zoom, light and the
  automatic camera restart work as before. Camera pictures stay on the phone and are not stored.
- The big screen is unchanged. Drafts and assessments created before this change keep the normal scanner until you choose.

**Full screen (required from Advanced up, both modes).** The person taps **Start in full screen**. If they leave full
screen, the page turns black at once, one page switch is counted, and nothing can be answered until they tap **Resume Full
Screen**. Leaving the page and losing full screen together is one switch, not two. Finishing, an ending by you and the
emergency exit leave full screen automatically and are not counted.

- Websites can use full screen only after a tap. A reload ends it, so the person taps again; that is not counted.
- **iPhones** and some other browsers offer no full screen to websites. Those people are let in, and their history shows a
  note. All other monitoring applies to them.

**Camera-only mode (QR Live, from Advanced up).** As soon as you start the assessment, assigned participants see only the
camera scanner, the answer confirmation and **Emergency exit**. The menu, Back, Home, Dashboard and Sign out are gone.

- It already applies before they touch anything: until they finish or leave, the server answers only for this
  assessment. The list, other assessments, earlier results and all other pages are refused.
- Refreshing, typing another address, reopening the browser or a slow connection leads back to the scanner, without
  showing the menu in between. After each confirmed answer the scanner returns by itself.
- The camera stays on while the scanner is visible. When another app took it, or the phone paused it, it starts again
  by itself; there is also a **Try again** button.
- The warning appears above the camera, and you are alerted. With "Hybrid" or "Automatic" and a limit of 3, the third
  counted switch ends that person's assessment.
- After the last answer, an ending by you or the limit, or an emergency exit, the camera stops and the menu returns.

The phone's own Home, Back and recent-apps buttons stay usable: a website cannot switch them off. Using them is recorded.

**Leaving in an emergency:** participants press **Emergency exit** in the scanner, or **Leave** in a mobile exam, tick a confirmation and can give a reason. A mobile exam is
submitted. In a QR assessment the confirmed answers stay, and you can press **Let them continue** in their details.
You see who left and when, and it is in the audit log.

### Suspected Circle to Search / External Overlay

A page that loses the focus, or becomes much smaller, while it is still visible may be covered by something: a floating
assistant, Circle to Search, a chat bubble, split screen. **It is a suspicion, never an identification.** A call, a
permission question or the notification panel can cause the same signal. These events have their own rules and their own limit:

| Setting | The person | You | At the limit |
|---|---|---|---|
| **Hybrid** (default for new assessments) | Warned, then a final warning | Alerted | You decide |
| **Automatic (strict)** | Warned, then a final warning | Alerted | The attempt ends by itself; confirmed answers are kept |
| **Manual** | Nothing until you act | Alerted | You decide |
| **Review later** | Nothing | Nothing during the assessment | – |
| **Off** | Nothing | Not recorded | – |

- **Limit:** 3 by default. 1 of 3 is a warning, 2 of 3 the final warning, 3 of 3 the limit. The person sees the number on their
  screen, you see it in the list, on the camera card and in the details.
- **The server counts.** Refreshing, signing in again or another phone does not reset the number.
- **One incident counts once**, however many signals it causes. Signals less than 1.5 s apart are one incident. If the page is
  hidden afterwards, it is one page switch and no overlay.
- **Ignore shorter than** (default 1 s): a short interruption is kept in the history and not counted. The content still turns black at
  once. With strict rules the black screen cannot be switched off.
- **False alarm:** mark the event in the person's history; it no longer counts against the limit. If it had already ended the
  attempt, press **Let them continue**. Answers, clock, warnings and history stay as they were.
- Assessments created before 2.4.2 keep "As before": warnings without a limit.

### Joining after "Not now"
- While an assessment runs, the person's Overview and the Assessments page show it with **Join Assessment**, also after
  "Not now" and after a new sign-in. If several run at the same time, each has its own button.
- You see the earlier choice, its reason and time, and when they really joined. A message tells you when it happens.
- Joining late gives nothing back: the clock, questions that have ended, answers and warnings stay as they are. A person who has
  finished, was ended or was disqualified cannot start again unless you allow it.

### Run again
**Run again** offers **Run with Previous Settings**, **Customize and Run Again** and **Cancel**. The second opens all settings,
filled in from that session: type, format, presentation, scanner, timers, participants, start, security, camera and results.
Questions, options, correct answers and explanations are kept; use **Duplicate** to change them. Each run is a separate session
with new codes, timers, attempts and counters, and earlier runs are never changed. There is no limit to the number of runs.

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

Other events have **their own counters** and never add to the page switches: suspected overlay (lost focus or a much
smaller page), several faces, no face, camera covered, camera stopped, blocked page, connection. With "Also count loss of
focus" a lost focus also counts as a switch.

### Live camera (Live AI proctoring)
- The person reads what is filmed, agrees, and checks the picture before **Start exam** works. Without agreement the
  server refuses the start. Press **Allow without a camera** in a person's details if they cannot or do not want to be
  filmed.
- The dashboard shows a card per person: picture, progress, time left, camera and face state, counters and warnings. Pin
  the people you want to keep connected, enlarge one, filter by event or switch to the list.
- The phone counts faces about once a second. Defaults: several faces for 4 s, no face for 10 s, camera off for 10 s. The
  same situation is one event, however long it lasts.
- **The check can be wrong**: poor light, a portrait on the wall, a covered or turned face, or a person far away.
  Look at the picture before you decide. Face events never end an exam and never disqualify. Only a camera that really
  stopped many times can end an exam, and only if you switch that on.
- Mark an event as **reviewed** or **false alarm**. The record and the counts stay; your opinion goes into the report.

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
- Download the **PDF, Excel or CSV report**. It shows original and official marks side by side, the security level, every
  counter, and the timeline with type, time, duration and review. It never contains camera pictures. Each person also has their own PDF.
- **Release results** when you are ready. Correct answers are never sent to participants before that.

## 3. For participants
1. Sign in on your phone before the start, and keep the page open. The exam or the scanner opens by itself. If you
   sign in later, it opens then. A banner on every page also leads back to it.
2. Turn on "Do not disturb" and charge your phone. Press **Start exam**.
3. Answers are saved as you tap. If the connection drops, keep going: answers stay on the phone and are sent when
   you are back online.
4. Refreshing, signing in again or using another phone continues the **same** attempt with the same clock. Only one
   tab or phone can be used at a time.
5. The questions turn black when you leave the page and come back when you return. The Back button keeps you in the
   assessment. If you must stop, press **Leave** (**Emergency exit** in the QR scanner).
   If you chose "Not now", press **Join Assessment** on the Overview while it is still running.
6. Press **Submit**. If the time ends first, your saved answers are submitted for you.

## 4. What the browser can and cannot do

### What happened on the Android phones in 2.3.0, and why

| Seen on a phone | Cause | 2.4.0 |
|---|---|---|
| No warnings at all in QR Live (app switch, home screen, Google Lens) | New QR assessments used "Review later", which never warns | They start with Advanced, hybrid, limit 3 |
| Warnings not visible while scanning | The scanner was in full screen by itself and covered the message | The whole page goes to full screen, and the message is above the scanner |
| Back returned to the dashboard, and monitoring stopped | Monitoring lived inside the scanner page only | It runs above all pages until the assessment ends, and the website is locked |
| Floating window or split screen not noticed | A lost focus was stored without telling anybody, and the page size was not checked | Both are suspected overlays, with a warning, an alert and their own counter |
| Circle to Search or a floating assistant not noticed | No event reaches a website on some phones | The focus is also asked for ten times a second. **On one tested phone this was still not enough**: see below |

### Detectable or not

| Action | Can the website notice it? |
|---|---|
| Another app, another tab, home screen, screen lock, screen-off | **Yes**, reliably: the page becomes hidden. Not which one it was |
| Leaving full screen, reloading, opening another page of this website | **Yes** |
| Split screen | **Usually**, from the much smaller page; suspected only |
| Floating window or chat bubble (ChatGPT, Gemini and others) | **Only if it takes the focus away from the page.** Chrome reports lost focus when its Android window loses input focus, but a window that is open and not touched can stay unnoticed |
| Circle to Search | **Not on the phone tested so far (Android, 2026-12-13):** it read the exam questions and the QR scanner picture, and no event was counted. No official source says that a website is told about it. Use the privacy scanner for QR Live; see section 7 for the mobile exam |
| Gemini overlay | **Not certain.** If it takes the focus, the page turns black and an event is recorded. Test your phone models |
| Screenshot | **No.** Websites are not told about it and cannot prevent it |
| Google Lens or another camera app | **Yes as an app switch** when it opens over the browser. **No** when it runs on a second phone |
| A second device, notes, another person outside the picture | **No** |

**Consequence for the secure mobile exam:** its questions must be readable on the phone, so a website cannot keep them from
Circle to Search. The choices are QR Live with the privacy scanner, or an Android app (section 7).

**Detection is indirect and depends on the phone.** The website never learns that it was Circle to Search. It only notices that the
page lost the focus or became smaller, and some phones report neither. A count of 0 does not prove that nothing was used.

**The black screen hides content after the event, not before.** Circle to Search takes its picture when it opens, so a
question may already be in that picture. The same applies to the first moment of any overlay. The measured delay in desktop
Chrome between the event and the black page was under 1 ms; the time Android needs to send the event is not included and
must be judged on real phones. Touching the screen with three fingers (a screenshot gesture on many phones) also
hides the page, but a screenshot with the buttons cannot be noticed.

Sources: [W3C Page Visibility](https://www.w3.org/TR/page-visibility-2/),
[MDN Page Visibility API](https://developer.mozilla.org/en-US/docs/Web/API/Page_Visibility_API),
[Chromium: page focus follows the Android window focus](https://codereview.chromium.org/2779033004),
[report of an iPad overlay without any event](https://developer.apple.com/forums/thread/824481).

### Not treated as an incident
The on-screen keyboard, zooming, turning the phone, the browser's own permission question, a lost focus shorter than
0.7 s, and a reload of up to 5 s. Two absences less than 1.5 s apart are one incident.

Only a camera request that can really show the permission question is excused (since 2.6.1). Once the camera is allowed,
the scanner's and the front camera's own tries again (for example every 2 s while another app holds the camera) no
longer pause the focus check, so a floating window or a pulled-down panel during such a try is still counted.
The camera's grace period also runs on through these tries: a camera that stays busy is recorded once it has been off
for longer than the grace period.

### Other limits

- **A page switch means only that the exam page was hidden or left.** A browser cannot tell another tab from another
  app, a phone call or a locked screen, and never learns what was opened. An event is not proof of cheating.
- **Closed browsers cannot be opened from outside.** The page must be open and the person signed in. Otherwise the
  assessment opens at their next sign-in.
- **Keeping the screen on** stops automatic dimming only. Anyone can still lock the phone with its button. It needs
  HTTPS and a recent browser (Safari 16.4 or later, Chrome, Edge); battery saver can refuse it. The page shows the state.
- **The camera needs permission.** The first time, the browser asks, and the person must allow it.
- **The Back button** is caught by the page. Home, recent apps and the power button belong to the phone and cannot be
  blocked by a website. Someone can always close the browser; on return they are taken back to the assessment.
- **Full screen** does not switch off the phone's gestures. People can always leave it; that is noticed and counted.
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
| Automatic opening and the assessment lock | `frontend/src/lib/live.jsx`, `backend/app/security.py` (answer 423) |
| Switch, overlay and split-screen detection, heartbeat | `frontend/src/lib/proctor.js` |
| Black screen, full-screen start and resume page | `frontend/src/lib/blackout.js`, `frontend/src/lib/proctor.js` |
| Single QR: codes, big screen, phone | `backend/app/services/question_codes.py`, `frontend/src/components/SingleQrStage.jsx`, `frontend/src/components/SingleAnswer.jsx`, `frontend/src/lib/singleQr.js` |
| Scanner: normal, privacy, QR-Only | `frontend/src/components/LensScanner.jsx`, `frontend/src/lib/scanGuide.js`, `frontend/src/lib/qrPath.js`; `POST /api/assessments/scan/identify` |
| Suspected overlays: rules and limit | `overlay()` in `exam_settings.py`, `_overlay()` in `attempts.py` |
| Scan first, reveal later | `live_start()`, `live_reveal()`, `_note_scan()`, `scan_status()` in `backend/app/routers/assessments.py`; `frontend/src/components/SingleAnswer.jsx` |
| Front camera after scanning | `frontend/src/components/ExamCamera.jsx`, `frontend/src/lib/camera.js` |
| Join Assessment | `frontend/src/components/ActiveAssessments.jsx` |
| Run again with other settings | `frontend/src/pages/RunAgain.jsx`, `run_again()` in `backend/app/routers/sessions.py` |
| Temporary event panel for phone tests | `frontend/src/lib/diagnostics.js` |
| Monitoring of QR assessments above the pages | `frontend/src/lib/qrSession.jsx` |
| Groups, participants | `backend/app/routers/groups.py`, `backend/app/services/audience.py`, `frontend/src/pages/Groups.jsx`, `frontend/src/components/Audience.jsx` |
| Camera, face check, rules for events | `frontend/src/lib/camera.js`, `faceDetect.js`, `faceRules.js` |
| Live video | `frontend/src/lib/rtc.js`, `frontend/src/components/CameraGrid.jsx` |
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
  changes no existing row. 2.4.0 adds `participant_groups`, `group_members` and `assessment_participants`, plus columns for the
  frozen participant list, counters, camera state, event details and review.
- **Retention:** switch events and network details are deleted after `PROCTOR_RETENTION_DAYS` (180; at least 7; 0 keeps them).
  Attempts, answers and results stay.

## 6. Live camera: technology, privacy and capacity

- **Path of the picture:** directly and encrypted from the phone to the trainer's browser (WebRTC). The server only passes
  the connection data and checks each time that the trainer may watch that assessment and that the person is
  being filmed. It never receives the video.
- **Fallback:** if no direct connection works within 12 s, the phone sends a small still picture every 3 s through the
  server. It is passed on in memory and not saved. The card says "Picture every 3 s".
- **Never:** microphone, recording, stored pictures, face recognition, or sending pictures to Gemini or another AI service.
  Face counting runs on the phone with a small model (MediaPipe BlazeFace) that is part of this website.
- **STUN:** free public servers tell each side its own address (`WEBRTC_STUN_URLS`). **TURN** relays video when a network
  blocks direct connections, which is common on mobile data and in company networks. None is configured, because a reliable one costs
  money or needs your own server. The still pictures cover that case. `WEBRTC_TURN_URLS` and `WEBRTC_TURN_SECRET` are ready.
- **How many:** each phone sends its picture once per viewer (at most 3 viewers). A trainer's browser shows at most 9 cameras
  at a time. With "Auto" that is up to 800 kbit/s each for 4 cameras (480p) or 350 kbit/s each for more (360p), so roughly 3 Mbit/s; one
  enlarged picture uses up to 4.5 Mbit/s (about 30 MB per minute on that phone). These are the limits set in the program. **Up to four phones
  at once were tested, in a browser simulation.** Try it with your own class and network first.
- **This setup is not meant for watching 100 cameras at once.** All 100 people can write and be monitored by events and face
  counters, while cameras are shown for the cards on the screen.

### Camera quality (2.4.3)

Choose it above the camera cards. The choice is remembered in that browser.

| Choice | Cards | Enlarged picture |
|---|---|---|
| Auto (default) | 480p for up to 4 cameras, 360p for more | Up to Full HD, 30 pictures per second |
| Data Saver: 360p | 360p | 360p |
| Standard: 480p | 480p | 480p |
| HD: 720p | 720p for 1 or 2 cameras, otherwise 480p | 720p |
| Full HD: 1080p | As HD: Full HD on a small card would only cost battery and data | Up to 1080p |

- The phone films in 480 lines. Only while you enlarge somebody does that one phone switch its camera to HD or Full HD. A few seconds
  after you close the picture it films small again. The connection stays the same; the other cards use 360p meanwhile.
- **The numbers on a picture are measured in your browser** (size, pictures per second, connection). "HD" and "Full HD" appear only when
  that many lines really arrive. If less arrives than was requested, the enlarged view says so.
- The phone checks every 3 seconds what its processor and connection can keep up with. It sends a lower step after about 6 seconds of
  trouble and tries a higher one after about 15 good seconds (later each time it fails). Data saver, 2G/3G, a battery under 20 %
  without a charger and 2 to 4 GB of memory limit the highest step, where the browser tells it (iPhones tell little).
- Continuous focus, exposure and white balance are requested when the camera offers them. The picture is never stretched or enlarged.
- A web page gets the video picture of the browser, not the photo quality of the phone's own camera app. What a certain phone
  delivers can only be seen on that phone.
- **Still pictures:** the page tries live video again after 30 s, then less often.

### Scanning from the back row (2.4.3)

- The scanner asks for Full HD and reads the whole picture and, in between, parts of it in full camera resolution. If nothing is found for
  2.5 s and the camera offers it, it films in up to 4K for at most 20 s at a time. Phones with less than 4 GB stay at Full HD.
- With one QR code per question and a camera with its own zoom, the scanner tries 2× and 3× by itself after 4 s. Zooming by hand stops that.
- On slow phones it looks less often, so that the page stays usable.
- All of this happens on the phone, in the Normal, Privacy and QR-Only scanner alike. No rear-camera picture is sent anywhere.

**If you need more**, the usual way is a media server (SFU) such as mediasoup, Janus or LiveKit (open source): every phone
sends one stream to the server, which passes the needed quality to each trainer. It needs an always-on server with a public
address and enough bandwidth (100 phones at 350 kbit/s are about 35 Mbit/s in), which the free hosting does not
offer. Login, rights, events and the grid would stay as they are; only `rtc.js` and the connection messages change.

## 7. When a website is not enough (not built, for your decision)

| Option | What it can do in addition | What it needs |
|---|---|---|
| **Android app** showing the same website | `FLAG_SECURE` blocks screenshots and screen recording of the app's window; `setHideOverlayWindows` (Android 12 and later) hides other apps' floating windows; the app learns when it loses the window focus or enters split screen | A new app, signing, distribution and updates. A one-time fee for the Play Store, or installing the file by hand |
| **Managed phones in kiosk mode** (device owner, lock task mode) | Only the exam app can be used: no Home, no other apps, no notifications | Phones that belong to the organisation and a device management tool. Private phones cannot be forced |
| **iPhone** | Guided Access set by hand on the phone, or Apple's assessment mode in an app that Apple has approved | Supervised devices or an approved app |
| **Laptop room with Safe Exam Browser** (open source) | Locks the computer during the exam | Computers with the program installed |

A separate **test app** exists outside this project (`qr-intelliscan-android-prototype`). It shows a sample page, not this
website. In an Android 16 emulator, screenshots, screen recordings and the recent-apps preview of its window were black in
Prevention Mode. Circle to Search is not available in the emulator and is still to be tested on a phone.

Whether `FLAG_SECURE` also stops Circle to Search on a certain phone must be tested on that phone. A second phone
photographing the screen defeats every option. References:
[FLAG_SECURE](https://developer.android.com/security/fraud-prevention/activities),
[lock task mode](https://developer.android.com/work/dpc/dedicated-devices/lock-task-mode).

## Projector window and floating preview (2.4.2)

For QR assessments. The projector shows only the exam; the trainer uses the rest of the application privately.

1. Connect the projector and choose **Extend**, not mirror (Windows: Win + P; Mac: System Settings, Displays).
2. Open the assessment's live page and press **Open Projector View**. If the browser blocks the window, allow pop-ups.
3. Drag the new window to the projector and press **F** or **Fullscreen Projector**.
4. Go to any other page. The running assessment stays in a corner as a small live window.

**What the projector shows:** title, question number, QR codes, released question and answers, countdown, general status.
It never receives names, counts, results, cameras, warnings or trainer controls. With "scan first, reveal later" it shows
only the number and the code until the reveal. The correct answer appears only after **Show answer on the projector**;
**Reveal answer** stays on the trainer's page.

**The small window** (240 × 135 plus a title bar; 168 wide on a phone): drag it to a corner, drag its inner corner to
resize it, **Hide Preview**, **Restore Preview**, or click it (**Expand Assessment**) for all controls. **Minimize
Assessment** on the live page returns to the page before. Size and corner are remembered in the browser. It disappears
when the assessment ends.

**Live Monitoring** shows the running question too: number, text, countdown, how many have answered, −15 s / +15 s / +1 min,
End question, Reveal Question and the next question. A mobile exam shows the progress of all answers instead, because there
everybody has their own time.

**The assessment runs on the server.** Closing the projector, refreshing, hiding the preview, losing the connection or
signing in on another device changes nothing: question, code and deadline stay. **Reopen Projector** shows the present
state. Only **End Assessment** (or the normal end) ends it. An offline projector keeps the last picture and the correct
countdown, says "Reconnecting" and catches up by itself.

**Access:** the projector window has its own key for one assessment, read-only and valid for 12 hours at most. It stops
working when the person who opened it is deactivated, changes the password or loses the right to manage the assessment.
After the end only the title is left.

**Limits:** a mobile exam has no projector view, because its questions are on the phones. The projector window must be on
a device that is on and connected; the computer must not sleep. On an iPhone there is no real full screen.

## 8. Manual test on real devices (not yet performed)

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

### Additional checks for 2.4.0 (not yet performed on real phones)

Test with **Android Chrome, Samsung Internet and iPhone Safari**. Fill in the result for every phone model, because the
answer can differ. For each row note: black screen yes/no, event on the dashboard yes/no, warning yes/no.

| # | Action | Expected | Result |
|---|---|---|---|
| 16 | QR Live: press Home, open another app, return | Black, 1 switch, warning, trainer alerted | |
| 17 | QR Live: open Google Lens or the camera app, return | The same | |
| 18 | QR Live: press Back several times; open the dashboard address | Stays in or returns to the scanner; the menu never appears | |
| 19 | Secure exam: press Back, reload, lock and unlock | Stays in the exam; answers, clock and counts kept | |
| 20 | **Circle to Search** (hold the Home button or the bar) | Unknown: note what happens. A question may be visible in the search | |
| 21 | **Gemini or ChatGPT as a floating window or bubble**, then type into it | Unknown: expected only when the window takes the focus | |
| 22 | The same window open but not touched for 20 s | Probably nothing: note it | |
| 23 | Split screen with another app | Black with "Continue at this size", 1 suspected overlay | |
| 24 | Screenshot with the buttons; with three fingers | Buttons: nothing is recorded. Three fingers: briefly black | |
| 25 | Pull down the notification shade for 2 s | Note it: some phones report a lost focus | |
| 26 | Open the keyboard in "Leave → Reason"; turn the phone | No event | |
| 27 | Incoming call: reject it; answer it | Note how each is recorded | |
| 28 | Do not touch the phone longer than the screen timeout | Screen stays on if the badge says so | |
| 29 | Change from Wi-Fi to mobile data during the exam | "Offline", then everything is saved; no switch | |
| 30 | Press Emergency exit (QR) or Leave (exam) and confirm | Website open again, camera light off, trainer sees it | |
| 31 | Live AI proctoring: refuse the camera, then allow it in the site settings | Clear help text; Start works afterwards | |
| 32 | Second person looks into the picture for 6 s | Warning "Multiple faces detected", 1 event | |
| 33 | Turn away for 15 s; cover the camera for 10 s | 1 event each; ends on return | |
| 34 | Video call or another camera app during the exam | "Camera stopped"; comes back by itself | |
| 35 | Trainer and phone in the same Wi-Fi, then phone on mobile data | Live video, or "Picture every 3 s" | |
| 36 | Submit; end one person; end the assessment | Camera light goes off each time | |
| 37 | Battery and heat after 30 minutes with the camera | Note the battery percentage used | |
| 38 | QR Live: open the phone's camera app while scanning, close it, return | Camera picture comes back by itself, 1 switch | |
| 39 | QR Live: close the browser completely and open the website again | Scanner opens without the menu; a new tap may be needed for full screen | |
| 40 | QR Live: reach the limit of 3 | Assessment ends, camera light off, menu back, trainer alerted | |

### Privacy scanner, full screen and event panel (not yet performed on real phones)

**The event panel** is only in builds made with `VITE_DIAGNOSTICS=true npx vite build`. It shows a button **Events** at the bottom left
and lists what the browser reports: visibility, focus, full screen, page size, camera and the black screen. It keeps the list
on the phone, sends nothing and contains no question texts. **Build without this flag before any deployment.**

1. Open an assessment, tap **Events**, then **Mark: Circle to Search**.
2. Close the list, start Circle to Search, wait 5 seconds and go back.
3. Open the list and press **Copy report**. Lines after the mark are what the browser noticed. No lines means it noticed
   nothing, and then no website can react on this phone.

| # | Action | Expected | Result |
|---|---|---|---|
| 41 | QR Live, privacy scanner: Circle to Search | Only marks and letters can be read | |
| 42 | The same with a screenshot and with the recent-apps view | Only marks and letters | |
| 43 | Point at the big screen from the back row; use zoom and light | Letters appear; the hints help | |
| 44 | Turn the phone away from the screen | Marks and letters disappear | |
| 45 | Keep 4 codes in view for 10 s without tapping | Nothing is sent | |
| 46 | Open the camera app, return | Black page without a camera picture, then marks again | |
| 47 | Leave full screen with the back gesture, in both modes | Black, "Resume Full Screen", 1 switch | |
| 48 | iPhone Safari, both modes | Let in without full screen; note in the person's history | |
| 49 | Finish the assessment | Full screen ends by itself | |
| 50 | Secure mobile exam: Circle to Search with the event panel | Unknown: note the report. Questions can be read | |

### Single QR per question (not yet performed on real phones)

| # | Action | Expected | Result |
|---|---|---|---|
| 51 | Scan the question's code from the first and the last row | Letters appear by themselves; note the largest distance | |
| 52 | The same with a dim projector, from the side and with lights on | Letters, or a hint that helps | |
| 53 | Choose a letter, change it, confirm | One answer, then the waiting screen | |
| 54 | Trainer starts the next question | Scanner opens by itself, without a touch | |
| 55 | Photograph the code, scan the photo after the question has ended | Refused: time is up | |
| 56 | Circle to Search while the letters are shown | Only letters can be read | |
| 57 | Switch off the network, confirm, switch it on, confirm again | "Not sent yet", the letter stays, one answer | |
| 58 | 10 or more phones scan at the same time | Everybody gets the letters; the response count is right | |

### Additional checks for 2.4.2 (not yet performed on real phones)

The automatic tests used Chrome on a computer with simulated cameras. These rows need real phones.

| # | Action | Expected | Result |
|---|---|---|---|
| 59 | Circle to Search in a mobile exam and in QR Live, strict, limit 3 | Device-dependent: black and 1 of 3, or nothing. Note the phone | |
| 60 | Floating assistant: open it, type, close it, three times | 1, 2, 3 of 3 only on phones that report it; the third ends the attempt | |
| 61 | Notification panel under 1 s, volume panel, keyboard, turning the phone | Not counted. If counted, raise "Ignore shorter than" | |
| 62 | Incoming call | Note whether it counts; mark it as a false alarm, then "Let them continue" | |
| 63 | "Not now", then Join Assessment on the Overview | Opens; trainer sees the reason and both times | |
| 64 | QR-Only scanner from the first and the last row | Only codes on black; note how steady they are | |
| 65 | QR-Only: lock and unlock the phone, open the camera app and return | No camera picture at any moment | |
| 66 | Scan first: 10 or more phones | Ready count is right; letters appear on all ready phones at the reveal | |
| 67 | Front camera after scanning: rear to front and back over 3 questions | Changes by itself, no violation; note how long it takes | |
| 68 | Refuse the front camera; have it used by another app | Clear message and another try; answering still works | |
| 69 | An inexpensive Android phone: QR-Only, then front camera for 20 minutes | Scanning stays usable; note heat and battery | |
| 70 | Extended display with a real projector: move the window, press F | Only the exam on the projector, at full size | |
| 71 | Use Dashboard, cameras, results and Employees on the laptop for 10 minutes | Projector never changes to another page; preview stays in the corner | |
| 72 | Scan the projected code from the first and the last row, all layouts | Codes are read; note distance and projector brightness | |
| 73 | Close the laptop's projector window in the middle of a question, then Reopen Projector | Same question, same code, time has continued | |
| 74 | Switch off the laptop's Wi-Fi for 30 seconds | "Reconnecting", then the present question | |
| 75 | Control the assessment from a second computer or a tablet | Projector and preview follow within about a second | |

### Additional checks for 2.4.3 (not yet performed on real phones)

| # | Action | Expected | Result |
|---|---|---|---|
| 76 | Enlarge the camera of a strong phone (for example Galaxy S25 Ultra), then close it | Note the size and pictures per second shown; small again after closing | |
| 77 | The same with an inexpensive Android phone and an iPhone | Runs without stopping; note the size | |
| 78 | Keep one phone enlarged for 10 minutes | Note heat and battery; the quality may go down by itself | |
| 79 | Walk out of the Wi-Fi range with an enlarged camera and come back | Lower quality or still pictures, then better again | |
| 80 | Scan one projected code from the last row with each scanner, without touching the zoom | Is read; note distance, code size and seconds | |
| 81 | The same with an inexpensive phone | Is read or asks to come closer; the page stays usable | |
