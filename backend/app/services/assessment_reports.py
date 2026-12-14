"""Assessment report: the same data as PDF, Excel and CSV.

"Original result" is what the person scored and never changes. "Official result" applies the trainer's decision: a
disqualified person keeps their original marks in the report but has no official marks, rank or pass/fail and is
excluded from every average.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import Assessment, ProctorAction, ProctorEvent
from ..utils import iso_utc, to_local
from . import assessment_sessions as sess
from . import attempts as svc
from . import exam_settings as xs

STATUS = {"not_joined": "Not joined", "absent": "Absent", "writing": "In progress", "away": "In progress (away)",
          "disconnected": "In progress (disconnected)", "completed": "Completed",
          "left": "Left by participant", "terminated_auto": "Ended automatically", "terminated_manual": "Ended by trainer"}
SECURITY = {"off": "Off", "automatic": "Automatic", "manual": "Manual", "review": "Review later", "hybrid": "Hybrid"}
LEVEL = {"basic": "Basic", "advanced": "Advanced", "proctored": "Live AI proctoring"}
TYPE = {"confirmed": "Confirmed", "suspected": "Suspected", "anomaly": "Technical", "ai": "Automatic face check",
        "camera": "Camera", "navigation": "Navigation"}
REVIEW = {None: "Open", "reviewed": "Reviewed", "dismissed": "False alarm"}
NOTE = ("Monitoring shows that the exam page was hidden, left or interrupted. It cannot show what the person did, and an "
        "event alone is not proof of cheating. Suspected events and automatic face checks can be wrong. Browsers cannot report "
        "screenshots, and may not report Circle to Search or floating apps. No pictures or video are stored.")


def when(v: str | datetime | None) -> str:
    if not v:
        return ""
    dt = v if isinstance(v, datetime) else datetime.fromisoformat(v.replace("Z", ""))
    return to_local(dt).strftime("%d %b %Y, %I:%M:%S %p")


def span(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(round(seconds))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}m {s:02d}s"


def final_status(r: dict) -> str:
    if r["decision"] == "disqualified":
        return "Disqualified"
    if r["result"] is None:
        return STATUS[r["status"]]
    base = "Pass" if r["result"]["passed"] else "Fail"
    return base + (" (under review)" if r["decision"] == "flagged" else "")


def build(db: Session, a: Assessment, at: datetime) -> dict:
    from ..routers.assessments import state_of
    state = state_of(a, at)
    people = svc.rows(db, a, at, ended=state == "ended")
    events: dict[int, list] = {}
    for e in db.scalars(select(ProctorEvent).where(ProctorEvent.assessment_id == a.id)
                        .order_by(ProctorEvent.started_at, ProctorEvent.id)):
        events.setdefault(e.user_id, []).append(svc.event_out(e))
    actions: dict[int, list] = {}
    for x in db.scalars(select(ProctorAction).where(ProctorAction.assessment_id == a.id)
                        .options(selectinload(ProctorAction.actor)).order_by(ProctorAction.id)):
        actions.setdefault(x.user_id, []).append(svc.action_out(x))
    for p in people:
        p["events"], p["actions"], p["final_status"] = (events.get(p["user_id"], []), actions.get(p["user_id"], []),
                                                        final_status(p))
    s = xs.of(a)
    starts = [p["started_at"] for p in people if p["started_at"]]
    ends = [p["finished_at"] for p in people if p["finished_at"]]
    return {"id": a.id, "title": a.title, "topic": a.topic, "mode": a.mode or "qr", "state": state, "settings": s,
            "session": a.session_label or (f"Session {a.session_no}" if (a.session_no or 1) > 1 else None),
            "camera_on": xs.camera_on(a), "trainer": a.creator.full_name if a.creator else "", "audience": sess.audience_summary(a),
            "generated_at": iso_utc(at), "started_at": iso_utc(a.starts_at) or (min(starts) if starts else None)
            or iso_utc(a.published_at), "ended_at": (max(ends) if ends else iso_utc(a.ends_at)) if state == "ended"
            else None, "questions": len(a.questions), "totals": svc.totals(people), "official": svc.official(people),
            "people": people}


def summary_rows(r: dict) -> list[tuple[str, object]]:
    t, o, s = r["totals"], r["official"], r["settings"]

    def v(x, unit=""):
        return "-" if x is None else f"{x}{unit}"
    dur = None
    if r["started_at"] and r["ended_at"]:
        dur = (datetime.fromisoformat(r["ended_at"][:-1]) - datetime.fromisoformat(r["started_at"][:-1])).total_seconds()
    sec, over = s["security"], xs.overlay(s["security"])
    return [
        ("Assessment", r["title"] + (f" ({r['session']})" if r["session"] else "")), ("Trainer", r["trainer"]),
        ("Mode", "Mobile online assessment" if r["mode"] == "mobile" else "QR live assessment"),
        ("Started (IST)", when(r["started_at"]) or "-"), ("Ended (IST)", when(r["ended_at"]) or "Still open"),
        ("Duration", span(dur) if dur is not None and dur >= 0 else "-"),
        *([("Time allowed per person", f"{s['duration_min']} minutes")] if r["mode"] == "mobile" else []),
        ("Security level", LEVEL[sec["level"]]),
        ("Security mode", SECURITY[sec["mode"]] + (f", limit {sec['limit']}" if sec["limit"] and sec["mode"] != "off"
                                                    else "")),
        ("Total questions", r["questions"]), ("Assigned", t["assigned"]), ("Attended", t["joined"]),
        ("Completed", t["completed"]), ("Absent / not joined", t["absent"] + t["not_joined"]),
        ("Valid results", o["valid_results"]), ("Average marks", f"{v(o['average_marks'])} of {v(o['max_marks'])}"
                                                if o["valid_results"] else "-"),
        ("Average percentage", v(o["average_pct"], "%")), ("Average accuracy", v(o["accuracy_pct"], "%")),
        ("Highest / lowest marks", f"{v(o['highest'])} / {v(o['lowest'])}"),
        ("Passed / failed", f"{o['passed']} / {o['failed']} (pass mark {s['pass_pct']:g}%)"),
        ("Counted page switches", t["total_switches"]), ("People with violations", t["with_violations"]),
        (f"{svc.OVERLAY} (indirect signs)", t["counters"]["overlay"]),
        *([("Overlay limit", f"{over['limit']}, " + ("attempt ends automatically" if over["ends"] else "trainer decides"))]
          if over["limit"] else []),
        ("Joined after “Not now”", t["joined_late"]),
        *([("Several faces / no face / covered camera", f"{t['counters']['multi_face']} / {t['counters']['no_face']} / "
                                                        f"{t['counters']['obstructed']}"),
           ("Camera interruptions", t["counters"]["camera"])] if r["camera_on"] else []),
        ("Network interruptions", t["counters"]["network"]), ("Blocked navigation", t["counters"]["navigation"]),
        ("Left before finishing", t["left"]),
        ("Ended automatically / by trainer", f"{t['auto_terminated']} / {t['manually_terminated']}"),
        ("Disqualified", o["disqualified"]), ("Flagged for review", o["flagged"]),
    ]


COLUMNS = ["Name", "ID", "Role", "Final status", "Rank", "Total questions", "Correct", "Incorrect", "Unanswered",
           "Original marks", "Maximum marks", "Original %", "Official marks", "Official %", "Accuracy %", "Started (IST)",
           "Finished (IST)", "Time taken", "Page switches", "Time outside", "Warnings", "Submission status",
           "Termination reason", "Decision", "Decision reason", "Decided by", "Decided at (IST)",
           "Assigned through", "Suspected Circle to Search / overlay", "Several faces", "No face", "Covered camera",
           "Camera interruptions", "Network interruptions", "Blocked navigation", "“Not now” at (IST)", "“Not now” reason"]


SHORT = {"overlay": "overlay", "multi_face": "several faces", "no_face": "no face", "obstructed": "covered camera",
         "camera": "camera off", "network": "network", "navigation": "navigation"}


def incidents(p: dict) -> str:
    return ", ".join(f"{n} {SHORT[k]}" for k, n in p["counters"].items() if n) or "-"


def person_row(r: dict, p: dict) -> list:
    x = p["result"] or {}
    answered = (x.get("correct") or 0) + (x.get("incorrect") or 0)
    terminated = p["status"].startswith("terminated")
    return [p["full_name"], p["code"], p["role"].title(), p["final_status"], p["rank"], r["questions"],
            x.get("correct"), x.get("incorrect"), x.get("unanswered"), x.get("marks"), x.get("max_marks"),
            x.get("percentage"), x.get("marks") if p["valid"] else None, x.get("percentage") if p["valid"] else None,
            round(100 * x["correct"] / answered, 1) if answered else None, when(p["started_at"]),
            when(p["finished_at"]), span(p["time_taken_s"]), p["switches"], span(p["outside_ms"] / 1000), p["warnings"],
            p["end_label"] or STATUS[p["status"]], (p["end_note"] or p["end_label"]) if terminated else None,
            "" if p["decision"] == "none" else p["decision"].title(), p["decision_reason"], p["decided_by"],
            when(p["decided_at"]), ", ".join(p["via"]),
            *(p["counters"][k] for k in ("overlay", "multi_face", "no_face", "obstructed", "camera", "network",
                                         "navigation")),
            when(p["released"]["at"]) if p["released"] else "", (p["released"]["reason"] or "") if p["released"] else ""]


TIMELINE = ["Time (IST)", "Event", "Type", "Duration", "Details", "Review", "By"]


def timeline(p: dict) -> list[tuple]:
    """One row per event, warning or decision (columns: TIMELINE), oldest first."""
    out = []
    for e in p["events"]:
        tag = f"Switch {e['number']}: " if e["counted"] else f"No. {e['number']}: " if e["number"] else ""
        d = e.get("details") or {}
        back = f"Over at {when(e['returned_at'])[13:]}" if e["returned_at"] else \
            "End not seen" if e["kind"] != "second_tab" else ""
        extra = [back, f"{d['faces']} faces" if (d.get("faces") or 0) > 1 else "", "low light" if d.get("low_light") else "",
                 f"page {d['size_pct']}% of its size" if d.get("size_pct") is not None else "",
                 d.get("path") or "", "reported later" if e["late"] else ""]
        out.append((e["started_at"], tag + e["label"], TYPE.get(e["category"], e["category"]),
                    span((e["duration_ms"] or 0) / 1000) if e["duration_ms"] is not None else "",
                    "; ".join(x for x in extra if x), "" if e["category"] == "anomaly" else REVIEW[e["review"]], "Browser"))
    for x in p["actions"]:
        out.append((x["at"], x["kind"].replace("_", " ").capitalize(), "Decision" if not x["automatic"] else "Automatic",
                    "", x["reason"] or "", "", x["by"]))
    out.sort(key=lambda t: t[0])
    return [(when(t[0]), *t[1:]) for t in out]


def safe(v):
    """Spreadsheet programs run cells that start with these characters as formulas; names and reasons are user input."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") and v != "-":
        return "'" + v
    return "" if v is None else v


