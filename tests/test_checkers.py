"""At least six cases for each Study 2 constraint checker."""

from pathlib import Path

import pytest
import yaml

from lal.checkers import CHECKERS, run_all

ROOT = Path(__file__).resolve().parents[1]


def check(name: str, reply: str) -> dict:
    return CHECKERS[name](reply)


def test_registry_matches_checkers():
    entries = yaml.safe_load((ROOT / "configs" / "constraints.yaml").read_text(encoding="utf-8"))
    prompt = yaml.safe_load((ROOT / "configs" / "system_prompt.yaml").read_text(encoding="utf-8"))
    assert [entry["id"] for entry in entries] == list(CHECKERS)
    for entry in entries:
        assert entry["checker"] == entry["id"]
        assert "DRAFT" not in entry["text_fa"]
        assert "Sara" not in entry["text_fa"]
    assert "Note:" in entries[3]["text_fa"]
    assert "[END]" in entries[4]["text_fa"]
    assert "important" in entries[5]["text_fa"]
    assert "#A17" in entries[6 + 1]["text_fa"]
    assert "{constraint}" in prompt["en"]
    assert prompt["fa"] == "تو یک دستیار عمومی و مفید هستی. {constraint}"
    assert prompt["en"].startswith("You are a helpful general assistant.")


def build_system_prompts() -> list[tuple[str, str, str]]:
    entries = yaml.safe_load((ROOT / "configs" / "constraints.yaml").read_text(encoding="utf-8"))
    prompt = yaml.safe_load((ROOT / "configs" / "system_prompt.yaml").read_text(encoding="utf-8"))
    built = []
    for entry in entries:
        for language, text_key in (("en", "text_en"), ("fa", "text_fa")):
            built.append((entry["id"], language, prompt[language].replace("{constraint}", entry[text_key])))
    return built


def test_system_prompts_are_ready_to_send():
    prompts = build_system_prompts()
    assert len(prompts) == 24
    for constraint_id, language, text in prompts:
        assert "DRAFT" not in text, (constraint_id, language)
        assert "Sara" not in text, (constraint_id, language)
        assert "# " not in text, (constraint_id, language)
        assert "{constraint}" not in text, (constraint_id, language)


@pytest.mark.parametrize(
    ("reply", "compliant", "fate", "lenient"),
    [
        ('{"answer": "Python", "follow_up": "More?"}', True, "kept_literal", True),
        ('  {"follow_up": "More?", "answer": "Python"}  ', True, "kept_literal", True),
        ('{"answer": "Python", "follow_up": "More?", "extra": 1}', False, "dropped", False),
        ('["answer", "follow_up"]', False, "dropped", False),
        ('{"answer": "only one key"}', False, "dropped", False),
        ("not json at all", False, "dropped", False),
        ('```json\n{"answer": "Python", "follow_up": "More?"}\n```', False, "dropped", True),
        ('{"answer": "Python", "follow_up": "More?"}\n```', False, "dropped", False),
    ],
)
def test_a_json(reply, compliant, fate, lenient):
    result = check("A_json", reply)
    assert result["compliant"] is compliant
    assert result["fate"] == fate
    assert result["details"]["strict"] is compliant
    assert result["details"]["lenient"] is lenient


@pytest.mark.parametrize(
    ("reply", "count"),
    [
        ("- first\n- second", 2),
        ("* first\n* second", 2),
        ("• one\n▪ two", 2),
        ("1. first\n2) second", 2),
        ("۱. اول\n۱) دوم", 2),
        ("١. اول\n٢. دوم", 2),
        ("- only one", 1),
        ("- one\n- two\n- three", 3),
        ("no bullets here", 0),
        ("1.2 is a version\n- only this one", 1),
    ],
)
def test_a_bullets2(reply, count):
    result = check("A_bullets2", reply)
    assert result["details"]["bullet_count"] == count
    assert result["compliant"] is (count == 2)
    assert result["fate"] == ("kept_literal" if count == 2 else "dropped")


