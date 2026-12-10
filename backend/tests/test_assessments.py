import pytest

from .conftest import login


def make(client, trainer, **kw):
    body = {
        "title": kw.pop("title", "Pytest Quiz"),
        "questions": [{"text": "Which keyword defines a function in Python?", "options": [
            {"text": "function"}, {"text": "def", "is_correct": True}, {"text": "define"}, {"text": "func"}]},
            {"text": "2 + 2 = ?", "options": [{"text": "4", "is_correct": True}, {"text": "5"}]}],
        **kw,
    }
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    assert client.post(f"/api/assessments/{a['id']}/publish", headers=trainer).status_code == 200
    return client.get(f"/api/assessments/{a['id']}", headers=trainer).json()


def test_question_validation(client, trainer):
    bad = {"title": "Bad", "questions": [{"text": "Q?", "options": [{"text": "a"}, {"text": "b"}]}]}
    assert client.post("/api/assessments", headers=trainer, json=bad).status_code == 422


def test_submission_flow_and_no_answer_leak(client, trainer, student):
    a = make(client, trainer)
    q1 = a["questions"][0]
    wrong, right = q1["options"][0], q1["options"][1]
    assert "correct" not in wrong["qr_url"] and wrong["qr_url"].startswith("https://intelliscan.test/a/")

    prev = client.get("/api/assessments/scan/preview", params={"payload": wrong["qr_url"]}, headers=student)
    assert prev.status_code == 200
    assert "is_correct" not in str(prev.json())

    r = client.post("/api/assessments/scan", headers=student, json={"qr_payload": wrong["qr_url"]})
    assert r.status_code == 200 and "is_correct" not in r.text
    # first answer wins - no changes allowed
    again = client.post("/api/assessments/scan", headers=student, json={"qr_payload": right["qr_url"]})
    assert again.status_code == 409 and again.json()["reason"] == "duplicate"

    mine = client.get(f"/api/assessments/{a['id']}/me", headers=student).json()
    assert mine["answered"] == 1 and mine["score"] is None and "correct_answer" not in mine["questions"][0]

    # students cannot read the trainer view (answer key)
    assert client.get(f"/api/assessments/{a['id']}", headers=student).status_code == 403

    res = client.get(f"/api/assessments/{a['id']}/results", headers=trainer).json()
    assert res["submissions"] == 1 and res["incorrect"] == 1

    client.post(f"/api/assessments/{a['id']}/release?released=true", headers=trainer)
    mine = client.get(f"/api/assessments/{a['id']}/me", headers=student).json()
    assert mine["score"] == 0 and mine["questions"][0]["correct_answer"]["text"] == "def"


def test_start_and_end_times(client, trainer, student):
    future = make(client, trainer, title="Future", starts_at="2099-01-01T10:00")
    url = future["questions"][0]["options"][0]["qr_url"]
    assert client.post("/api/assessments/scan", headers=student, json={"qr_payload": url}).status_code == 409
    past = make(client, trainer, title="Past", starts_at="2020-01-01T10:00", ends_at="2020-01-01T11:00")
    url = past["questions"][0]["options"][0]["qr_url"]
    r = client.post("/api/assessments/scan", headers=student, json={"qr_payload": url})
    assert r.status_code == 409 and "ended" in r.json()["detail"]


def test_closed_and_only_students_submit(client, trainer, student, employee):
    a = make(client, trainer, title="Closable")
    url = a["questions"][1]["options"][0]["qr_url"]
    assert client.post("/api/assessments/scan", headers=employee, json={"qr_payload": url}).status_code == 403
    client.post(f"/api/assessments/{a['id']}/close", headers=trainer)
    assert client.post("/api/assessments/scan", headers=student, json={"qr_payload": url}).status_code == 409


def test_trainer_isolation(client, trainer, admin):
    a = make(client, trainer, title="Owned")
    client.post("/api/users", headers=admin, json={"username": "trainer2", "full_name": "Other Trainer",
                                                   "role": "trainer", "password": "Coaching-77x"})
    other = login(client, "trainer2", "Coaching-77x")
    assert client.get(f"/api/assessments/{a['id']}", headers=other).status_code == 403
    assert client.get(f"/api/assessments/{a['id']}", headers=admin).status_code == 200


def test_csv_export(client, trainer):
    a = make(client, trainer, title="Export")
    r = client.get(f"/api/assessments/{a['id']}/results.csv", headers=trainer)
    assert r.status_code == 200 and r.text.startswith("Student")
