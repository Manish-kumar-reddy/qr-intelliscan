"""Help content: FAQs, role guides, troubleshooting steps and plain-language explanations of the app's real error
codes. Every article describes behaviour that exists in this code base (attendance windows, geofence, first answer
final, booking rules, temporary passwords...). The help pages, the sign-in page and the AI assistant all use it; when
Gemini is unavailable the assistant answers from these articles alone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ALL = ("admin", "employee", "trainer", "student", "tech_support")
STAFF = ("admin", "tech_support")


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    module: str
    kind: str                      # faq | guide | troubleshooting
    roles: tuple[str, ...]
    summary: str
    steps: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    public: bool = False           # shown on the sign-in page (no account needed)
    category: str = "general"      # ticket category suggested when this article does not solve the problem


A = Article
ARTICLES: list[Article] = [
    # ------------------------------------------------------------------ login & account
    A("login-forgot", "I forgot my password", "login", "faq", ALL,
      "Passwords are never sent by e-mail and cannot be recovered. An administrator issues a new temporary password, "
      "which you change at your first sign-in.",
      ("On the sign-in page choose Need help signing in? → Request account help and describe the problem. Do NOT "
       "type any password in the request.",
       "An administrator resets your password (Settings → Users → Reset password) or, for onboarded people, issues a "
       "new temporary password, and gives it to you in person or by your usual company channel.",
       "Sign in with it. You will be asked to choose a new password straight away.",
       "Your new password needs 8+ characters with letters and numbers, and must not contain your username."),
      ("forgot", "password", "reset", "locked", "cannot sign in", "can't log in", "login"), True, "account"),
    A("login-temp-expired", "My temporary password has expired", "login", "troubleshooting", ALL,
      "Temporary passwords from onboarding expire. The sign-in page then says the temporary password has expired.",
      ("Ask an administrator to issue a new temporary password (Collect & share → approved person → Issue new "
       "temporary password, or Settings → Users → Reset password).",
       "Sign in with the new one and change it immediately."),
      ("temporary", "expired", "temp password", "first login"), True, "account"),
    A("login-too-many", "Too many failed sign-in attempts", "login", "troubleshooting", ALL,
      "After 8 failed attempts for the same username from the same network, sign-in is paused for about 10 minutes.",
      ("Wait 10 minutes, then try again carefully (check Caps Lock and the username).",
       "If you still cannot sign in, use Request account help on the sign-in page."),
      ("too many", "attempts", "429", "blocked"), True, "account"),
    A("login-session", "I was signed out / 'Your session has expired'", "login", "faq", ALL,
      "Sessions last 12 hours. Changing your password, or an administrator resetting it, signs you out on every device.",
      ("Sign in again.", "If it happens repeatedly within minutes, raise a ticket with the time it happened."),
      ("session", "expired", "signed out", "logged out", "401"), True, "account"),
    A("login-deactivated", "'Account not found or deactivated'", "login", "troubleshooting", ALL,
      "Your account was deactivated by an administrator, or the username is wrong.",
      ("Check the username (it is not your e-mail unless your administrator set it that way).",
       "Use Request account help on the sign-in page so an administrator can check your account."),
      ("deactivated", "not found", "disabled account"), True, "account"),
    A("account-change-password", "How do I change my password?", "accounts", "guide", ALL,
      "Open Account in the sidebar → Change password. Other devices are signed out.",
      ("Open Account.", "Enter your current password and the new one twice.", "Sign in again on other devices."),
      ("change password", "account", "security")),
    # ------------------------------------------------------------------ attendance & GPS
    A("att-how", "How attendance works", "attendance", "guide", ("employee", "admin"),
      "Employees check in three times a day by scanning their OWN ID QR inside a time window, at the office.",
      ("Default windows (IST): Morning 10:00–10:30, Afternoon 14:00–14:30, Evening 17:30–18:00 on working days "
       "(administrators can change them in Settings → Attendance).",
       "Open Attendance → Scan, allow location access, and scan the QR on your own ID card (My ID Card).",
       "The server checks the time window, the working day, your GPS accuracy and that you are inside the office "
       "geofence.",
       "All three windows = full day, one or two = partial, none = absent."),
      ("attendance", "check in", "window", "full day", "partial", "absent")),
    A("att-outside-window", "'Outside the attendance window'", "attendance", "troubleshooting", ("employee", "admin"),
      "Check-ins are accepted only during the configured windows, measured on the server clock (IST).",
      ("Check the window times shown on the Attendance page.",
       "If you were inside the window but were rejected, note the exact time and raise an Attendance ticket - an "
       "administrator can review it. Attendance is never changed automatically."),
      ("outside window", "too early", "too late", "window closed"), category="attendance"),
    A("att-gps", "Location / GPS problems", "gps", "troubleshooting", ("employee", "admin"),
      "Attendance needs your phone's location. Low accuracy or being outside the office geofence is rejected.",
      ("Allow location for the site (iPhone: Settings → Safari → Location → Allow; Android Chrome: lock icon → "
       "Permissions → Location).",
       "Turn on precise location / high accuracy and Wi-Fi (it improves accuracy indoors).",
       "'GPS accuracy is too low': move near a window or outside the building entrance and wait 10–20 s, then scan "
       "again (default limit ±150 m).",
       "'Outside the office area': you must be within the office geofence. If you are at the office, raise a ticket "
       "- an administrator can check the office location settings.",
       "Location only works on HTTPS or on the same computer; over plain http on Wi-Fi, ask IT for the HTTPS link."),
      ("gps", "location", "accuracy", "geofence", "outside office", "permission"), category="attendance"),
    A("att-not-your-qr", "'This QR code belongs to another employee'", "attendance", "troubleshooting",
      ("employee", "admin"),
      "You can only check in with your own ID QR. Another person's card is always refused.",
      ("Open My ID Card and scan that QR (or your printed card).",),
      ("another employee", "not my qr", "someone else"), category="attendance"),
    A("att-duplicate", "'Already checked in for this window'", "attendance", "faq", ("employee", "admin"),
      "Each window is recorded once. A second scan is rejected and nothing changes - your first check-in counts.",
      (), ("already checked in", "duplicate", "twice")),
    A("att-correction", "I need an attendance correction", "attendance", "faq", ("employee", "admin"),
      "Attendance records are only changed by an administrator after review, never automatically.",
      ("Raise a ticket with category Attendance correction, the date and the window.",),
      ("correction", "wrong attendance", "missed", "mark me present"), category="attendance"),
    # ------------------------------------------------------------------ QR scanning
    A("qr-scan", "QR code will not scan", "qr", "troubleshooting", ALL,
      "The scanner reads only the square in the middle of the camera view, and only when exactly one QR is inside.",
      ("Allow camera access when the browser asks (or in the browser's site settings).",
       "Hold the phone steady 20–40 cm away so the code fills the square; avoid glare from projectors or screens.",
       "If the box turns red and says 'Aim at one QR code', move closer so only one code is inside.",
       "No camera? Use Upload image on the Scan page (photos with more than one code are refused).",
       "The camera needs HTTPS when the app is opened from another device."),
      ("scan", "camera", "qr", "not scanning", "red box", "blurry")),
    # ------------------------------------------------------------------ assessments & timers
    A("as-first-final", "Can I change my answer?", "assessments", "faq", ("student", "trainer", "admin"),
      "No. The first answer you submit for a question is final - a second scan is rejected as a duplicate.",
      (), ("change answer", "wrong option", "first answer", "duplicate answer")),
    A("as-time-up", "'Time is up' / 'not started' when answering", "timers", "troubleshooting",
      ("student", "trainer", "admin"),
      "Timers run on the server. Answers after 00:00 are rejected (time_up) and answers before the question opens are "
      "rejected (not_started). Refreshing the page cannot extend a timer.",
      ("Watch the countdown on your Assessment page; scan as soon as the question opens.",
       "If your phone shows a different time from the projector, refresh once - devices correct their clock offset "
       "automatically.",
       "If you believe you answered in time, raise an Assessment ticket - your trainer reviews it."),
      ("time up", "timer", "countdown", "not started", "expired question", "late"), category="assessment"),
    A("as-results", "When will I see my results?", "assessments", "faq", ("student",),
      "Correct answers and scores stay hidden until your trainer releases results.",
      (), ("results", "score", "marks", "grade")),
    A("as-marks-dispute", "I think my marks are wrong", "assessments", "faq", ("student",),
      "Marks are never changed automatically. Your trainer reviews disputes.",
      ("Raise a ticket with category Assessment, the assessment name and the question number.",),
      ("marks", "wrong marks", "dispute", "re-evaluate"), category="assessment"),
    A("as-trainer-create", "Creating and running an assessment", "assessments", "guide", ("trainer", "admin"),
      "Create manually, with AI distractors (Mode A) or a full AI assessment (Mode B); always review before publishing.",
      ("Assessments → New. Add questions and options or use Mode A / Mode B.",
       "Choose Delivery: Timed automatic (default), Timed trainer-starts-each-question (Run live), or Self-paced.",
       "Publish. Present QR shows each option as its own QR code; Run live has Start Question / Next question.",
       "Watch live results, then Release results to students."),
      ("create assessment", "mode a", "mode b", "publish", "run live", "present")),
    # ------------------------------------------------------------------ meeting rooms
    A("room-booked", "'Already booked' when booking a room", "rooms", "troubleshooting", ("trainer", "admin"),
      "Two confirmed bookings can never overlap. The message shows the clashing time and who booked it.",
      ("Use the Next free slot or an alternative room offered in the dialog.",
       "Bookings may start exactly when another ends (back-to-back is allowed).",
       "Bookings must start in the future and last 10 minutes to 12 hours, within the room's capacity.",
       "If the room looks free but is refused, raise a Meeting room ticket with the room and time."),
      ("booking", "booked", "overlap", "room", "conflict", "meeting"), category="booking"),
    A("room-who", "Who can book rooms?", "rooms", "faq", ALL,
      "Administrators and trainers book rooms. Trainers can change or cancel only their own bookings. Employees and "
      "students can view availability.", (), ("who can book", "book room", "meeting room")),
    # ------------------------------------------------------------------ onboarding, Google, ID cards
    A("onb-collect", "Collecting new employees' or students' details", "onboarding", "guide", ("admin",),
      "Employees → Bulk import & onboarding → Collect & share. Share a link/QR, a Google Form or a template; "
      "approve each submission to create the account.",
      ("Create a form, choose which fields are required, share the link or QR.",
       "Review submissions (duplicates are flagged), then approve; temporary passwords are shown once.",
       "Download QR codes and ID cards for the approved people."),
      ("onboarding", "collect", "share", "form", "submission", "approve")),
    A("onb-google", "Google Sheets / Google Forms import fails", "google", "troubleshooting", ("admin", "tech_support"),
      "The app reads sheets with a read-only service account. The sheet never needs to be public.",
      ("'Not connected': save the service-account key as ~/.config/qr-intelliscan/service-account.json and restart.",
       "'No access': share the sheet with the service-account e-mail as Viewer.",
       "'API is not enabled': enable the Google Sheets API for the project (link in the message), wait a minute.",
       "Temporary Google errors are retried automatically (3 attempts). If it still fails, CSV/Excel upload always "
       "works: File → Download in Google Sheets.",
       "See docs/GOOGLE_SETUP.md."),
      ("google", "sheets", "forms", "service account", "no access", "import"), category="technical"),
    A("idcard", "ID card questions", "id_cards", "faq", ("employee", "admin"),
      "Your ID card is under My ID Card (Download PNG / Print). Its QR is permanent - a new photo does not change it.",
      ("To change the photo: My ID Card → Profile photo → send a new one for approval.",
       "The website on the card comes from the Company page; placeholder addresses are not printed."),
      ("id card", "photo", "print card", "badge")),
    A("onb-photo", "Photo upload problems", "onboarding", "troubleshooting", ALL,
      "Photos must be JPG, PNG or WebP, at most 5 MB and at least 96×96 px.",
      ("Use Choose photo instead of Take photo if the camera does not open.",
       "Very large camera photos may exceed 5 MB - take it at a lower resolution or crop and save it first."),
      ("photo", "upload", "image", "too large", "5 mb")),
    # ------------------------------------------------------------------ general errors
    A("err-server", "'The server encountered an error' / 500", "backend", "troubleshooting", ALL,
      "Something failed on the server. It is recorded automatically with a reference (request id) and the technical "
      "team is alerted when it repeats.",
      ("Try again once - temporary failures often clear.",
       "If it happens again, raise a ticket; the diagnostic reference is attached automatically.",
       "Do not repeat payments-like actions (submitting answers, bookings) many times: duplicates are blocked anyway."),
      ("server error", "500", "something went wrong", "error"), category="technical"),
    A("err-network", "'Cannot reach the server'", "backend", "troubleshooting", ALL,
      "The browser could not contact QR IntelliScan.",
      ("Check your Wi-Fi or mobile data.",
       "On the office Wi-Fi, make sure you use the address your administrator gave you.",
       "The app retries page loads automatically a couple of times; if it still fails, the server may be down - "
       "administrators are alerted by the monitor."),
      ("cannot reach", "offline", "network", "no internet", "timeout", "502", "503", "504"), True, "technical"),
    A("help-tickets", "How support tickets work", "help", "guide", ALL,
      "Raise a ticket from Help & Support. It is routed to the right person; you can reply, add screenshots, confirm "
      "the fix or reopen it.",
      ("Statuses: Open → Assigned → In progress → (Waiting for you) → Resolved → Closed. Reopen if it comes back.",
       "Never include passwords in a ticket. Screenshots are private to you and support staff.",
       "Rate the support when your ticket is resolved."),
      ("ticket", "support", "complaint", "status")),
    # ------------------------------------------------------------------ admin / tech support
    A("tech-health", "System health statuses", "monitoring", "guide", STAFF,
      "Operational, Degraded, Unavailable, Not configured or Unknown - each from a real check.",
      ("Run diagnostics re-checks everything now (including one Gemini request).",
       "Unavailable components open an incident automatically; recovery is recorded when they return.",
       "Download the developer report for an incident to give developers sanitized details."),
      ("health", "monitoring", "status", "diagnostics", "incident")),
    A("tech-monitor", "Independent monitor and restarts", "monitoring", "guide", STAFF,
      "A separate process checks the API and can restart it through launchd, with limits and cooldowns.",
      ("Status: cd backend && .venv/bin/python -m monitor status",
       "Start: .venv/bin/python -m monitor start (or install the launchd agents: python -m monitor install).",
       "It cannot help if the whole computer is off or offline - use an external uptime check for that."),
      ("monitor", "restart", "launchd", "outage", "down")),
]

ERROR_CODES = {
    "not_your_qr": ("attendance", "You scanned someone else's ID QR. Only your own card can mark your attendance."),
    "invalid_qr": ("qr", "That QR is not an employee ID. Scan the QR on your own ID card."),
    "non_working_day": ("attendance", "Today is not a working day in the attendance settings."),
    "outside_window": ("attendance", "It is outside the attendance time window (server time, IST)."),
    "duplicate": ("attendance", "This was already recorded - the first submission counts and nothing changed."),
    "location_required": ("gps", "Your location was not shared. Allow location access and try again."),
    "invalid_location": ("gps", "The phone sent an invalid location. Turn location off and on and retry."),
    "low_accuracy": ("gps", "Your GPS reading is not precise enough. Move near a window or outside and wait a moment."),
    "outside_geofence": ("gps", "Your location is outside the office area."),
    "no_office": ("attendance", "No office location is configured yet. An administrator must add one."),
    "time_up": ("timers", "The question's timer reached 00:00, so the answer was not accepted."),
    "not_started": ("timers", "That question has not opened yet."),
    "temporary_password_expired": ("login", "Your temporary password has expired. Ask an administrator for a new one."),
    "password_change_required": ("login", "Choose a new password before continuing."),
    "weak_password": ("accounts", "The password is too weak: use 8+ characters with letters and numbers."),
    "BOOKING_OVERLAP": ("rooms", "Another confirmed booking already uses that time."),
}

CATEGORIES = {
    "account": "Account & login", "attendance": "Attendance correction", "employee_details": "Employee details",
    "assessment": "Assessment", "booking": "Meeting room booking", "technical": "Technical problem / bug",
    "integration": "Google / AI integration", "general": "General question", "feature": "Feature request",
}
MODULE_LABELS = {
    "login": "Login & password", "accounts": "Account", "attendance": "Attendance", "gps": "GPS verification",
    "qr": "QR scanning", "assessments": "Assessments", "timers": "Timers", "rooms": "Meeting rooms",
    "onboarding": "Employee onboarding", "employees": "Employee records", "google": "Google Sheets / Forms",
    "id_cards": "ID cards", "ai": "AI features", "help": "Help & Support", "backend": "Server", "frontend": "App screens",
    "database": "Database", "storage": "File storage", "monitoring": "Monitoring", "general": "General",
}


def for_role(role: str | None, *, public_only: bool = False) -> list[Article]:
    return [a for a in ARTICLES if (a.public if public_only else (role in a.roles))]


def article_out(a: Article) -> dict:
    return {"id": a.id, "title": a.title, "module": a.module, "module_label": MODULE_LABELS.get(a.module, a.module),
            "kind": a.kind, "summary": a.summary, "steps": list(a.steps), "keywords": list(a.keywords),
            "category": a.category}


_WORD = re.compile(r"[a-z0-9]+")
STOP = {"the", "a", "an", "is", "i", "my", "me", "it", "to", "and", "or", "of", "in", "on", "for", "not", "can",
        "cant", "t", "do", "does", "with", "when", "what", "how", "why", "this", "that", "be", "was", "are", "you"}


def _tokens(s: str) -> set[str]:
    return {w for w in _WORD.findall(s.lower()) if w not in STOP and len(w) > 1}


@dataclass
class Doc:
    title: str
    text: str
    source: str
    article: Article | None = None
    tokens: set = field(default_factory=set)


@lru_cache
def _readme_docs() -> tuple[Doc, ...]:
    """README sections as extra context for staff questions (setup, configuration, monitoring)."""
    p = Path(__file__).resolve().parents[3] / "README.md"
    try:
        md = p.read_text(encoding="utf-8")
    except OSError:
        return ()
    out = []
    for block in re.split(r"\n(?=#{2,4} )", md):
        lines = block.strip().splitlines()
        if not lines or not lines[0].startswith("#"):
            continue
        title = lines[0].lstrip("# ").strip()
        body = "\n".join(lines[1:]).strip()[:2500]
        if body:
            out.append(Doc(title, body, "README.md", None, _tokens(title + " " + body)))
    return tuple(out)


def search(query: str, role: str | None, *, limit: int = 4, include_readme: bool | None = None) -> list[Doc]:
    """Keyword retrieval (no AI): articles score on keywords and title first."""
    q = _tokens(query)
    phrase = query.lower()
    scored = []
    for a in for_role(role) if role else for_role(None, public_only=True):
        score = 0.0
        for kw in a.keywords:
            if kw in phrase:
                score += 4 if " " in kw else 3
        score += 2 * len(q & _tokens(a.title)) + len(q & _tokens(a.summary + " " + " ".join(a.steps))) * 0.5
        if score:
            scored.append((score, Doc(a.title, a.summary + "\n" + "\n".join(f"- {s}" for s in a.steps), "guide", a)))
    if include_readme if include_readme is not None else role in ("admin", "tech_support", "trainer"):
        for d in _readme_docs():
            score = len(q & d.tokens) * 0.4 + 2 * len(q & _tokens(d.title))
            if score >= 2:
                scored.append((score * 0.8, d))
    scored.sort(key=lambda x: -x[0])
    return [d for _, d in scored[:limit]]


def detect_codes(text: str) -> list[tuple[str, str, str]]:
    """Error codes mentioned in a complaint (e.g. 'outside_geofence', 'time up') -> (code, module, meaning)."""
    low = text.lower().replace(" ", "_")
    return [(c, m, msg) for c, (m, msg) in ERROR_CODES.items() if c.lower() in low]
