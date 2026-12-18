"""Exam and monitoring settings of an assessment (stored in assessments.exam_settings).

A NULL value means the assessment was created before these settings existed: it behaves exactly as before and is not
monitored. Everything here is enforced on the server; the browser only displays it.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

SECURITY_MODES = ("off", "automatic", "manual", "review", "hybrid")


LEVELS = ("basic", "advanced", "proctored")


class SecurityIn(BaseModel):
    # What is switched on. basic: page switches.  advanced: + stays inside the assessment (navigation lock).
    # proctored: + live front camera and face count (mobile exams only). Independent of `mode`, which decides what
    # happens when something is noticed. Stored settings without a level (2.3.0) are "basic", as they behaved.
    level: Literal["basic", "advanced", "proctored"] = "basic"
    # automatic: warn, then end the attempt at the limit.   hybrid: the same, plus trainer alerts.
    # manual: alert the trainer, who decides.                review: record only.           off: no monitoring.
    mode: Literal["off", "automatic", "manual", "review", "hybrid"] = "hybrid"
    limit: int | None = Field(3, ge=1, le=50, description="Counted page switches allowed; null = monitoring only")
    count_focus_loss: bool = False
    # Suspected Circle to Search / external overlay: own rules, because a browser can only suspect it (the page lost the
    # focus or shrank while it stayed visible). None = stored before 2.4.2: warns and alerts like `mode`, never ends.
    # automatic (strict): warning, final warning, then the attempt ends.   hybrid: the same warnings, the trainer decides.
    # manual: only the trainer is told.   review: recorded only.   off: not recorded.
    overlay_mode: Literal["off", "automatic", "manual", "review", "hybrid"] | None = None
    overlay_limit: int | None = Field(None, ge=1, le=50, description="Suspected overlays allowed; null = no limit")
    overlay_grace_s: int = Field(0, ge=0, le=10, description="Shorter interruptions are not counted (a notification)")
    # Black screen: the page covers questions, answers and QR codes itself the moment it notices an interruption.
    # It can only react to what the browser reports; a screenshot or an overlay that is never reported is not stopped.
    blackout: bool = False


class CameraIn(BaseModel):
    """Live camera rules. Face counting runs on the phone and can be wrong (light, photos on a wall), so it only ever
    warns and asks the trainer to look; `action` = automatic applies to a camera that really stopped, never to faces."""
    multi_face: bool = True
    no_face: bool = True
    multi_face_s: int = Field(4, ge=2, le=60)
    no_face_s: int = Field(10, ge=3, le=300)
    confidence: float = Field(0.6, ge=0.3, le=0.95)
    cooldown_s: int = Field(30, ge=0, le=600)
    grace_s: int = Field(10, ge=3, le=120, description="Camera may be off this long before it is recorded")
    max_warnings: int | None = Field(5, ge=1, le=50, description="Camera incidents before the trainer is asked to decide")
    action: Literal["manual", "automatic"] = "manual"


class ExamSettingsIn(BaseModel):
    duration_min: int = Field(30, ge=1, le=600)
    pass_pct: float = Field(40, ge=0, le=100)
    marks: float = Field(1, gt=0, le=100)
    negative_marks: float = Field(0, ge=0, le=100)
    shuffle_questions: bool = True
    shuffle_options: bool = True
    allow_revisit: bool = True
    block_copy: bool = True
    fullscreen: bool = False
    mobile_only: bool = False
    auto_open: bool = True
    # What the participant's own scanner shows in a QR assessment. privacy: never the camera picture, the question or
    # the answer texts, only the letters of the codes it found. Stored settings without it keep the camera picture.
    # qr_only: like privacy, and the codes themselves are drawn again from their confirmed content on a black page.
    scanner: Literal["normal", "privacy", "qr_only"] = "normal"
    # QR assessments. single: one code per question on the big screen, the letter is chosen on the phone. multiple: one
    # code beside every answer. Stored settings without it are "multiple", as they ran.
    qr_format: Literal["single", "multiple"] = "multiple"
    # One code per question only. standard: question, answers and code are shown together. scan_first: first only the
    # number and the code (people scan, the time does not run), then the trainer reveals the question without the code.
    # None = stored before 2.4.2: standard, always with the privacy scanner.
    # projector (2.5.0, "Projector Assessment - No QR"): no code at all. The big screen shows the question and its answers,
    # every assigned phone gets only the letters (in its own order) while the trainer runs the question.
    # board_question (2.6.0, "Board Question - Mobile Shuffled Answers"): no code. The big screen shows only the number,
    # the question and the time; every phone gets the answer texts in its own order, with its own shuffled letters (2.6.2).
    # board_letters (2.6.0, "Board Question and Answers - Mobile Option Letters"): "scan first, reveal later" without a
    # code. People join and wait, the trainer reveals; the big screen shows question and answers, phones only letters.
    presentation: Literal["standard", "scan_first", "projector", "board_question", "board_letters"] | None = None
    # scan_first and the three modes without a code: the front camera (with consent, same rules as `camera`) while waiting and answering.
    front_camera: bool = False
    # without a code only: false = no countdown is shown; a question stays open until the trainer closes it (at most 99:59).
    question_timer: bool = True
    show_score: Literal["released", "immediate"] = "released"
    show_answers: bool = True                # include correct answers once the trainer releases the results
    security: SecurityIn = Field(default_factory=SecurityIn)
    camera: CameraIn = Field(default_factory=CameraIn)

    @model_validator(mode="after")
    def _negative(self):
        if self.negative_marks > self.marks:
            raise ValueError("Negative marks cannot be more than the marks for a correct answer.")
        if self.qr_format == "single" and (
                "scanner" not in self.model_fields_set or (self.presentation is None and self.scanner == "normal")):
            self.scanner = "privacy"
        return self


NO_QR = ("projector", "board_question", "board_letters")   # one question at a time, no code to scan
LEGACY = ExamSettingsIn(auto_open=False, security=SecurityIn(mode="off", limit=None)).model_dump()


def of(a) -> dict:
    """Complete settings of an assessment (missing keys filled in)."""
    if not a.exam_settings:
        return LEGACY
    s = ExamSettingsIn.model_validate(a.exam_settings).model_dump()
    if s["security"]["level"] in ("advanced", "proctored"):
        s["fullscreen"] = True                   # required at these levels (browsers without it are let in and noted)
    if s["qr_format"] != "single":
        s["presentation"] = "standard"
    s["presentation"] = s["presentation"] or "standard"
    if s["presentation"] not in ("scan_first", *NO_QR):
        s["front_camera"] = False
    if s["presentation"] not in NO_QR:
        s["question_timer"] = True
    if overlay(s["security"])["ends"]:
        s["security"]["blackout"] = True         # an attempt is never ended for something that stayed readable
    return s


def enforces(sec: dict) -> bool:
    return sec["mode"] in ("automatic", "hybrid") and sec["limit"] is not None


def alerts(sec: dict) -> bool:
    return sec["mode"] in ("manual", "hybrid", "automatic")


def warns(sec: dict) -> bool:
    """Whether the person gets an automatic message (manual and review leave that to the trainer)."""
    return sec["mode"] in ("automatic", "hybrid")


def overlay(sec: dict) -> dict:
    """The rules for suspected overlays: {"mode", "limit", "ends", "warns", "alerts"}."""
    mode = "off" if sec["mode"] == "off" else sec.get("overlay_mode") or sec["mode"]
    limit = sec.get("overlay_limit") if sec.get("overlay_mode") and mode not in ("off", "review") else None
    return {"mode": mode, "limit": limit, "ends": mode == "automatic" and limit is not None,
            "warns": mode in ("automatic", "hybrid"), "alerts": mode in ("automatic", "hybrid", "manual")}


def locks(a) -> bool:
    """The assigned person stays inside the assessment until it is finished."""
    return bool(a.exam_settings) and of(a)["security"]["level"] in ("advanced", "proctored")


def camera_on(a) -> bool:
    """The front camera is part of this assessment: the whole mobile exam, or the time after each scan (scan_first)."""
    if not a.exam_settings:
        return False
    return of(a)["security"]["level"] == "proctored" if a.mode == "mobile" else of(a)["front_camera"]


def private(a) -> bool:
    """Question and answer texts stay off the phone while this QR assessment runs (they are on the big screen)."""
    return (a.mode or "qr") == "qr" and bool(a.exam_settings) and (
        of(a)["scanner"] != "normal" or of(a)["qr_format"] == "single")


def scanner(a) -> str:
    """What the participant's scanner shows: normal | privacy | qr_only."""
    return of(a)["scanner"] if (a.mode or "qr") == "qr" and a.exam_settings else "normal"


