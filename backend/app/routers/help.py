"""Help centre: FAQs and guides, the AI Support Assistant, and sign-in-page help (no account needed)."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..security import get_current_user
from ..services import assistant, help_kb, ratelimit, sanitize
from ..services import support as sv
from ..utils import audit

router = APIRouter(prefix="/api/help", tags=["Help desk"])


@router.get("/articles", summary="FAQs, guides and troubleshooting for my role")
def articles(q: str | None = Query(None, max_length=120), user: User = Depends(get_current_user)):
    if q and q.strip():
        docs = help_kb.search(q, user.role, limit=12, include_readme=False)
        return [help_kb.article_out(d.article) for d in docs if d.article]
    return [help_kb.article_out(a) for a in help_kb.for_role(user.role)]


@router.get("/error-codes", summary="Plain-language meaning of the app's error codes")
def error_codes(_: User = Depends(get_current_user)):
    return {c: {"module": m, "meaning": msg} for c, (m, msg) in help_kb.ERROR_CODES.items()}


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class AssistantIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=12)
    page: str | None = Field(None, max_length=200)
    diagnostics: dict | None = None


@router.post("/assistant", summary="Ask the AI Support Assistant (Gemini free tier, falls back to the guides)")
def ask(body: AssistantIn, user: User = Depends(get_current_user)):
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be from the user.")
    ratelimit.assistant_limit.hit(f"user:{user.id}")
    return assistant.answer([m.model_dump() for m in body.messages], user.role, page=body.page,
                            diagnostics=body.diagnostics)


# --------------------------------------------------------------------------- sign-in page (public)
@router.get("/public", summary="Sign-in help (no account needed)")
def public_help():
    return {"articles": [help_kb.article_out(a) for a in help_kb.for_role(None, public_only=True)]}


_PASSWORDISH = re.compile(r"(?i)\b(my )?(password|passwd|pwd)\b\s*(is|:|=)\s*\S+")


class AccessRequestIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    username_or_email: str = Field(min_length=2, max_length=160)
    contact: str | None = Field(None, max_length=160)
    issue: Literal["forgot_password", "temp_password_expired", "locked_out", "account_deactivated", "other"]
    message: str = Field("", max_length=1500)
    website: str | None = Field(None, max_length=200)          # honeypot - real people never fill it


ISSUE_LABEL = {"forgot_password": "Forgot password", "temp_password_expired": "Temporary password expired",
               "locked_out": "Locked out (too many attempts)", "account_deactivated": "Account deactivated",
               "other": "Other sign-in problem"}


@router.post("/access-request", status_code=202, summary="Sign-in page: ask an administrator for account help")
def access_request(body: AccessRequestIn, request: Request, db: Session = Depends(get_db)):
    """Creates an Account ticket for the administrators. The answer is identical whether or not the account exists
    (no account enumeration) and never contains account details. Passwords must not be sent: messages that contain
    one are refused."""
    ip = request.client.host if request.client else "?"
    ratelimit.access_request_limit.hit(ip)
    generic = {"received": True, "message": "Thank you. An administrator will contact you through your usual company "
               "channel. For your security we never send passwords by e-mail, and nobody will ask for yours."}
    if body.website:                                       # bot: pretend success, store nothing
        return generic
    if _PASSWORDISH.search(body.message) or _PASSWORDISH.search(body.username_or_email):
        raise HTTPException(422, "Please remove the password from your message. Never share your password - "
                                 "administrators do not need it to help you.")
    from .support import _new_ticket
    desc = (f"Sign-in help requested from the sign-in page.\nIssue: {ISSUE_LABEL[body.issue]}\n"
            f"Username or e-mail given: {sanitize.credentials(body.username_or_email, 160)}\n\n"
            f"{sanitize.credentials(body.message, 1500) or '(no message)'}\n\n"
            "Verify the person's identity through a known channel before resetting anything.")
    cls = {"category": "account", "module": "login", "team": "admin", "priority": "normal",
           "reason": "Sign-in page account request"}
    routed = sv.route(db, cls, desc)
    t = _new_ticket(db, subject=f"Account help: {ISSUE_LABEL[body.issue]}", description=desc, requester=None,
                    cls=cls, routed=routed, priority="normal", source="login", diagnostics=None,
                    guest=(sanitize.credentials(body.name, 120), sanitize.credentials(body.contact or "", 160)))
    audit(db, None, "ticket.access_request", f"Sign-in page request {t.number}", entity_type="ticket",
          entity_id=t.id, request=request)
    db.commit()
    return generic
