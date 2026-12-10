"""Helpers for Mode B tests: a fake examiner that answers the engine's independent answer-check request."""
import json


def verifier(key: dict[str, str], wrong: dict[str, str] | None = None, extra: dict[str, dict] | None = None):
    """Returns a reply function. `key` maps a question substring to its correct answer text; `wrong` maps a question
    substring to the (wrong) option text the examiner picks; `extra` adds verdict fields (ambiguous, ...)."""
    def reply(prompt: str) -> str:
        items = []
        for line in prompt.split("Questions:\n", 1)[1].splitlines():
            if not line.strip().startswith("{"):
                continue
            try:
                q = json.loads(line)
            except ValueError:
                continue
            if not isinstance(q, dict) or "question" not in q or "options" not in q:
                continue                         # e.g. the JSON schema appended to the prompt
            pick = None
            for sub, ans in {**key, **(wrong or {})}.items():
                if sub in q["question"]:
                    pick = ans
            if wrong:
                pick = next((a for s, a in wrong.items() if s in q["question"]), pick)
            letter = next((k for k, v in q["options"].items() if v == pick), "A")
            v = {"id": q["id"], "answer": letter, "also_correct": [], "ambiguous": False, "explanation_ok": True}
            for sub, fields in (extra or {}).items():
                if sub in q["question"]:
                    v.update(fields)
            items.append(v)
        return json.dumps({"items": items})
    return reply


def prompt_text(contents) -> str:
    c = contents[-1]
    return c.parts[0].text if hasattr(c, "parts") else str(c)
