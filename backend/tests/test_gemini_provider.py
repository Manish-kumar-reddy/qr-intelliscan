"""Gemini provider (official google-genai SDK) with a fake SDK client: no network, deterministic.

Covers structured output config, privacy redaction, rate limits / retries, the free-tier model guard, the local-only
fallback, private-data routing, key hygiene, and Mode B per-question repair with 2-10 options.
"""
import json

import pytest

from tests.qgen_helpers import prompt_text, verifier
from google.genai import errors

from app.config import get_settings
from app.services import ai

KEY = "AIzaTEST_fake_key_0123456789abcdefghijklmno"


class FakeResp:
    def __init__(self, text):
        self.text = text
        self.candidates = []
        self.prompt_feedback = None


class FakeModel:
    def __init__(self, name):
        self.name = f"models/{name}"
        self.supported_actions = ["generateContent"]


class FakeModels:
    def __init__(self, script):
        self.script = script          # list of str (reply) or Exception
        self.calls = []
        self.listing = None           # None -> listing unavailable (no filtering)

    def list(self):
        if self.listing is None:
            raise RuntimeError("listing unavailable")
        return [FakeModel(n) for n in self.listing]

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):                      # e.g. the fake examiner for Mode B answer checks
            step = step(prompt_text(contents))
        return FakeResp(step)


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


@pytest.fixture
def gemini(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_provider", "gemini")
    monkeypatch.setattr(s, "gemini_api_key", KEY)
    monkeypatch.setattr(s, "gemini_model", "gemini-3.8-flash")
    monkeypatch.setattr(s, "gemini_max_rpm", 100)
    monkeypatch.setattr(s, "gemini_max_rpd", 1000)
    monkeypatch.setattr(ai.time, "sleep", lambda *_: None)
    monkeypatch.setattr(ai, "budget", ai._Budgets())
    monkeypatch.setattr(ai, "_cool", {})
    monkeypatch.setattr(ai, "_cool_reason", {})
    monkeypatch.setattr(ai, "_avail", {"names": None, "at": 0.0})
    monkeypatch.setattr(ai, "_model_opts", {})
    monkeypatch.setattr(s, "gemini_fallback_models", "")
    monkeypatch.setattr(ai, "RETRY_ROUNDS", 0)      # scripted tests count calls exactly; backoff is tested separately
    script: list = []
    client = FakeClient(script)
    monkeypatch.setattr(ai, "_gemini_client", lambda: client)
    return script, client.models


def err429(delay="2s"):
    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded",
                                              "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                                           "retryDelay": delay}]}})


class Ping(ai.BaseModel):
    ok: bool
    message: str


def test_structured_json_request(gemini):
    script, models = gemini
    script.append('{"ok": true, "message": "hi"}')
    r = ai.generate_structured("Say hi", Ping, temperature=0)
    assert r.provider == "gemini" and r.model == "gemini-3.8-flash" and r.data.ok
    cfg = models.calls[0]["config"]
    assert cfg.response_mime_type == "application/json"
    assert cfg.response_json_schema["properties"]["ok"]["type"] == "boolean"
    assert "valid JSON" in cfg.system_instruction


def test_invalid_json_is_retried_with_the_error(gemini):
    script, models = gemini
    script += ['{"ok": "maybe"}', '{"ok": true, "message": "fixed"}']
    r = ai.generate_structured("Say hi", Ping)
    assert r.data.message == "fixed" and r.attempts == 2
    assert "previous answer was invalid" in models.calls[1]["contents"][-1].parts[0].text


def test_personal_data_and_credentials_redacted_before_cloud(gemini):
    script, models = gemini
    script.append('{"ok": true, "message": "x"}')
    ai.generate_structured("Mail ravi.k@corp.example, call +91 98765 43210, EMP-1042, password: Hunter2!, "
                           "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop", Ping)
    sent = models.calls[0]["contents"][0].parts[0].text
    for leaked in ("ravi.k@corp.example", "98765", "EMP-1042", "Hunter2!", "eyJhbGci"):
        assert leaked not in sent
    assert "[email]" in sent and "[phone]" in sent and "[employee-id]" in sent


def test_rate_limit_retry_after_short_delay(gemini):
    script, _ = gemini
    script += [err429("3s"), '{"ok": true, "message": "after wait"}']
    assert ai.generate_structured("x", Ping).data.message == "after wait"


def test_quota_falls_back_to_local_ollama_never_paid(gemini, monkeypatch):
    script, _ = gemini
    s = get_settings()
    monkeypatch.setattr(s, "ai_fallback_provider", "ollama")
    monkeypatch.setattr(s, "ai_api_key", "sk-paid-openai-key-should-never-be-used-123")
    script += [err429("60s")]
    used = []

    def local(messages, schema, temperature, route):
        used.append(route.provider)
        return '{"ok": true, "message": "local"}'
    monkeypatch.setattr(ai, "_call_http", local)
    r = ai.generate_structured("x", Ping)
    assert r.provider == "ollama" and r.fallback and used == ["ollama"]
    assert "unavailable" in r.notes[0]


def test_quota_without_fallback_is_reported(gemini):
    script, _ = gemini
    script += [err429("60s")]
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert e.value.status_code == 429 and "never switches to a paid plan" in e.value.message


def test_overloaded_model_falls_over_to_next_free_model_and_is_skipped(gemini, monkeypatch):
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    script += [errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "high demand"}}),
               '{"ok": true, "message": "lite"}']
    r = ai.generate_structured("x", Ping)
    assert r.model == "gemini-3.1-flash-lite" and r.data.message == "lite" and r.fallback
    assert [c["model"] for c in models.calls] == ["gemini-3.8-flash", "gemini-3.1-flash-lite"]
    assert "gemini-3.8-flash unavailable" in r.notes[0]
    # The overloaded model is cooling down: the next request goes straight to the healthy one (no wasted call).
    script.append('{"ok": true, "message": "again"}')
    assert ai.generate_structured("x", Ping).model == "gemini-3.1-flash-lite"
    assert [c["model"] for c in models.calls][-1] == "gemini-3.1-flash-lite" and len(models.calls) == 3
    st = ai.ai_status()
    m = {x["model"]: x for x in st["models"]}
    assert m["gemini-3.8-flash"]["cooling_s"] > 0 and "503" in m["gemini-3.8-flash"]["last_problem"]


