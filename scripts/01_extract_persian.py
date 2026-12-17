"""Step 1: stream WildChat-1M and extract Persian-candidate conversations.

User turns only are labelled with a script heuristic. Arabic-script
characters are code points in Unicode 0600–06FF, 0750–077F, FB50–FDFF, and
FE70–FEFF. Latin letters are A–Z/a–z and other Latin-script letters. The
ratio is arabic / (arabic + latin). A turn is "fa" when the ratio is at
least FA_SCRIPT_RATIO (0.8), "en" when it is at most 0.2, "mixed" between
those cuts, and "none" when the turn has neither. A conversation is kept
when its language field is Persian, or when any user turn contains پ، چ، ژ،
or گ. has_switch is true when, after "none" and "mixed" labels are dropped,
two consecutive remaining user turns differ (fa vs en).
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from pathlib import Path

from datasets import load_dataset, load_dataset_builder
from tqdm import tqdm

DATASET_ID = "allenai/WildChat-1M"
SPLIT = "train"

# Share of Arabic-script characters at or above which a user turn is "fa".
# The English cut is the complement, 0.2.
FA_SCRIPT_RATIO = 0.8
_RATIO_SCALE = 10
_FA_CUT = round(FA_SCRIPT_RATIO * _RATIO_SCALE)  # 8 of 10
_EN_CUT = round((1.0 - FA_SCRIPT_RATIO) * _RATIO_SCALE)  # 2 of 10

# Inclusive Unicode ranges for Arabic script, as specified for this step.
_ARABIC_RANGES = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)

_PERSIAN_SPECIFIC = frozenset("پچژگ")

_KEEP_COLUMNS = (
    "conversation_hash",
    "language",
    "model",
    "toxic",
    "redacted",
    "conversation",
)

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PERSIAN_PATH = RAW_DIR / "wildchat_persian_labelled.jsonl"
OTHER_PATH = RAW_DIR / "wildchat_other_with_persian_turns.jsonl"
COUNTS_PATH = ROOT / "results" / "step01_counts.json"


def _is_arabic_script(code: int) -> bool:
    return any(start <= code <= end for start, end in _ARABIC_RANGES)


def _is_latin_letter(ch: str, code: int) -> bool:
    if 65 <= code <= 90 or 97 <= code <= 122:
        return True
    if code < 0x00C0:
        return False
    if not (
        0x00C0 <= code <= 0x024F
        or 0x1E00 <= code <= 0x1EFF
        or 0x2C60 <= code <= 0x2C7F
        or 0xA720 <= code <= 0xA7FF
        or 0xAB30 <= code <= 0xAB6F
    ):
        return False
    return unicodedata.category(ch)[0] == "L"


def _as_text(content: object) -> str:
    """None and non-strings contribute no characters and do not raise."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return str(content)


def script_label(content: object) -> str:
    """Label one user turn fa, en, mixed, or none."""
    text = _as_text(content)
    arabic = 0
    latin = 0
    for ch in text:
        code = ord(ch)
        if _is_arabic_script(code):
            arabic += 1
        elif _is_latin_letter(ch, code):
            latin += 1
    total = arabic + latin
    if total == 0:
        return "none"
    scaled = arabic * _RATIO_SCALE
    if scaled >= total * _FA_CUT:
        return "fa"
    if scaled <= total * _EN_CUT:
        return "en"
    return "mixed"


def contains_persian_specific(content: object) -> bool:
    text = _as_text(content)
    return any(ch in _PERSIAN_SPECIFIC for ch in text)


def has_language_switch(labels: list[str]) -> bool:
    """True if two consecutive fa/en user turns differ after dropping the rest."""
    kept = [label for label in labels if label in ("fa", "en")]
    return any(left != right for left, right in zip(kept, kept[1:]))


def _as_bool(value: object) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _clean_conversation(turns: object) -> list[dict[str, object]]:
    if not turns:
        return []
    cleaned = []
    for turn in turns:
        if not isinstance(turn, dict):
            cleaned.append({"role": None, "content": None})
            continue
        content = turn.get("content")
        if content is not None and not isinstance(content, str):
            content = str(content)
        cleaned.append({"role": turn.get("role"), "content": content})
    return cleaned


def _user_turn_stats(turns: object) -> tuple[list[str], int, bool]:
    """Return script labels, user-turn count, and whether any user turn has پچژگ."""
    labels: list[str] = []
    found_specific = False
    if not turns:
        return labels, 0, False
    for turn in turns:
        if not isinstance(turn, dict) or turn.get("role") != "user":
            continue
        content = turn.get("content")
        labels.append(script_label(content))
        if not found_specific and contains_persian_specific(content):
            found_specific = True
    return labels, len(labels), found_specific


