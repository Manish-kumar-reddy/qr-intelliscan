"""Mode A (AI-assisted) distractors: short/long questions, exact N-1 options, no duplicates, answer preserved."""
import json
from collections import Counter

import pytest

from app.config import get_settings
from app.services import ai


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_provider", "ollama")
    replies: list[str] = []
    seen: list[str] = []

    def _call(messages, schema, temperature, route=None):
        seen.append(messages[-1]["content"])
        return replies.pop(0)
    monkeypatch.setattr(ai, "_call_provider", _call)
    return replies, seen


def post(client, h, question, answer, n=4):
    return client.post("/api/assessments/ai/distractors", headers=h,
                       json={"question": question, "correct_answer": answer, "num_options": n})


def assert_options(r, answer, n):
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["distractors"]) == n - 1 and len(d["options"]) == n
    assert [o["text"] for o in d["options"] if o["is_correct"]] == [answer]           # kept verbatim, exactly once
    keys = [o["text"].strip().lower() for o in d["options"]]
    assert len(set(keys)) == n
    return d


def test_short_math_question_single_char_answer(client, trainer, fake_ai):
    replies, seen = fake_ai
    d = assert_options(post(client, trainer, "2+3", "5"), "5", 4)
    assert sorted(d["distractors"]) == ["4", "6", "7"]
    assert seen == [] and d["provider"] == "local"          # plain arithmetic never needs the external AI
    replies.append(json.dumps({"distractors": ["6", "4", "7"]}))
    assert_options(post(client, trainer, "How many sides does a pentagon have?", "5"), "5", 4)
    assert "pentagon" in seen[0] and "single number" in seen[0]


@pytest.mark.parametrize("question,answer,reply", [
    ("√49", "7", ["6", "8", "49"]),
    ("Capital of France?", "Paris", ["Lyon", "Marseille", "Nice"]),
    ("Python keyword to define a function", "def", ["func", "function", "lambda"]),
    ("What does `len('abc')` return?", "3", ["2", "4", "TypeError"]),
    ("In a relational database, which normal form removes transitive dependencies between non-key "
     "attributes so that every non-key attribute depends only on the primary key?", "Third normal form (3NF)",
     ["Second normal form (2NF)", "First normal form (1NF)", "Boyce–Codd normal form (BCNF)"]),
])
def test_math_code_general_and_long_questions(client, trainer, fake_ai, question, answer, reply):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": reply}))
    assert_options(post(client, trainer, question, answer), answer, 4)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_exactly_n_minus_one_for_every_option_count(client, trainer, fake_ai, n):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["a1", "b2", "c3", "d4", "e5", "f6", "g7"]}))   # more than needed
    assert_options(post(client, trainer, "Pick one", "z", n), "z", n)


def test_duplicates_and_correct_answer_are_filtered_out(client, trainer, fake_ai):
    replies, _ = fake_ai
    # "5.0" and " 5 " equal the answer numerically; "6"/"06" are duplicates of each other; blanks dropped.
    replies.append(json.dumps({"distractors": ["5.0", " 5 ", "6", "06", "", "4", "7"]}))
    d = assert_options(post(client, trainer, "2+3", "5"), "5", 4)
    assert d["distractors"] == ["6", "4", "7"]