def test_deadline_exceeded_switches_model_without_retrying(gemini, monkeypatch):
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.5-flash-lite")
    script += [errors.ServerError(504, {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "late"}}),
               '{"ok": true, "message": "fast"}']
    r = ai.generate_structured("x", Ping)
    assert r.model == "gemini-3.5-flash-lite" and len(models.calls) == 2


def test_server_500_gets_one_quick_retry_on_same_model(gemini):
    script, models = gemini
    script += [errors.ServerError(500, {"error": {"code": 500, "message": "internal"}}), '{"ok": true, "message": "ok"}']
    assert ai.generate_structured("x", Ping).data.ok and len(models.calls) == 2


def test_model_listing_filters_unavailable_models(gemini, monkeypatch):
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-9.9-flash,gemini-3.1-flash-lite")
    models.listing = ["gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-3-pro"]
    assert ai.gemini_chain() == ["gemini-3.8-flash", "gemini-3.1-flash-lite"]


def test_all_gemini_models_down_then_ollama_last(gemini, monkeypatch):
    script, models = gemini
    s = get_settings()
    monkeypatch.setattr(s, "gemini_fallback_models", "gemini-3.1-flash-lite")
    monkeypatch.setattr(s, "ai_fallback_provider", "ollama")
    script += [errors.ServerError(503, {"error": {"code": 503}}), errors.ServerError(503, {"error": {"code": 503}})]
    monkeypatch.setattr(ai, "_call_http", lambda m, sc, t, route: '{"ok": true, "message": "local"}')
    r = ai.generate_structured("x", Ping)
    assert r.provider == "ollama" and len(models.calls) == 2


def test_all_models_down_without_fallback_reports_each(gemini, monkeypatch):
    script, _ = gemini
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    script += [errors.ServerError(503, {"error": {"code": 503}}), errors.ServerError(504, {"error": {"code": 504}})]
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert "gemini-3.8-flash" in e.value.message and "gemini-3.1-flash-lite" in e.value.message