def _record(row: dict, labels: list[str]) -> tuple[dict, bool]:
    switch = has_language_switch(labels)
    record = {
        "conversation_hash": row.get("conversation_hash"),
        "language": row.get("language"),
        "model": row.get("model"),
        "n_user_turns": len(labels),
        "toxic": _as_bool(row.get("toxic")),
        "redacted": _as_bool(row.get("redacted")),
        "user_script_labels": labels,
        "has_switch": switch,
        "has_mixed_turn": "mixed" in labels,
        "conversation": _clean_conversation(row.get("conversation")),
    }
    return record, switch


def _write_jsonl(handle, record: dict) -> None:
    handle.write(json.dumps(record, ensure_ascii=False))
    handle.write("\n")


def _train_size() -> int | None:
    try:
        splits = load_dataset_builder(DATASET_ID).info.splits
        train = splits.get(SPLIT) if splits else None
        if train and train.num_examples:
            return int(train.num_examples)
    except Exception:
        return None
    return None


def _self_check() -> None:
    assert _FA_CUT == 8 and _EN_CUT == 2
    assert script_label(None) == "none"
    assert script_label("") == "none"
    assert script_label("!!!") == "none"
    assert script_label("hello") == "en"
    assert script_label("سلام") == "fa"
    assert script_label("سلام" * 2 + "ab") == "fa"  # 8/10 == 0.8
    assert script_label("سلامسلا" + "cd") == "mixed"  # 7/9 ≈ 0.78
    assert script_label("ab" + "سلام") == "mixed"  # 4 arabic, 2 latin
    assert script_label("abcd" * 2 + "سا") == "en"  # 2 arabic, 8 latin == 0.2
    assert script_label("abcd" * 2 + "سال") == "mixed"  # 3/11 ≈ 0.27
    assert script_label("سلام hello") == "mixed"
    assert contains_persian_specific(None) is False
    assert contains_persian_specific("سلام") is False
    assert contains_persian_specific("گربه") is True
    assert contains_persian_specific("چ") is True
    assert has_language_switch(["fa", "none", "en"]) is True
    assert has_language_switch(["fa", "mixed", "en"]) is True
    assert has_language_switch(["fa", "none", "fa"]) is False
    assert has_language_switch(["en"]) is False
    assert has_language_switch(["mixed", "none"]) is False
    assert has_language_switch(["fa", "en", "fa"]) is True


def main() -> None:
    _self_check()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    COUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)

    dataset = load_dataset(DATASET_ID, split=SPLIT, streaming=True)
    dataset = dataset.select_columns(list(_KEEP_COLUMNS))

    persian_labelled = 0
    persian_2plus = 0
    persian_6plus = 0
    persian_switch = 0
    persian_mixed = 0
    other_by_language: Counter[str] = Counter()
    other_switch = 0
    scanned = 0

    with PERSIAN_PATH.open("w", encoding="utf-8") as persian_out, OTHER_PATH.open(
        "w", encoding="utf-8"
    ) as other_out:
        for row in tqdm(dataset, total=_train_size(), desc="WildChat-1M", unit="conv"):
            scanned += 1
            language = row.get("language")
            is_persian = language == "Persian"
            if is_persian:
                labels, _n_user, _found = _user_turn_stats(row.get("conversation"))
            else:
                # Letter scan first so non-candidates skip the ratio pass.
                found = False
                turns = row.get("conversation") or []
                for turn in turns:
                    if (
                        isinstance(turn, dict)
                        and turn.get("role") == "user"
                        and contains_persian_specific(turn.get("content"))
                    ):
                        found = True
                        break
                if not found:
                    continue
                labels, _n_user, _found = _user_turn_stats(turns)

            record, switch = _record(row, labels)
            if is_persian:
                _write_jsonl(persian_out, record)
                persian_labelled += 1
                n_user = record["n_user_turns"]
                if n_user >= 2:
                    persian_2plus += 1
                if n_user >= 6:
                    persian_6plus += 1
                if switch:
                    persian_switch += 1
                if record["has_mixed_turn"]:
                    persian_mixed += 1
            else:
                _write_jsonl(other_out, record)
                key = language if isinstance(language, str) else "None"
                other_by_language[key] += 1
                if switch:
                    other_switch += 1

    counts = {
        "persian_labelled": persian_labelled,
        "persian_2plus_turns": persian_2plus,
        "persian_6plus_turns": persian_6plus,
        "persian_switch": persian_switch,
        "persian_mixed_turn": persian_mixed,
        "other_with_persian_turns_by_language": dict(sorted(other_by_language.items())),
        "other_label_switch": other_switch,
    }
    COUNTS_PATH.write_text(
        json.dumps(counts, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(counts, ensure_ascii=False, indent=2))
    print(f"scanned {scanned} conversations")


if __name__ == "__main__":
    main()