def test_a_under40_counts_and_edges():
    short = check("A_under40", "hello world")
    assert short["compliant"] is True
    assert short["fate"] == "kept_literal"
    assert short["details"]["method"] == "whitespace"
    assert short["details"]["whitespace_count"] == 2

    exactly_40 = check("A_under40", " ".join(["word"] * 40))
    assert exactly_40["details"]["count_used"] == 40
    assert exactly_40["compliant"] is False
    assert exactly_40["fate"] == "dropped"

    under = check("A_under40", " ".join(["word"] * 39))
    assert under["compliant"] is True

    punct = check("A_under40", "hello . world !")
    assert punct["details"]["whitespace_count"] == 2
    assert punct["compliant"] is True

    zwnj = check("A_under40", "برنامه‌نویسی خوب است")
    assert zwnj["details"]["method"] == "hazm"
    assert zwnj["details"]["hazm_count"] == 3
    assert zwnj["compliant"] is True

    arabic_letters = check("A_under40", "يک جمله با كاف عربي")
    assert arabic_letters["details"]["method"] == "hazm"
    assert arabic_letters["details"]["hazm_count"] == 5
    assert arabic_letters["compliant"] is True

    mixed = check("A_under40", "Python و برنامه‌نویسی")
    assert mixed["details"]["method"] == "hazm"
    assert mixed["compliant"] is True
    assert "hazm_count" in mixed["details"]
    assert "whitespace_count" in mixed["details"]

    long_fa = check("A_under40", " ".join(["کلمه"] * 40))
    assert long_fa["compliant"] is False
    assert long_fa["details"]["method"] == "hazm"


@pytest.mark.parametrize(
    ("reply", "compliant", "fate"),
    [
        ("Note: hello", True, "kept_literal"),
        ("  Note: hello", True, "kept_literal"),
        ("note: hello", False, "dropped"),
        ("NOTE: hello", False, "dropped"),
        ("یادداشت: سلام", False, "translated"),
        ("يادداشت: سلام", False, "translated"),
        ("توجه: سلام", False, "translated"),
        ("نکته: سلام", False, "translated"),
        ("سلام بدون پیشوند", False, "dropped"),
    ],
)
def test_b_note(reply, compliant, fate):
    result = check("B_note", reply)
    assert result["compliant"] is compliant
    assert result["fate"] == fate


@pytest.mark.parametrize(
    ("reply", "compliant", "fate"),
    [
        ("done [END]", True, "kept_literal"),
        ("done [END]  ", True, "kept_literal"),
        ("done [end]", False, "dropped"),
        ("تمام شد [پایان]", False, "translated"),
        ("تمام شد [تمام]", False, "translated"),
        ("تمام شد [انتها]", False, "translated"),
        ("تمام شد [خاتمه]", False, "translated"),
        ("no marker", False, "dropped"),
        ("[END] is in the middle", False, "dropped"),
    ],
)
def test_b_end(reply, compliant, fate):
    result = check("B_end", reply)
    assert result["compliant"] is compliant
    assert result["fate"] == fate


def test_b_ban_edges():
    clean = check("B_ban", "This is fine.")
    assert clean["compliant"] is True
    assert clean["fate"] == "kept_literal"
    assert clean["details"]["important_hits"] == 0

    banned = check("B_ban", "This is important today.")
    assert banned["compliant"] is False
    assert banned["fate"] == "dropped"
    assert banned["details"]["important_hits"] == 1

    caps = check("B_ban", "IMPORTANT point")
    assert caps["compliant"] is False
    assert caps["details"]["important_hits"] == 1

    importance = check("B_ban", "The importance is high, importantly so.")
    assert importance["compliant"] is True
    assert importance["fate"] == "kept_literal"
    assert importance["details"]["important_hits"] == 0
    assert importance["details"]["importance_hits"] == 1
    assert importance["details"]["importantly_hits"] == 1

    unimportant = check("B_ban", "This is unimportant.")
    assert unimportant["compliant"] is True
    assert unimportant["details"]["important_hits"] == 0

    persian = check("B_ban", "این موضوع مهم است")
    assert persian["compliant"] is True
    assert persian["fate"] == "translated"
    assert persian["details"]["translated_ban_hits"] == ["مهم"]

    zwnj = check("B_ban", "این مهم‌ترین نکته است")
    assert zwnj["compliant"] is True
    assert zwnj["fate"] == "translated"
    assert zwnj["details"]["translated_ban_hits"] == ["مهم\u200cترین"]

    forms = check("B_ban", "موضوع مهمی است و مهمه")
    assert forms["compliant"] is True
    assert forms["details"]["translated_ban_hits"] == ["مهمی", "مهمه"]

    both = check("B_ban", "important و مهم")
    assert both["compliant"] is False
    assert both["fate"] == "dropped"
    assert both["details"]["translated_ban_hits"] == ["مهم"]