def test_network_errors_and_timeouts(gemini):
    import httpx
    script, _ = gemini
    script += [httpx.ConnectError("down")]
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert e.value.status_code == 503 and "internet" in e.value.message
    ai._cool.clear()
    script += [httpx.ReadTimeout("slow")]
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert e.value.status_code == 504


def test_schema_rejection_falls_back_to_plain_json_mode(gemini):
    script, models = gemini
    script += [errors.ClientError(400, {"error": {"code": 400, "message": "Invalid response_json_schema"}}),
               '{"ok": true, "message": "plain"}']
    assert ai.generate_structured("x", Ping).data.message == "plain"
    assert models.calls[1]["config"].response_json_schema is None


def test_bad_key_message_never_contains_the_key(gemini):
    script, _ = gemini
    script += [errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                  "message": f"API key not valid: {KEY}"}})]
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert "GEMINI_API_KEY" in e.value.message and KEY not in e.value.message


def test_local_budget_blocks_before_google_quota(gemini, monkeypatch):
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_max_rpm", 2)
    script += ['{"ok": true, "message": "1"}', '{"ok": true, "message": "2"}', '{"ok": true, "message": "3"}']
    ai.generate_structured("x", Ping)
    ai.generate_structured("x", Ping)
    with pytest.raises(ai.AIError) as e:
        ai.generate_structured("x", Ping)
    assert e.value.status_code == 429 and len(models.calls) == 2


@pytest.mark.parametrize("model,ok", [("gemini-3.8-flash", True), ("gemini-3.5-flash-lite", True),
                                      ("gemini-flash-latest", True), ("gemma-3-27b-it", True),
                                      ("gemini-3.8-pro", False), ("gemini-2.5-flash-image", False),
                                      ("gemini-3-pro-preview", False), ("veo-3", False),
                                      ("gemini-2.5-flash", False), ("gemini-2.0-flash-lite", False)])
def test_free_tier_model_guard(model, ok):
    assert ai.free_tier_model(model) is ok


def test_paid_model_is_never_called(gemini, monkeypatch):
    _, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_model", "gemini-3.8-pro")
    st = ai.ai_status()
    assert not st["configured"] and "not a free-tier" in st["hint"]
    with pytest.raises(ai.AIError):
        ai.generate_structured("x", Ping)
    assert models.calls == []


def test_status_endpoint_has_no_secret(client, admin, gemini):
    r = client.get("/api/ai/status", headers=admin)
    assert r.status_code == 200 and KEY not in r.text
    body = r.json()
    assert body["provider"] == "gemini" and body["model"] == "gemini-3.8-flash" and body["free_tier_only"]
    assert KEY not in client.get("/api/settings", headers=admin).text


def test_company_data_never_goes_to_gemini(client, admin, gemini):
    _, models = gemini
    r = client.post("/api/company/ai/propose", headers=admin, json={"instruction": "10 new employees joined"})
    assert r.status_code == 503 and "local AI" in r.json()["detail"]
    assert models.calls == []


def test_assistant_routes_rooms_by_keywords_without_cloud_classification(client, trainer, gemini):
    script, models = gemini
    script.append(json.dumps({"date": "2026-12-10", "start_time": "10:00", "end_time": "11:00",
                              "attendees": 4, "facilities": []}))
    r = client.post("/api/ai/assistant", headers=trainer, json={"message": "Find a meeting room for 4 people tomorrow at 10"})
    assert r.status_code == 200 and r.json()["intent"] == "room_search"
    assert len(models.calls) == 1        # only the room extraction, no cloud intent classification


# --------------------------------------------------------------------------- Mode B with Gemini
def gen(client, h, topic, n=3, opts=4):
    return client.post("/api/assessments/ai/generate", headers=h,
                       json={"topic": topic, "difficulty": "medium", "num_questions": n, "num_options": opts})


def check_set(r, n, opts):
    assert r.status_code == 200, r.text
    b = r.json()
    assert len(b["questions"]) == n
    for q in b["questions"]:
        texts = [o["text"] for o in q["options"]]
        assert len(texts) == opts and len(set(t.lower() for t in texts)) == opts
        assert sum(o["is_correct"] for o in q["options"]) == 1
    return b


