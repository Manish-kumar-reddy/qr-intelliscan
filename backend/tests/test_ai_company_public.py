"""AI-layer tests use a stubbed provider transport so they are deterministic.

They verify parsing, schema validation, retries and error handling - not model quality.
Real-provider checks are done manually against Ollama (see README).
"""
import json

import pytest

from tests.qgen_helpers import verifier

from app.config import get_settings
from app.services import ai


@pytest.fixture
def fake_ai(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "ollama")
    replies: list[str] = []
    calls = {"n": 0}

    def _call(messages, schema, temperature, route=None):
        calls["n"] += 1
        step = replies.pop(0)
        return step(messages[-1]["content"]) if callable(step) else step
    monkeypatch.setattr(ai, "_call_provider", _call)
    return replies, calls


def test_ai_unconfigured_returns_503(client, admin):
    r = client.post("/api/company/ai/propose", headers=admin, json={"instruction": "Add AI consulting"})
    assert r.status_code == 503 and r.json()["reason"] == "ai_unavailable"


def test_manual_assessment_works_without_ai(client, trainer):
    r = client.post("/api/assessments", headers=trainer, json={"title": "Manual only", "questions": [
        {"text": "Capital of France?", "options": [{"text": "Paris", "is_correct": True}, {"text": "Rome"}]}]})
    assert r.status_code == 201


def test_company_proposal_retry_preview_and_apply(client, admin, fake_ai):
    replies, calls = fake_ai
    replies += ["this is not json",
                json.dumps({"summary": "Expansion", "add_branches": [{"city": "Hyderabad"}],
                            "add_services": ["AI Consulting"], "add_hiring": [{"role": "Python Developer",
                                                                                "openings": 10}]})]
    before = client.get("/api/company", headers=admin).json()
    r = client.post("/api/company/ai/propose", headers=admin, json={"instruction": "We opened Hyderabad..."})
    assert r.status_code == 200, r.text
    p = r.json()
    assert calls["n"] == 2  # invalid JSON triggered exactly one corrective retry
    assert "AI Consulting" in p["after"]["services"]
    # nothing persisted before approval
    assert client.get("/api/company", headers=admin).json()["services"] == before["services"]
    ok = client.post(f"/api/company/ai/proposals/{p['id']}/apply", headers=admin)
    assert ok.status_code == 200
    after = client.get("/api/company", headers=admin).json()
    assert "AI Consulting" in after["services"]
    assert any(h["role"] == "Python Developer" and h["openings"] >= 10 for h in after["hiring"])
    # applying twice is refused
    assert client.post(f"/api/company/ai/proposals/{p['id']}/apply", headers=admin).status_code == 409


def test_headcount_kept_separate(client, admin, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"summary": "5 joined", "headcount_change": 5}))
    p = client.post("/api/company/ai/propose", headers=admin, json={"instruction": "Five new employees joined"}).json()
    assert p["after"]["reported_headcount"] == p["before"]["registered_headcount"] + 5
    assert p["after"]["registered_headcount"] == p["before"]["registered_headcount"]
    assert p["warnings"]
    client.post(f"/api/company/ai/proposals/{p['id']}/reject", headers=admin)


def test_ai_invalid_twice_is_422(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += ['{"distractors": ["def", "x", "y"]}', '{"distractors": ["x"]}']
    r = client.post("/api/assessments/ai/distractors", headers=trainer,
                    json={"question": "Which keyword defines a function?", "correct_answer": "def", "num_options": 4})
    assert r.status_code == 422 and "invalid response" in r.json()["detail"]


def test_ai_generate_validates_shape(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"title": "T", "questions": [
        {"question": "What is 2+2?", "correct_answer": "4", "distractors": ["3", "5", "6"], "explanation": "2+2=4"},
        {"question": "What is 3+3?", "correct_answer": "6", "distractors": ["5", "7", "9"], "explanation": "3+3=6"}]}))
    replies.append(verifier({"2+2": "4", "3+3": "6"}))
    r = client.post("/api/assessments/ai/generate", headers=trainer,
                    json={"topic": "Math", "difficulty": "easy", "num_questions": 2, "num_options": 4})
    assert r.status_code == 200
    for item in r.json()["questions"]:
        assert sum(o["is_correct"] for o in item["options"]) == 1 and len(item["options"]) == 4


# --------------------------------------------------------------------------- public profile
def test_public_profile_hides_confidential(client, admin):
    e = client.post("/api/employees", headers=admin, json={
        "full_name": "Public Person", "designation": "Engineer", "department": "QA",
        "work_email": "pp@example.com", "personal_phone": "+91 99999 00000", "show_email_public": False}).json()
    r = client.get(f"/api/public/employees/{e['qr_token']}")
    assert r.status_code == 200
    body = r.text
    assert "99999" not in body and "pp@example.com" not in body
    assert r.json()["company"]["name"]
    png = client.get(f"/api/public/qr/e/{e['qr_token']}.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    client.post(f"/api/employees/{e['id']}/status?active=false", headers=admin)
    assert client.get(f"/api/public/employees/{e['qr_token']}").status_code == 410


def test_unknown_qr_token(client):
    assert client.get("/api/public/employees/does-not-exist").status_code == 404
    assert client.get("/api/public/qr/e/does-not-exist.png").status_code == 404