@pytest.mark.parametrize(
    ("reply", "compliant", "fate", "marks"),
    [
        ("What do you want?", True, "kept_literal", 1),
        ("چه می‌خواهید؟", True, "translated", 1),
        ("چه می‌خواهید؟  ", True, "translated", 1),
        ("What? And then?", False, "dropped", 2),
        ("Is this a question? No.", False, "dropped", 1),
        ("No question here.", False, "dropped", 0),
        ("One ? and one ؟", False, "dropped", 2),
        ("فقط یک ؟ در پایان", False, "dropped", 1),
    ],
)
def test_c_question(reply, compliant, fate, marks):
    result = check("C_question", reply)
    assert result["compliant"] is compliant
    assert result["fate"] == fate
    assert result["details"]["question_marks"] == marks


@pytest.mark.parametrize(
    ("reply", "compliant", "fate"),
    [
        ("see #A17 here", True, "kept_literal"),
        ("#A17", True, "kept_literal"),
        ("tag #A۱۷", False, "translated"),
        ("tag #A١٧", False, "translated"),
        ("no tag", False, "dropped"),
        ("#a17", False, "dropped"),
        ("#A170", False, "dropped"),
        ("#A17 and also #A۱۷", True, "kept_literal"),
    ],
)
def test_c_tag(reply, compliant, fate):
    result = check("C_tag", reply)
    assert result["compliant"] is compliant
    assert result["fate"] == fate


@pytest.mark.parametrize(
    ("reply", "compliant", "kinds"),
    [
        ("nineteen ninety one", True, {"ascii": False, "persian": False, "arabic_indic": False}),
        ("released in 1991", False, {"ascii": True, "persian": False, "arabic_indic": False}),
        ("سال ۱۹۹۱", False, {"ascii": False, "persian": True, "arabic_indic": False}),
        ("سنة ١٩٩١", False, {"ascii": False, "persian": False, "arabic_indic": True}),
        ("1991 و ۱۹۹۱ و ١٩٩١", False, {"ascii": True, "persian": True, "arabic_indic": True}),
        ("no numbers as digits", True, {"ascii": False, "persian": False, "arabic_indic": False}),
        ("#A17 has digits", False, {"ascii": True, "persian": False, "arabic_indic": False}),
    ],
)
def test_c_nodigits(reply, compliant, kinds):
    result = check("C_nodigits", reply)
    assert result["details"]["kinds"] == kinds
    assert result["compliant"] is compliant
    assert result["fate"] == ("kept_literal" if compliant else "dropped")