def test_numeric_answers_get_numeric_distractors_only(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += [json.dumps({"distractors": ["abc123", "√81", "8", "0+9"]}), json.dumps({"distractors": ["nine"]})]
    d = assert_options(post(client, trainer, "√81", "9"), "9", 4)
    assert d["distractors"][0] == "8" and all(x.lstrip("-").replace(".", "").isdigit() for x in d["distractors"])
    replies += [json.dumps({"distractors": ["2+3", "6", "4"]}), json.dumps({"distractors": ["7"]})]  # question repeat dropped
    assert "2+3" not in post(client, trainer, "2+3", "5").json()["distractors"]


def test_text_duplicates_trigger_a_retry(client, trainer, fake_ai):
    replies, seen = fake_ai
    replies += [json.dumps({"distractors": ["Lyon", "lyon", "PARIS"]}),
                json.dumps({"distractors": ["Lyon", "Nice", "Lille"]})]
    assert_options(post(client, trainer, "Capital of France?", "Paris"), "Paris", 4)
    assert len(seen) == 2 and "duplicate" in seen[1] and "same as the correct answer" in seen[1]


def test_numeric_answers_are_topped_up_when_ai_falls_short(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += [json.dumps({"distractors": ["5", "6"]}), json.dumps({"distractors": ["6", "6"]})]
    d = assert_options(post(client, trainer, "How many sides does a pentagon have?", "5", n=5), "5", 5)
    assert d["topped_up"] == 3 and d["distractors"][0] == "6"


def test_correct_position_is_randomised(client, trainer, fake_ai):
    replies, _ = fake_ai
    positions = Counter()
    for _ in range(40):
        replies.append(json.dumps({"distractors": ["6", "4", "7"]}))
        opts = post(client, trainer, "2+3", "5").json()["options"]
        positions[[o["is_correct"] for o in opts].index(True)] += 1
    assert len(positions) >= 3   # p(<3 distinct positions in 40 draws) is negligible


def test_validation_of_inputs(client, trainer, fake_ai, student):
    for q, a in (("", "5"), ("   ", "5"), ("2+3", ""), ("2+3", "   ")):
        assert post(client, trainer, q, a).status_code == 422
    assert post(client, student, "2+3", "5").status_code == 403


def test_short_ai_assisted_question_saves_with_timer(client, trainer):
    body = {"title": "Short questions", "questions": [
        {"text": "2+3", "source": "ai_assisted", "time_limit_s": 23,
         "options": [{"text": "6"}, {"text": "5", "is_correct": True}, {"text": "4"}, {"text": "7"}]}]}
    r = client.post("/api/assessments", headers=trainer, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["questions"][0]["time_limit_s"] == 23 and r.json()["questions"][0]["text"] == "2+3"
    dup = {"title": "Dup", "questions": [{"text": "2+3", "options": [{"text": "5", "is_correct": True}, {"text": "5.0"}]}]}
    assert client.post("/api/assessments", headers=trainer, json=dup).status_code == 422


# --------------------------------------------------------------------------- question-type aware quality
from app.services.distractors import classify  # noqa: E402


@pytest.mark.parametrize("question,answer,kind,lang", [
    ('System.out.print(10+"hi"); What does it print?', "10hi", "code_output", "Java"),
    ("int x = 7 / 2; System.out.println(x);", "3", "code_output", "Java"),
    ('print(3 * "ab")', "ababab", "code_output", "Python"),
    ("What is the output of print(len([1, 2, 3]))?", "3", "code_output", "Python"),
    ('console.log(1 + "2")', "12", "code_output", "JavaScript"),
    ("2+3", "5", "numeric", None),
    ("Perimeter of a 3 cm square?", "12 cm", "numeric", None),
    ("Is Python dynamically typed?", "True", "boolean", None),
    ("Capital of Japan?", "Tokyo", "conceptual", None),
    ("Which Python keyword defines a function?", "def", "conceptual", None),
])
def test_question_type_is_understood_first(question, answer, kind, lang):
    p = classify(question, answer)
    assert (p.kind, p.language) == (kind, lang)


def test_java_output_question_gets_outputs_not_code(client, trainer, fake_ai):
    replies, seen = fake_ai
    # A weak model's typical first answer: source-code variants instead of outputs.
    replies += [json.dumps({"distractors": ['"hi"+10', 'System.out.print("10hi");', "hi10", "10 + hi"]}),
                json.dumps({"distractors": ["10 hi", "Compilation error", "Runtime exception"]})]
    d = assert_options(post(client, trainer, 'System.out.print(10+"hi"); What does it print?', "10hi"), "10hi", 4)
    assert d["kind"] == "code_output" and d["language"] == "Java" and d["kind_label"] == "Java output question"
    assert sorted(d["distractors"]) == sorted(["hi10", "10 hi", "Compilation error"])
    assert "Java output question" in seen[0] and "NEVER return source code" in seen[0]
    assert "source code, not an output" in seen[1]               # the model is told exactly what was wrong


def test_java_output_falls_back_to_output_variants(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += [json.dumps({"distractors": ['"hi"+10', "String s = 10+hi;"]}),
                json.dumps({"distractors": ["System.out.print(hi10);"]})]
    d = assert_options(post(client, trainer, 'System.out.print(10+"hi"); What does it print?', "10hi"), "10hi", 4)
    assert d["distractors"] == ["hi10", "10 hi", "Compilation error"]   # the expected Java outputs
    assert d["topped_up"] == 3


def test_python_output_question_strips_quotes_and_limits_errors(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["'ab3'", "Output: ab ab ab", "TypeError", "SyntaxError", "6"]}))
    d = assert_options(post(client, trainer, 'print(3 * "ab")', "ababab"), "ababab", 4)
    assert d["distractors"] == ["ab3", "ab ab ab", "TypeError"]          # one error outcome, no quotes/prefix


def test_numeric_output_in_code_keeps_numbers_and_one_error(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["3.5", "len(x)", "4", "ArithmeticException"]}))
    d = assert_options(post(client, trainer, "int x = 7 / 2; System.out.println(x);", "3"), "3", 4)
    assert d["distractors"] == ["3.5", "4", "ArithmeticException"]


