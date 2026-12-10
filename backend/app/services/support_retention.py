"""Retention for help-desk data (runs hourly from the health loop):

  * screenshots of tickets CLOSED more than SUPPORT_ATTACHMENT_RETENTION_DAYS ago (default 180) are deleted from
    private storage; the ticket and its conversation are kept, with a note that the screenshot expired;
  * read notifications older than 90 days are removed.
Error events and health samples follow ERROR_RETENTION_DAYS (monitoring.purge_old). Incidents are kept.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Notification, SupportTicket, TicketAttachment, TicketMessage, utcnow
from . import screenshots


def purge(db: Session) -> dict:
    days = max(7, get_settings().attachment_retention_days)
    cut = utcnow() - timedelta(days=days)
    removed = 0
    for a in db.scalars(select(TicketAttachment).join(SupportTicket).where(SupportTicket.status == "closed",
                                                                         SupportTicket.closed_at < cut)):
        screenshots.delete(a.path)
        db.add(TicketMessage(ticket_id=a.ticket_id, kind="system", body=f"Screenshot “{a.filename}” was deleted "
                             f"by the {days}-day retention policy."))
        db.delete(a)
        removed += 1
    n = db.execute(delete(Notification).where(Notification.read_at.is_not(None),
                                              Notification.created_at < utcnow() - timedelta(days=90))).rowcount
    return {"attachments": removed, "notifications": n}