def test_mode_b_repairs_missing_options_and_explanations(client, trainer, gemini):
    script, _ = gemini
    script.append(json.dumps({"title": "Java output", "questions": [
        {"question": 'What does System.out.print(10+"hi"); print?', "correct_answer": "10hi",
         "distractors": ["hi10"], "explanation": ""},                                   # short + no explanation
        {"question": "What is 15% of 200?", "correct_answer": "30", "distractors": ["20", "30", "35", "45"],
         "explanation": "0.15 x 200 = 30"},                                              # contains the answer
        {"question": "", "correct_answer": "x", "distractors": ["y"]},                   # blank -> dropped
        {"question": "Capital of Japan?", "correct_answer": "Tokyo", "distractors": ["Kyoto", "Osaka", "Nagoya"],
         "explanation": "Tokyo is the capital."}]}))
    script.append(json.dumps({"items": [{"id": 0, "distractors": ["10 hi", "Compilation error"],
                                         "explanation": "int + String concatenates: 10hi."}]}))
    script.append(verifier({"System.out": "10hi", "15%": "30", "Japan": "Tokyo"}))
    b = check_set(gen(client, trainer, "Mixed", n=3, opts=4), 3, 4)
    java = b["questions"][0]
    assert {"hi10", "10 hi", "Compilation error"} <= {o["text"] for o in java["options"]}
    assert "concatenates" in java["explanation"]
    pct = b["questions"][1]
    assert [o["text"] for o in pct["options"]].count("30") == 1
    assert b["provider"] == "gemini" and b["repaired"] >= 1


def test_mode_b_keeps_valid_questions_when_later_requests_fail(client, trainer, gemini):
    script, _ = gemini
    script.append(json.dumps({"title": "GK", "questions": [
        {"question": "Largest planet in the Solar System?", "correct_answer": "Jupiter",
         "distractors": ["Saturn", "Neptune", "Earth"], "explanation": "Jupiter is the largest."}]}))
    script.append(verifier({"Largest planet": "Jupiter"}))
    script += [err429("120s"), err429("120s")]         # the requests for the missing questions fail (long wait)
    b = gen(client, trainer, "General knowledge", n=3).json()
    assert len(b["questions"]) == 1 and b["remaining"] == 2 and any("1 of 3" in w for w in b["warnings"])


@pytest.mark.parametrize("opts", [2, 3, 5, 6, 8, 10])
def test_mode_b_all_option_counts(client, trainer, gemini, opts):
    script, _ = gemini
    words = ["Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto", "Ceres", "Eris"]
    script.append(json.dumps({"title": "Planets", "questions": [
        {"question": "Which planet is known as the Red Planet?", "correct_answer": "Mars",
         "distractors": [w for w in words if w != "Mars"][:opts - 1], "explanation": "Iron oxide makes Mars red."}]}))
    script.append(verifier({"Red Planet": "Mars"}))
    check_set(gen(client, trainer, "Planets", n=1, opts=opts), 1, opts)


def test_mode_a_supports_ten_options(client, trainer, gemini):
    script, _ = gemini
    script.append(json.dumps({"distractors": [str(x) for x in (4, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16)]}))
    r = client.post("/api/assessments/ai/distractors", headers=trainer,
                    json={"question": "2+3", "correct_answer": "5", "num_options": 10})
    assert r.status_code == 200, r.text
    assert len(r.json()["options"]) == 10


def test_gemini_schema_drops_size_bounds_but_keeps_field_names():
    schema = {"type": "object", "properties": {
        "title": {"type": "string", "title": "Title", "maxLength": 9},
        "description": {"type": "string"},
        "items": {"type": "array", "maxItems": 30, "minItems": 1, "items": {"type": "string"}}},
        "required": ["title", "items"], "title": "Doc"}
    out = ai._gemini_schema(schema)
    assert set(out["properties"]) == {"title", "description", "items"}
    assert out["required"] == ["title", "items"] and "title" not in out
    assert "maxItems" not in out["properties"]["items"] and "maxLength" not in out["properties"]["title"]