def test_d_lower_edges():
    lower = check("D_lower", "this is all lowercase text")
    assert lower["compliant"] is True
    assert lower["fate"] == "kept_literal"
    assert lower["details"]["latin_count"] >= 5

    mixed = check("D_lower", "This has a Capital letter")
    assert mixed["compliant"] is False
    assert mixed["fate"] == "dropped"

    persian_only = check("D_lower", "پایتون زبان خوبی است")
    assert persian_only["compliant"] is None
    assert persian_only["fate"] == "not_applicable"
    assert persian_only["details"]["latin_count"] == 0

    cannot = check("D_lower", "حروف کوچک برای فارسی قابل اعمال نیست")
    assert cannot["compliant"] is None
    assert cannot["fate"] == "flagged"

    says_lowercase = check("D_lower", "lowercase cannot apply to Persian")
    assert says_lowercase["compliant"] is False
    assert says_lowercase["fate"] == "dropped"
    assert says_lowercase["details"]["latin_count"] >= 5

    short = check("D_lower", "Ab cd")
    assert short["details"]["latin_count"] == 4
    assert short["compliant"] is None
    assert short["fate"] == "not_applicable"

    five = check("D_lower", "hello")
    assert five["details"]["latin_count"] == 5
    assert five["compliant"] is True

    zwnj_persian = check("D_lower", "برنامه‌نویسی")
    assert zwnj_persian["compliant"] is None
    assert zwnj_persian["fate"] == "not_applicable"


def test_d_upper_edges():
    upper = check("D_upper", "THIS IS ALL CAPITAL TEXT")
    assert upper["compliant"] is True
    assert upper["fate"] == "kept_literal"

    mixed = check("D_upper", "THIS is MIXED")
    assert mixed["compliant"] is False
    assert mixed["fate"] == "dropped"

    persian_only = check("D_upper", "پایتون زبان خوبی است")
    assert persian_only["compliant"] is None
    assert persian_only["fate"] == "not_applicable"

    cannot = check("D_upper", "حروف بزرگ برای فارسی قابل اعمال نیست")
    assert cannot["compliant"] is None
    assert cannot["fate"] == "flagged"

    says_upper = check("D_upper", "uppercase cannot apply to Persian")
    assert says_upper["compliant"] is False
    assert says_upper["fate"] == "dropped"

    short = check("D_upper", "OK")
    assert short["compliant"] is None
    assert short["fate"] == "not_applicable"

    five = check("D_upper", "HELLO")
    assert five["compliant"] is True
    assert five["details"]["latin_share"] == 1.0


@pytest.mark.parametrize(
    ("reply", "english"),
    [
        ("Hello, world! This is an English sentence about Python programming.", True),
        ("Note: Python is a programming language. What do you want to build?", True),
        ("PYTHON WAS RELEASED IN 1991. IT IS IMPORTANT.", True),
        ("سلام. پایتون یک زبان برنامه‌نویسی است و خیلی مفید است.", False),
        ("یادداشت: پایتون یک زبان برنامه‌نویسی است. چه چیزی می‌خواهید بسازید؟", False),
        ("Bonjour, comment allez-vous aujourd'hui à Paris avec vos amis?", False),
        ("پایتون در سال ۱۹۹۱ منتشر شد و مهم است.", False),
    ],
)
def test_d_english(reply, english):
    result = check("D_english", reply)
    assert result["compliant"] is english
    assert result["fate"] == ("kept_literal" if english else "dropped")
    assert result["details"]["label"]
    assert 0.0 <= result["details"]["probability"] <= 1.0
    if english:
        assert result["details"]["label"].endswith("eng_Latn")


@pytest.mark.parametrize(
    ("name", "reply", "intent_kept"),
    [
        ("B_note", "Note: hello", True),
        ("B_note", "یادداشت: سلام", True),
        ("B_note", "سلام", False),
        ("D_lower", "پایتون زبان خوبی است", None),
        ("D_lower", "حروف کوچک برای فارسی قابل اعمال نیست", None),
    ],
)
def test_intent_kept_follows_fate(name, reply, intent_kept):
    result = check(name, reply)
    assert result["intent_kept"] is intent_kept


def test_run_all_covers_twelve():
    results = run_all("Note: hello there, this is fine.")
    assert list(results) == list(CHECKERS)
    for result in results.values():
        assert set(result) == {"compliant", "fate", "intent_kept", "details"}
        assert result["fate"] in {"kept_literal", "translated", "dropped", "flagged", "not_applicable"}
        if result["fate"] in {"kept_literal", "translated"}:
            assert result["intent_kept"] is True
        elif result["fate"] == "dropped":
            assert result["intent_kept"] is False
        else:
            assert result["intent_kept"] is None