def single(a) -> bool:
    """One QR code per question instead of one per answer."""
    return (a.mode or "qr") == "qr" and bool(a.exam_settings) and of(a)["qr_format"] == "single"


def scan_first(a) -> bool:
    """Scanning and answering are two phases; the trainer reveals the question in between."""
    return single(a) and of(a)["presentation"] == "scan_first"


def no_qr(a) -> bool:
    """The phones answer without any code: Projector Assessment, Board Question and Board Question and Answers."""
    return single(a) and of(a)["presentation"] in NO_QR


def board_question(a) -> bool:
    """Board Question - Mobile Shuffled Answers: the answer texts are on the phones, in every person's own order."""
    return single(a) and of(a)["presentation"] == "board_question"


def board_letters(a) -> bool:
    """Board Question and Answers - Mobile Option Letters: people wait, the trainer reveals, phones get only letters."""
    return single(a) and of(a)["presentation"] == "board_letters"


def waits(a) -> bool:
    """Two phases per question: people get ready (scan the code, or simply wait) while no time runs, then the trainer
    reveals the question and its countdown starts."""
    return scan_first(a) or board_letters(a)


def trainer_paced(a) -> bool:
    """The trainer starts every question (and reveals it, with "scan first")."""
    return scan_first(a) or no_qr(a)


def untimed(a) -> bool:
    return no_qr(a) and not of(a)["question_timer"]


def public(a) -> dict:
    """What a participant may know (no trainer-only information in here)."""
    s = of(a)
    sec = s["security"]
    over = overlay(sec)
    return {k: s[k] for k in ("duration_min", "pass_pct", "marks", "negative_marks", "allow_revisit", "block_copy",
                              "fullscreen", "mobile_only", "show_score")} | {
        "monitored": sec["mode"] != "off", "limit": sec["limit"] if enforces(sec) else None,
        "count_focus_loss": sec["count_focus_loss"], "level": sec["level"], "blackout": sec["blackout"], "locked": locks(a),
        "overlay": {"limit": over["limit"], "ends": over["ends"], "grace_s": sec["overlay_grace_s"]} if over["mode"] not in ("off", "review") else None,
        "scanner": scanner(a), "presentation": s["presentation"], "untimed": untimed(a),
        "qr_format": "single" if single(a) else "multiple", "camera": s["camera"] if camera_on(a) else None}