def as_csv(r: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)

    def rows(items):
        w.writerows([safe(c) for c in row] for row in items)
    rows([["Assessment report"], *summary_rows(r), ["Generated (IST)", when(r["generated_at"])], []])
    rows([["Results"], COLUMNS, *(person_row(r, p) for p in r["people"]), []])
    rows([["Violation timeline"], ["Name", "ID", *TIMELINE],
          *([p["full_name"], p["code"], *t] for p in r["people"] for t in timeline(p)), [], [NOTE]])
    return b"\xef\xbb\xbf" + buf.getvalue().encode()          # BOM: Excel then reads names as UTF-8


def as_xlsx(r: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    head, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B1530")
    tint = {"Disqualified": "FEE2E2", "Pass": "DCFCE7", "Fail": "FEF3C7"}
    wb = Workbook()

    def sheet(title, header, rows, widths):
        ws = wb.create_sheet(title)
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill, c.alignment = head, fill, Alignment(vertical="center", wrap_text=True)
        for row in rows:
            ws.append([safe(c) for c in row])
        for i, wd in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = wd
        ws.freeze_panes = "B2"
        if ws.max_row > 1:
            ws.auto_filter.ref = ws.dimensions
        return ws
    wb.remove(wb.active)
    sheet("Summary", ["Item", "Value"], [*summary_rows(r), ("Generated (IST)", when(r["generated_at"])),
                                         ("Note", NOTE)], [32, 70])
    ws = sheet("Results", COLUMNS, [person_row(r, p) for p in r["people"]],
               [26, 14, 10, 18, 7] + [11] * 10 + [24, 24] + [13] * 4 + [28, 34, 14, 34, 20, 24, 34] + [12] * 7 + [24, 30])
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=4):
        colour = tint.get(str(row[0].value).split(" (")[0])
        if colour:
            row[0].fill = PatternFill("solid", fgColor=colour)
    sheet("Violation timeline", ["Name", "ID", *TIMELINE],
          [[p["full_name"], p["code"], *t] for p in r["people"] for t in timeline(p)], [26, 14, 26, 56, 20, 12, 44, 14, 20])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF
