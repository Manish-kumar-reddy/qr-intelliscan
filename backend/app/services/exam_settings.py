"""Exam and monitoring settings of an assessment (stored in assessments.exam_settings).

A NULL value means the assessment was created before these settings existed: it behaves exactly as before and is not
monitored. Everything here is enforced on the server; the browser only displays it.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

SECURITY_MODES = ("off", "automatic", "manual", "review", "hybrid")


class SecurityIn(BaseModel):
    # automatic: warn, then end the attempt at the limit.   hybrid: the same, plus trainer alerts.
    # manual: alert the trainer, who decides.                review: record only.           off: no monitoring.
    mode: Literal["off", "automatic", "manual", "review", "hybrid"] = "hybrid"
    limit: int | None = Field(3, ge=1, le=50, description="Counted page switches allowed; null = monitoring only")
    count_focus_loss: bool = False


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
    show_score: Literal["released", "immediate"] = "released"
    show_answers: bool = True                # include correct answers once the trainer releases the results
    security: SecurityIn = Field(default_factory=SecurityIn)

    @model_validator(mode="after")
    def _negative(self):
        if self.negative_marks > self.marks:
            raise ValueError("Negative marks cannot be more than the marks for a correct answer.")
        return self


LEGACY = ExamSettingsIn(auto_open=False, security=SecurityIn(mode="off", limit=None)).model_dump()


def of(a) -> dict:
    """Complete settings of an assessment (missing keys filled in)."""
    if not a.exam_settings:
        return LEGACY
    return ExamSettingsIn.model_validate(a.exam_settings).model_dump()


def enforces(sec: dict) -> bool:
    return sec["mode"] in ("automatic", "hybrid") and sec["limit"] is not None


def alerts(sec: dict) -> bool:
    return sec["mode"] in ("manual", "hybrid", "automatic")


def public(a) -> dict:
    """What a participant may know (no trainer-only information in here)."""
    s = of(a)
    sec = s["security"]
    return {k: s[k] for k in ("duration_min", "pass_pct", "marks", "negative_marks", "allow_revisit", "block_copy",
                              "fullscreen", "mobile_only", "show_score")} | {
        "monitored": sec["mode"] != "off", "limit": sec["limit"] if enforces(sec) else None,
        "count_focus_loss": sec["count_focus_loss"]}
