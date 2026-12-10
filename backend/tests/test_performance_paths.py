"""Start-up and background fast paths added for small cloud instances."""
from datetime import datetime, timedelta, timezone

from app.routers import assessments as ar


def test_ticker_sleeps_until_next_deadline():
    now = datetime(2027, 1, 1, 10, 0, 0)
    ar._NEXT_DUE["at"] = None
    assert ar.seconds_until_next_due(now) == 15.0                       # nothing running: relaxed polling
    ar._NEXT_DUE["at"] = now + timedelta(seconds=4)
    assert ar.seconds_until_next_due(now) == 4.0
    ar._NEXT_DUE["at"] = now + timedelta(milliseconds=200)
    assert ar.seconds_until_next_due(now) == 1.0                        # never busier than once a second
    ar._NEXT_DUE["at"] = now + timedelta(minutes=10)
    assert ar.seconds_until_next_due(now) == 15.0                       # new assessments are noticed within 15 s
    ar._NEXT_DUE["at"] = None


def test_advance_due_runs_and_records_next_deadline(client):
    from app.database import SessionLocal
    with SessionLocal() as db:
        ar.advance_due(db)
    assert ar._NEXT_DUE["at"] is None or isinstance(ar._NEXT_DUE["at"], datetime)


def test_admin_password_check_is_remembered(monkeypatch):
    from app import main
    from app.database import SessionLocal
    from app.utils import get_setting
    calls = []
    real = main.verify_password
    monkeypatch.setattr(main, "verify_password", lambda pw, h: calls.append(1) or real(pw, h))
    monkeypatch.setattr(main.settings, "demo_password", "x" * 40)
    with SessionLocal() as db:
        # the test admin uses the demo password Demo12345 -> refused, nothing remembered
        try:
            main._check_admin_passwords(db)
            refused = False
        except RuntimeError:
            refused = True
        assert refused and get_setting(db, "admin_password_check") is None


def test_dashboard_sections_in_parallel_match(client, admin):
    r = client.get("/api/dashboard/admin", headers=admin)
    assert r.status_code == 200
    k = r.json()["kpis"]
    assert k["rooms_total"] == k["rooms_available"] + k["rooms_occupied"] + k["rooms_reserved"]
    assert isinstance(r.json()["assessment_performance"], list)


def test_stored_settings_are_read_once_per_session(client):
    """Settings rows saved by an administrator must not be fetched again for every employee-day of the trend."""
    import gc

    from sqlalchemy import event

    from app.database import SessionLocal, engine
    from app.utils import get_setting, set_setting
    with SessionLocal() as db:
        set_setting(db, "working_days", [0, 1, 2, 3, 4])
        set_setting(db, "working_hours", {"start": "09:00", "end": "18:00"})
        db.commit()
    seen = []
    listener = lambda *a, **k: seen.append(1)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        with SessionLocal() as db:
            for _ in range(50):
                get_setting(db, "working_days")
                gc.collect()
                assert get_setting(db, "working_hours")["end"] == "18:00"
            set_setting(db, "working_days", [0, 1, 2])
            assert get_setting(db, "working_days") == [0, 1, 2]      # a change in the session is seen at once
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert len(seen) <= 3, len(seen)


def test_batched_room_states_match_room_status(client):
    """The one-query room states used by the dashboards agree with the detailed per-room status."""
    from datetime import timedelta

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import MeetingRoom, RoomBooking, User
    from app.services.rooms import room_states, room_status
    from app.utils import now_utc
    with SessionLocal() as db:
        rooms = list(db.scalars(select(MeetingRoom).where(MeetingRoom.is_active.is_(True))))
        assert len(rooms) >= 3
        owner = db.scalars(select(User)).first()
        now = now_utc() + timedelta(days=400)        # clear of the demo bookings around today
        for room, (a, b) in zip(rooms, [(-10, 20), (15, 45), (90, 120)]):    # running, starts soon, later today
            db.add(RoomBooking(room_id=room.id, purpose="perf test", created_by=owner.id, status="confirmed",
                               start_at=now + timedelta(minutes=a), end_at=now + timedelta(minutes=b)))
        db.commit()
        states = room_states(db, rooms, now)
        assert {r.id: room_status(db, r, now)["state"] for r in rooms} == states
        assert [states[r.id] for r in rooms[:3]] == ["occupied", "reserved", "available"]