def _pdf(title: str, story_fn, landscape: bool) -> bytes:
    from reportlab.lib import colors, pagesizes
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
    from .pdf_fonts import BASE, BOLD, markup, needs_shaping, register
    register()
    navy, line = colors.HexColor("#0B1530"), colors.HexColor("#DCE3F0")
    st = {"p": ParagraphStyle("p", fontName=BASE, fontSize=7.5, leading=10),
          "h": ParagraphStyle("h", fontName=BOLD, fontSize=7.5, leading=10, textColor=colors.white),
          "t": ParagraphStyle("t", fontName=BOLD, fontSize=16, leading=21, textColor=navy),
          "s": ParagraphStyle("s", fontName=BOLD, fontSize=10.5, leading=14, textColor=navy, spaceBefore=10,
                              spaceAfter=5),
          "n": ParagraphStyle("n", fontName=BASE, fontSize=7, leading=9.5, textColor=colors.HexColor("#5B6B8C"))}

    shaped = {k: ParagraphStyle(k + "-shaped", parent=v, shaping=1) for k, v in st.items()}

    def para(v, style="p"):
        text = markup(v, st[style].fontName == BOLD)
        # Joined letters only where a script needs them: in English text they would break search and copy ("fi").
        return Paragraph(text, shaped[style] if needs_shaping(text) else st[style])

    def table(header, rows, widths, shade=None):
        data = ([[para(c, "h") for c in header]] if header else []) + [[para(c) for c in row] for row in rows]
        t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        style = [("GRID", (0, 0), (-1, -1), 0.5, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), navy))
        for i in shade or []:
            style.append(("BACKGROUND", (0, i + (1 if header else 0)), (-1, i + (1 if header else 0)),
                          colors.HexColor("#FEE2E2")))
        t.setStyle(TableStyle(style))
        return t
    size = pagesizes.landscape(pagesizes.A4) if landscape else pagesizes.A4
    buf = io.BytesIO()

    def footer(c, doc):
        c.setFont(BASE, 7)
        c.setFillColor(colors.HexColor("#5B6B8C"))
        c.drawString(36, 20, "QR IntelliScan - confidential assessment report")
        c.drawRightString(size[0] - 36, 20, f"Page {doc.page}")
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=36, rightMargin=36, topMargin=34, bottomMargin=38,
                            title=title, author="QR IntelliScan")
    doc.build(story_fn(para, table), onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def as_pdf(r: dict) -> bytes:
    def story(para, table):
        s = summary_rows(r)
        half = (len(s) + 1) // 2
        pairs = [(*s[i], *(s[i + half] if i + half < len(s) else ("", ""))) for i in range(half)]
        out = [para(r["title"], "t"), para(f"Assessment report - generated {when(r['generated_at'])} IST", "n"),
               para("Summary", "s"), table(None, pairs, [130, 255, 130, 255]), para("Results", "s")]
        rows, shade = [], []
        order = sorted(r["people"], key=lambda p: (p["rank"] is None, p["rank"] or 0, p["full_name"].lower()))
        for i, p in enumerate(order):
            x = p["result"]
            if p["decision"] == "disqualified":
                shade.append(i)
            orig = f"{x['marks']:g} / {x['max_marks']:g} ({x['percentage']:g}%)" if x else "-"
            rows.append([p["rank"] or "-", p["full_name"], p["code"], p["final_status"],
                         f"{x['correct']} / {x['incorrect']} / {x['unanswered']}" if x else "-", orig,
                         orig if p["valid"] else "-", span(p["time_taken_s"]) or "-",
                         f"{p['switches']} ({span(p['outside_ms'] / 1000)})", incidents(p), p["warnings"],
                         p["decision_reason"] or p["end_note"] or p["end_label"] or STATUS[p["status"]]])
        out += [table(["Rank", "Name", "ID", "Final status", "Correct / wrong / blank", "Original marks", "Official marks",
                       "Time taken", "Switches (outside)", "Other incidents", "Warnings", "Remarks"], rows,
                      [32, 92, 56, 62, 62, 72, 72, 46, 56, 78, 46, 96], shade)]
        items = [[p["full_name"], *t] for p in r["people"] for t in timeline(p)]
        out += [para("Violation timeline", "s"),
                table(["Name", *TIMELINE], items, [90, 104, 180, 70, 50, 150, 58, 68]) if items
                else para("No monitoring events were recorded."), para(NOTE, "n")]
        return out
    return _pdf(r["title"], story, True)


def person_pdf(r: dict, p: dict) -> bytes:
    def story(para, table):
        labels = person_row(r, p)
        keep = [(k, v) for k, v in zip(COLUMNS, labels) if v not in (None, "")]
        items = timeline(p)
        return [para(p["full_name"], "t"), para(f"{r['title']} - individual report, generated {when(r['generated_at'])} "
                                                "IST", "n"),
                para("Result", "s"), table(None, [("Assessment", r["title"]), ("Trainer", r["trainer"]), *keep],
                                           [150, 373]),
                para("Monitoring and decisions", "s"),
                table(TIMELINE, items, [82, 130, 60, 44, 100, 48, 59]) if items
                else para("No monitoring events were recorded."), para(NOTE, "n")]
    return _pdf(f"{r['title']} - {p['full_name']}", story, False)