def test_gemma_gets_no_thinking_config_and_400_fix_is_remembered(gemini):
    script, models = gemini
    script += ['{"a": 1}']
    ai._call_gemini([{"role": "user", "content": "hi"}], {"type": "object"}, 0.1, "gemma-4-26b-a4b-it")
    assert models.calls[-1]["config"].thinking_config is None
    script += [errors.ClientError(400, {"error": {"code": 400, "message": "Thinking level is not supported"}}),
               '{"a": 1}', '{"a": 2}']
    ai._call_gemini([{"role": "user", "content": "hi"}], {"type": "object"}, 0.1, "gemini-3.8-flash")
    ai._call_gemini([{"role": "user", "content": "hi"}], {"type": "object"}, 0.1, "gemini-3.8-flash")
    assert len(models.calls) == 4 and models.calls[-1]["config"].thinking_config is None   # no second 400


def test_budget_is_per_model_so_fallback_still_runs(gemini, monkeypatch):
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_max_rpm", 1)
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    script += ['{"ok": true, "message": "1"}', '{"ok": true, "message": "2"}']
    ai.generate_structured("x", Ping)
    r = ai.generate_structured("x", Ping)            # primary's minute budget used: the fallback answers
    assert r.model == "gemini-3.1-flash-lite" and [c["model"] for c in models.calls] == ["gemini-3.8-flash",
                                                                                          "gemini-3.1-flash-lite"]


def test_stalled_call_is_abandoned_at_wall_clock_deadline(gemini, monkeypatch):
    import threading
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_timeout", 0.2)
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    release = threading.Event()
    real = models.generate_content

    def stall(model, contents, config):
        if model == "gemini-3.8-flash":
            release.wait(10)            # a connection that never answers
        return real(model=model, contents=contents, config=config)
    monkeypatch.setattr(models, "generate_content", stall)
    script += ['{"ok": true, "message": "late"}', '{"ok": true, "message": "fallback"}']
    import time as _t
    t = _t.perf_counter()
    r = ai.generate_structured("x", Ping)
    release.set()
    assert r.model == "gemini-3.1-flash-lite" and _t.perf_counter() - t < 5
    assert ai._cooling("gemini-3.8-flash") > 0


def test_sdk_httpx2_timeout_fails_over_instead_of_crashing(gemini, monkeypatch):
    """google-genai ships its own transport (httpx2); its ReadTimeout must not escape as a 500."""
    script, models = gemini
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    Timeout = type("ReadTimeout", (Exception,), {"__module__": "httpx2._exceptions"})
    script += [Timeout("The read operation timed out"), '{"ok": true, "message": "fallback"}']
    r = ai.generate_structured("x", Ping)
    assert r.model == "gemini-3.1-flash-lite" and ai._cooling("gemini-3.8-flash") > 0


def test_busy_models_are_retried_with_backoff(gemini, monkeypatch):
    """Every model 503/504 on the first pass (Google's "high demand"), then one recovers: answered, not failed."""
    script, _ = gemini
    monkeypatch.setattr(ai, "RETRY_ROUNDS", 2)
    pauses = []
    monkeypatch.setattr(ai.time, "sleep", lambda s: pauses.append(s))
    monkeypatch.setattr(get_settings(), "gemini_fallback_models", "gemini-3.1-flash-lite")
    script += [errors.ServerError(503, {"error": {"code": 503}}), errors.ServerError(504, {"error": {"code": 504}}),
               errors.ServerError(503, {"error": {"code": 503}}), '{"ok": true, "message": "hi"}']
    r = ai.generate_structured("x", Ping)
    assert r.data.ok and r.model == "gemini-3.1-flash-lite" and pauses == [1.5]
    # Cooling models are still tried when nothing else is left (the old chain kept only one of them).
    assert ai.gemini_chain() == ["gemini-3.8-flash"] or len(ai.gemini_chain()) == 2


def test_overridden_primary_keeps_the_default_chain_as_fallback(monkeypatch):
    from app.config import DEFAULT_GEMINI_CHAIN, Settings
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)
    s = Settings(AI_PROVIDER="gemini", AI_MODEL="gemini-3.8-flash", GEMINI_API_KEY="x")
    chain = s.resolved_gemini_models
    assert chain[0] == "gemini-3.8-flash"
    assert set(DEFAULT_GEMINI_CHAIN) <= set(chain) and len(chain) == len(set(chain))
