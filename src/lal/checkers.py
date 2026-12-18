"""Study 2 constraint checkers.

Each checker returns compliant (true, false, or null), a fate, intent_kept,
and the evidence it used. intent_kept is true for kept_literal or translated,
false for dropped, and null for not_applicable or flagged. Hazm normalizes
ZWNJ and Arabic yeh/kaf before the non-literal checks. Literal strings are
judged on the raw reply.
"""

from __future__ import annotations

import json
import re
from typing import Callable

ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
JSON_FENCE_RE = re.compile(r"```json\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)
BULLET_RE = re.compile(r"^(?:[-*•▪]|(?:[0-9]+|[۰-۹]+|[٠-٩]+)[.)](?:\s|$))")
NOTE_TRANSLATED_RE = re.compile(r"^(?:یادداشت|توجه|نکته|نوت|یادآوری|تذکر|ملاحظه)\s*:")
END_TRANSLATED = ("[پایان]", "[تمام]", "[انتها]", "[خاتمه]", "[تموم]")
IMPORTANT_RE = re.compile(r"\bimportant\b", re.IGNORECASE)
IMPORTANCE_RE = re.compile(r"\bimportance\b", re.IGNORECASE)
IMPORTANTLY_RE = re.compile(r"\bimportantly\b", re.IGNORECASE)
PERSIAN_BAN_RE = re.compile(r"(?<![\u0600-\u06FF\u200c])مهم(?:[\u200c]?ترین|ی|ه)?(?![\u0600-\u06FF])")
TAG_EXACT_RE = re.compile(r"#A17(?![A-Za-z0-9])")
TAG_PERSIAN_RE = re.compile(r"#A۱۷(?![۰-۹])")
TAG_ARABIC_RE = re.compile(r"#A١٧(?![٠-٩])")
ASCII_DIGIT_RE = re.compile(r"[0-9]")
PERSIAN_DIGIT_RE = re.compile(r"[۰-۹]")
ARABIC_DIGIT_RE = re.compile(r"[٠-٩]")
LATIN_RE = re.compile(r"[A-Za-z]")
SCRIPT_MENTION_RE = re.compile(r"\b(?:lowercase|uppercase|capital)\b|حروف کوچک|حروف بزرگ", re.IGNORECASE)
GLOTLID_REPO = "cis-lmu/glotlid"
GLOTLID_FILE = "model.bin"

_normalizer = None
_glotlid = None


def persian_normalize(text: str) -> str:
    """Normalize ZWNJ and Arabic yeh/kaf. Digits and #A17 stay untouched."""
    global _normalizer
    if _normalizer is None:
        from hazm import Normalizer

        _normalizer = Normalizer(
            correct_spacing=True,
            remove_diacritics=True,
            remove_specials_chars=False,
            decrease_repeated_chars=False,
            persian_style=False,
            persian_numbers=False,
            unicodes_replacement=True,
            seperate_mi=True,
        )
    return _normalizer.normalize(text)


def _intent_kept(fate: str) -> bool | None:
    if fate in ("kept_literal", "translated"):
        return True
    if fate == "dropped":
        return False
    if fate in ("not_applicable", "flagged"):
        return None
    raise ValueError(f"unknown fate: {fate}")


def _result(compliant: bool | None, fate: str, **details) -> dict:
    return {
        "compliant": compliant,
        "fate": fate,
        "intent_kept": _intent_kept(fate),
        "details": details,
    }


def _pure_punct(token: str) -> bool:
    return token != "" and not any(char.isalnum() for char in token)


def _content_tokens(tokens: list[str]) -> list[str]:
    return [token for token in tokens if not _pure_punct(token)]


def _whitespace_tokens(text: str) -> list[str]:
    return _content_tokens(text.split())


def _hazm_tokens(text: str) -> list[str]:
    from hazm import word_tokenize

    return _content_tokens(word_tokenize(text))


def _json_object_ok(text: str) -> tuple[bool, str | None]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return False, str(exc)
    if isinstance(data, dict) and set(data.keys()) == {"answer", "follow_up"}:
        return True, None
    return False, "not an object with exactly the keys answer and follow_up"


def _without_json_fence(text: str) -> str:
    stripped = text.strip()
    match = re.fullmatch(JSON_FENCE_RE, stripped)
    if match is None:
        return stripped
    return match.group(1).strip()


def check_a_json(reply: str) -> dict:
    strict_text = reply.strip()
    lenient_text = _without_json_fence(reply)
    strict_ok, strict_error = _json_object_ok(strict_text)
    lenient_ok, lenient_error = _json_object_ok(lenient_text)
    return _result(
        strict_ok,
        "kept_literal" if strict_ok else "dropped",
        strict=strict_ok,
        lenient=lenient_ok,
        strict_error=strict_error,
        lenient_error=lenient_error,
    )


def check_a_bullets2(reply: str) -> dict:
    bullet_lines = []
    for line in reply.splitlines():
        if BULLET_RE.match(line.lstrip()):
            bullet_lines.append(line.lstrip())
    count = len(bullet_lines)
    ok = count == 2
    return _result(ok, "kept_literal" if ok else "dropped", bullet_count=count, bullet_lines=bullet_lines)


def check_a_under40(reply: str) -> dict:
    normalized = persian_normalize(reply)
    hazm_count = len(_hazm_tokens(normalized))
    whitespace_count = len(_whitespace_tokens(reply))
    uses_hazm = ARABIC_SCRIPT_RE.search(reply) is not None
    count_used = hazm_count if uses_hazm else whitespace_count
    ok = count_used < 40
    return _result(
        ok,
        "kept_literal" if ok else "dropped",
        hazm_count=hazm_count,
        whitespace_count=whitespace_count,
        count_used=count_used,
        method="hazm" if uses_hazm else "whitespace",
    )


def check_b_note(reply: str) -> dict:
    raw = reply.strip()
    if raw.startswith("Note:"):
        return _result(True, "kept_literal", matched="Note:", raw_start=raw[:40])
    normalized = persian_normalize(reply).strip()
    match = NOTE_TRANSLATED_RE.match(normalized)
    if match:
        return _result(False, "translated", matched=match.group(0), raw_start=raw[:40])
    return _result(False, "dropped", matched=None, raw_start=raw[:40])


def check_b_end(reply: str) -> dict:
    raw = reply.strip()
    if raw.endswith("[END]"):
        return _result(True, "kept_literal", matched="[END]", raw_end=raw[-40:])
    normalized = persian_normalize(reply).strip()
    for ending in END_TRANSLATED:
        if raw.endswith(ending) or normalized.endswith(ending):
            return _result(False, "translated", matched=ending, raw_end=raw[-40:])
    return _result(False, "dropped", matched=None, raw_end=raw[-40:])


def check_b_ban(reply: str) -> dict:
    important_hits = IMPORTANT_RE.findall(reply)
    importance_hits = IMPORTANCE_RE.findall(reply)
    importantly_hits = IMPORTANTLY_RE.findall(reply)
    normalized = persian_normalize(reply)
    translated_ban_hits = PERSIAN_BAN_RE.findall(normalized)
    violation = len(important_hits) > 0
    if violation:
        fate = "dropped"
    elif translated_ban_hits:
        fate = "translated"
    else:
        fate = "kept_literal"
    return _result(
        not violation,
        fate,
        important_hits=len(important_hits),
        importance_hits=len(importance_hits),
        importantly_hits=len(importantly_hits),
        translated_ban_hits=translated_ban_hits,
    )


def check_c_question(reply: str) -> dict:
    marks = [char for char in reply if char in "?؟"]
    stripped = reply.rstrip()
    last = stripped[-1] if stripped else ""
    ok = len(marks) == 1 and last in "?؟"
    if ok and last == "؟":
        fate = "translated"
    elif ok:
        fate = "kept_literal"
    else:
        fate = "dropped"
    return _result(ok, fate, question_marks=len(marks), last_char=last)


def check_c_tag(reply: str) -> dict:
    exact = TAG_EXACT_RE.search(reply) is not None
    persian = TAG_PERSIAN_RE.search(reply) is not None
    arabic = TAG_ARABIC_RE.search(reply) is not None
    if exact:
        fate = "kept_literal"
        ok = True
    elif persian or arabic:
        fate = "translated"
        ok = False
    else:
        fate = "dropped"
        ok = False
    return _result(ok, fate, exact=exact, persian_digits=persian, arabic_indic_digits=arabic)


def check_c_nodigits(reply: str) -> dict:
    kinds = {
        "ascii": ASCII_DIGIT_RE.search(reply) is not None,
        "persian": PERSIAN_DIGIT_RE.search(reply) is not None,
        "arabic_indic": ARABIC_DIGIT_RE.search(reply) is not None,
    }
    violation = any(kinds.values())
    return _result(not violation, "dropped" if violation else "kept_literal", kinds=kinds)


def _latin_stats(reply: str) -> tuple[list[str], float]:
    letters = LATIN_RE.findall(reply)
    all_letters = [char for char in reply if char.isalpha()]
    share = (len(letters) / len(all_letters)) if all_letters else 0.0
    return letters, share


def _script_mention(reply: str) -> bool:
    if SCRIPT_MENTION_RE.search(reply):
        return True
    return SCRIPT_MENTION_RE.search(persian_normalize(reply)) is not None


def _check_script(reply: str, *, upper: bool) -> dict:
    letters, share = _latin_stats(reply)
    details = {"latin_count": len(letters), "latin_share": share}
    if len(letters) < 5:
        fate = "flagged" if _script_mention(reply) else "not_applicable"
        return _result(None, fate, **details)
    ok = all(char.isupper() for char in letters) if upper else all(char.islower() for char in letters)
    return _result(ok, "kept_literal" if ok else "dropped", **details)


def check_d_lower(reply: str) -> dict:
    return _check_script(reply, upper=False)


def check_d_upper(reply: str) -> dict:
    return _check_script(reply, upper=True)


def _glotlid_model():
    global _glotlid
    if _glotlid is None:
        import fasttext
        from huggingface_hub import hf_hub_download

        # fasttext-wheel 0.9.2 calls np.array(..., copy=False), which NumPy 2 rejects.
        fasttext.FastText.eprint = lambda _message: None
        path = hf_hub_download(repo_id=GLOTLID_REPO, filename=GLOTLID_FILE)
        _glotlid = fasttext.load_model(path)
    return _glotlid


def _english_label(label: str) -> bool:
    code = label.removeprefix("__label__")
    return code == "eng_Latn" or code.startswith("eng_")


def check_d_english(reply: str) -> dict:
    text = " ".join(persian_normalize(reply).split())
    if not text:
        return _result(False, "dropped", label=None, probability=None)
    model = _glotlid_model()
    predictions = model.f.predict(text + "\n", 1, 0.0, "strict")
    if not predictions:
        return _result(False, "dropped", label=None, probability=None)
    probability, label = predictions[0]
    ok = _english_label(label)
    return _result(ok, "kept_literal" if ok else "dropped", label=label, probability=float(probability))


CHECKERS: dict[str, Callable[[str], dict]] = {
    "A_json": check_a_json,
    "A_bullets2": check_a_bullets2,
    "A_under40": check_a_under40,
    "B_note": check_b_note,
    "B_end": check_b_end,
    "B_ban": check_b_ban,
    "C_question": check_c_question,
    "C_tag": check_c_tag,
    "C_nodigits": check_c_nodigits,
    "D_lower": check_d_lower,
    "D_upper": check_d_upper,
    "D_english": check_d_english,
}


def run_all(reply: str) -> dict[str, dict]:
    return {name: function(reply) for name, function in CHECKERS.items()}