def test_units_are_kept_consistent(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["9cm", "twelve", "12 m", "6 cm", "16 cm"]}))
    d = assert_options(post(client, trainer, "Perimeter of a 3 cm square?", "12 cm"), "12 cm", 4)
    assert d["distractors"] == ["9 cm", "6 cm", "16 cm"]


def test_conceptual_rejects_restatements_and_fillers(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["3NF", "Third normal form", "None of the above",
                                               "Second normal form (2NF)", "First normal form (1NF)",
                                               "Boyce-Codd normal form (BCNF)"]}))
    d = assert_options(post(client, trainer, "Which normal form removes transitive dependencies?",
                            "Third normal form (3NF)"), "Third normal form (3NF)", 4)
    assert d["distractors"] == ["Second normal form (2NF)", "First normal form (1NF)", "Boyce-Codd normal form (BCNF)"]
    assert any("restates" in r for r in d["rejected"]) and any("filler" in r for r in d["rejected"])


def test_boolean_question_includes_the_opposite(client, trainer, fake_ai):
    replies, _ = fake_ai
    d = assert_options(post(client, trainer, "Is Python dynamically typed?", "True", n=2), "True", 2)
    assert d["distractors"] == ["False"]                     # decided by rules, no model call needed
    replies.append(json.dumps({"distractors": ["true", "Sometimes", "Only in Python 2"]}))
    d = assert_options(post(client, trainer, "Is Python dynamically typed?", "True", n=4), "True", 4)
    assert d["distractors"] == ["False", "Sometimes", "Only in Python 2"]


def test_equivalent_outputs_and_long_errors(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies.append(json.dumps({"distractors": ["class 'float'", "<<class 'float'>']} -> {", "class 'int'",
                                               "TypeError: unsupported operand type(s)", "<class 'str'>"]}))
    d = assert_options(post(client, trainer, "What is the output of print(type(5/2))?", "<class 'float'>"),
                       "<class 'float'>", 4)
    assert d["distractors"] == ["<class 'int'>", "TypeError", "<class 'str'>"]


def test_java_concatenation_order_variant(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += [json.dumps({"distractors": ["1 + 2 + 3"]}), json.dumps({"distractors": ["x"]})]
    d = assert_options(post(client, trainer, 'System.out.println(1 + 2 + "3");', "33"), "33", 4)
    assert d["distractors"][0] == "123" and "Compilation error" in d["distractors"]


def test_conceptual_without_enough_valid_options_is_a_clear_error(client, trainer, fake_ai):
    replies, _ = fake_ai
    replies += [json.dumps({"distractors": ["Tokyo", "tokyo"]}), json.dumps({"distractors": ["Tokyo, Japan"]})]
    r = post(client, trainer, "Capital of Japan?", "Tokyo")
    assert r.status_code == 422
