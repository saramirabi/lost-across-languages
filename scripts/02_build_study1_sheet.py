"""Step 2: build the Study 1 labelling sheet from the Step 1 JSONL files.

Stages, in order: load and deduplicate, build the candidate pool, clean user
turns and relabel them with the Step 1 script rule, flag without deleting,
then keep conversations whose cleaned labels still switch or mix. Auto
suggestions are for the labeller to verify. This script does not modify
data/raw or scripts/01_extract_persian.py.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[1]
RAW_PERSIAN = ROOT / "data" / "raw" / "wildchat_persian_labelled.jsonl"
RAW_OTHER = ROOT / "data" / "raw" / "wildchat_other_with_persian_turns.jsonl"
INTERIM = ROOT / "data" / "interim"
CANDIDATES_PATH = INTERIM / "study1_candidates.jsonl"
DROPPED_PATH = INTERIM / "study1_dropped_after_clean.jsonl"
XLSX_PATH = INTERIM / "study1_labelling.xlsx"
COUNTS_PATH = ROOT / "results" / "step02_filter_counts.json"
CODEBOOK_PATH = ROOT / "docs" / "study1_codebook.md"

PERSIAN_LETTERS = set("پچژگ")
URDU_OR_ARABIC_LETTERS = set("ےںٹڈڑھة")
NOT_PERSIAN_LANGUAGES = {"Arabic", "Urdu", "Hebrew"}
CODE_SYMBOLS = set("{}();=<>[]/\\#$")
CODE_KEYWORDS = (
    "def",
    "class",
    "import",
    "function",
    "return",
    "public",
    "#include",
    "select",
    "var",
    "const",
    "let",
    "<div",
)
TRANSLATION_PHRASES = (
    "translate",
    "translation",
    "ترجمه",
    "به انگلیسی",
    "به فارسی",
    "into english",
    "to english",
    "into persian",
    "to persian",
    "into farsi",
)
FLAG_ORDER = (
    "flag_translation",
    "flag_pasted",
    "flag_code_removed",
    "flag_not_persian",
)

FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
FENCE_OPEN_RE = re.compile(r"```.*\Z", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

CODEBOOK_LINES = [
    "row_id: Row number in this sorted sheet, starting at 1.",
    "conversation_hash: WildChat conversation_hash of this conversation.",
    "source: persian_labelled if the row came from the Persian-labelled file, otherwise other_labelled.",
    "wildchat_language: WildChat conversation-level language field.",
    "model: WildChat model name.",
    "n_user_turns: Number of user turns in the conversation.",
    "clean_labels: Script label of each user turn after cleaning, joined with ' > '.",
    "flags: Comma-separated Stage 4 flags, or empty if none.",
    "auto_switch_type: Suggested type from cleaned labels. between_turns if cleaned fa/en turns switch, intra_sentential if any cleaned user turn is mixed, both if both.",
    "auto_direction: Direction of the first cleaned fa/en switch, fa_to_en or en_to_fa, or mixed_only when there is no fa/en switch.",
    "auto_first_switch_turn: 1-based index of the user turn after which the first fa/en change happens, or the index of the first mixed turn when auto_direction is mixed_only.",
    "KEEP: Your include decision. Allowed values: yes, no.",
    "KEEP value yes: Include this conversation in Study 1.",
    "KEEP value no: Exclude this conversation from Study 1.",
    "SWITCH_TYPE: Kind of language switch you see. Allowed values: between_turns, intra_sentential, both.",
    "SWITCH_TYPE value between_turns: The switch is between user turns.",
    "SWITCH_TYPE value intra_sentential: A user turn mixes Persian-script and Latin inside the turn.",
    "SWITCH_TYPE value both: The conversation has both a between-turn switch and an intra-sentential mix.",
    "DIRECTION: Direction of the switch. Allowed values: fa_to_en, en_to_fa, both.",
    "DIRECTION value fa_to_en: Persian-script to English.",
    "DIRECTION value en_to_fa: English to Persian-script.",
    "DIRECTION value both: The conversation switches in both directions.",
    "FIRST_SWITCH_TURN: 1-based index of the user turn where you place the first switch. Whole number from 1 to 50.",
    "INSERTED: What was inserted at the switch. Allowed values: technical_term, named_entity, whole_clause, mixed, other.",
    "INSERTED value technical_term: A technical term was inserted.",
    "INSERTED value named_entity: A name or named entity was inserted.",
    "INSERTED value whole_clause: A whole clause was inserted.",
    "INSERTED value mixed: More than one of these kinds was inserted.",
    "INSERTED value other: Something else was inserted.",
    "NOTES: Free text for anything the other columns do not capture.",
    "U1 to U10: Original text of user turns 1 to 10, each cut to 1000 characters.",
    "flag_translation: A user turn contains, case-insensitively, translate, translation, ترجمه, به انگلیسی, به فارسی, into English, to English, into Persian, to Persian, or into Farsi.",
    "flag_pasted: A user turn has more than 200 words, or more than 70 percent of its characters are inside quotation marks (straight double quotes, curly quotes, or guillemets) or on lines that start with >.",
    "flag_code_removed: Cleaning removed a fenced code block, inline code, a URL, an email address, or a code-like line from a user turn.",
    "flag_not_persian: The WildChat language is Arabic, Urdu, or Hebrew, or a user turn contains an Urdu letter ے ں ٹ ڈ ڑ ھ or the Arabic letter ة.",
    "Sort: Rows with no flags come first, then n_user_turns from largest to smallest, then conversation_hash.",
    "Cleaning: Remove fenced ``` blocks, inline `code`, URLs, email addresses, and lines that are more than 15 percent the symbols {}();=<>[]/\\#$ or that start with def, class, import, function, return, public, #include, SELECT, var, const, let, or <div. Then relabel with the Step 1 script rule at ratio 0.8.",
]

HEADER = [
    "row_id",
    "conversation_hash",
    "source",
    "wildchat_language",
    "model",
    "n_user_turns",
    "clean_labels",
    "flags",
    "auto_switch_type",
    "auto_direction",
    "auto_first_switch_turn",
    "KEEP",
    "SWITCH_TYPE",
    "DIRECTION",
    "FIRST_SWITCH_TURN",
    "INSERTED",
    "NOTES",
] + [f"U{i}" for i in range(1, 11)]

LABEL_COLUMNS = {12, 13, 14, 15, 16, 17}


def load_step1():
    path = Path(__file__).resolve().parent / "01_extract_persian.py"
    spec = importlib.util.spec_from_file_location("extract_persian_step1", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_jsonl(path: Path, source: str) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            row["source"] = source
            rows.append(row)
    return rows


def user_turns(row: dict) -> list[dict]:
    turns = row.get("conversation") or []
    return [turn for turn in turns if isinstance(turn, dict) and turn.get("role") == "user"]


def as_text(content: object) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return str(content)


def dedup_first(rows: list[dict]) -> tuple[list[dict], int]:
    seen = set()
    kept = []
    dropped = 0
    for row in rows:
        key = row.get("conversation_hash")
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        kept.append(row)
    return kept, dropped


def is_toxic(row: dict) -> bool:
    return row.get("toxic") is True


def other_has_persian_in_fa_or_mixed(row: dict, contains_persian_specific) -> bool:
    labels = row.get("user_script_labels") or []
    index = 0
    for turn in user_turns(row):
        label = labels[index] if index < len(labels) else None
        index += 1
        if label in ("fa", "mixed") and contains_persian_specific(turn.get("content")):
            return True
    return False


def starts_with_code_keyword(line: str) -> bool:
    stripped = line.lstrip()
    lowered = stripped.lower()
    for keyword in CODE_KEYWORDS:
        if not lowered.startswith(keyword):
            continue
        rest = stripped[len(keyword) :]
        if rest == "" or not (rest[0].isalnum() or rest[0] == "_"):
            return True
    return False


def is_code_like_line(line: str) -> bool:
    if line.strip() == "":
        return False
    if starts_with_code_keyword(line):
        return True
    if not line:
        return False
    symbols = sum(1 for ch in line if ch in CODE_SYMBOLS)
    return symbols / len(line) > 0.15


def clean_user_turn(text: str) -> tuple[str, dict[str, bool]]:
    removals = {
        "fenced_code": False,
        "inline_code": False,
        "url_or_email": False,
        "code_like_line": False,
    }
    cleaned, fence_n = FENCE_RE.subn("", text)
    if fence_n:
        removals["fenced_code"] = True
    cleaned, open_n = FENCE_OPEN_RE.subn("", cleaned)
    if open_n:
        removals["fenced_code"] = True
    cleaned, inline_n = INLINE_CODE_RE.subn("", cleaned)
    if inline_n:
        removals["inline_code"] = True
    cleaned, url_n = URL_RE.subn("", cleaned)
    cleaned, email_n = EMAIL_RE.subn("", cleaned)
    if url_n or email_n:
        removals["url_or_email"] = True
    kept_lines = []
    for line in cleaned.split("\n"):
        if is_code_like_line(line):
            removals["code_like_line"] = True
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines), removals


def quote_or_paste_fraction(text: str) -> float:
    if not text:
        return 0.0
    covered = [False] * len(text)

    def cover_pairs(opener: str, closer: str) -> None:
        start = None
        for index, char in enumerate(text):
            if start is None:
                if char == opener:
                    start = index
            elif char == closer:
                for cursor in range(start, index + 1):
                    covered[cursor] = True
                start = None

    cover_pairs('"', '"')
    cover_pairs("“", "”")
    cover_pairs("«", "»")
    cover_pairs("‘", "’")
    offset = 0
    for line in text.split("\n"):
        if line.lstrip().startswith(">"):
            for cursor in range(offset, offset + len(line)):
                covered[cursor] = True
        offset += len(line) + 1
    return sum(covered) / len(text)


def flag_translation(text: str) -> bool:
    folded = text.casefold()
    return any(phrase in folded for phrase in TRANSLATION_PHRASES)


def flag_pasted(text: str) -> bool:
    if len(text.split()) > 200:
        return True
    return quote_or_paste_fraction(text) > 0.70


def flag_not_persian_letters(text: str) -> bool:
    return any(char in URDU_OR_ARABIC_LETTERS for char in text)


def first_fa_en_switch(labels: list[str]) -> tuple[str, int] | None:
    kept = [(index, label) for index, label in enumerate(labels) if label in ("fa", "en")]
    for (left_i, left), (_right_i, right) in zip(kept, kept[1:]):
        if left != right:
            direction = "fa_to_en" if left == "fa" else "en_to_fa"
            return direction, left_i + 1
    return None


def first_mixed_turn(labels: list[str]) -> int | None:
    for index, label in enumerate(labels):
        if label == "mixed":
            return index + 1
    return None


def auto_suggestions(labels: list[str], has_switch_fn) -> dict:
    between = has_switch_fn(labels)
    intra = "mixed" in labels
    if between and intra:
        switch_type = "both"
    elif between:
        switch_type = "between_turns"
    else:
        switch_type = "intra_sentential"
    switch = first_fa_en_switch(labels)
    if switch is not None:
        direction, turn_index = switch
    else:
        direction = "mixed_only"
        turn_index = first_mixed_turn(labels)
    return {
        "auto_switch_type": switch_type,
        "auto_direction": direction,
        "auto_first_switch_turn": turn_index,
    }


def labels_text(labels: list[str]) -> str:
    return " > ".join(labels)


def build_record(row: dict, step1) -> dict:
    labels = list(row.get("user_script_labels") or [])
    turns = user_turns(row)
    cleaned_turns = []
    clean_labels = []
    removal_any = {
        "fenced_code": False,
        "inline_code": False,
        "url_or_email": False,
        "code_like_line": False,
    }
    flags = []
    language = row.get("language")
    not_persian = language in NOT_PERSIAN_LANGUAGES
    translation = False
    pasted = False
    for index, turn in enumerate(turns):
        original = as_text(turn.get("content"))
        stored = labels[index] if index < len(labels) else step1.script_label(original)
        cleaned, removals = clean_user_turn(original)
        clean_label = step1.script_label(cleaned)
        clean_labels.append(clean_label)
        for key, hit in removals.items():
            if hit:
                removal_any[key] = True
        if flag_translation(original):
            translation = True
        if flag_pasted(original):
            pasted = True
        if flag_not_persian_letters(original):
            not_persian = True
        cleaned_turns.append(
            {
                "index": index + 1,
                "content": original,
                "content_clean": cleaned,
                "label": stored,
                "clean_label": clean_label,
                "removals": removals,
            }
        )
    if translation:
        flags.append("flag_translation")
    if pasted:
        flags.append("flag_pasted")
    if any(removal_any.values()):
        flags.append("flag_code_removed")
    if not_persian:
        flags.append("flag_not_persian")
    clean_has_switch = step1.has_language_switch(clean_labels)
    clean_has_mixed = "mixed" in clean_labels
    suggestions = {}
    if clean_has_switch or clean_has_mixed:
        suggestions = auto_suggestions(clean_labels, step1.has_language_switch)
    return {
        "conversation_hash": row.get("conversation_hash"),
        "source": row.get("source"),
        "language": language,
        "model": row.get("model"),
        "n_user_turns": len(turns),
        "toxic": row.get("toxic"),
        "redacted": row.get("redacted"),
        "user_script_labels": labels,
        "has_switch": row.get("has_switch"),
        "has_mixed_turn": row.get("has_mixed_turn"),
        "clean_user_script_labels": clean_labels,
        "clean_labels": labels_text(clean_labels),
        "clean_has_switch": clean_has_switch,
        "clean_has_mixed_turn": clean_has_mixed,
        "flags": flags,
        "removals": removal_any,
        "auto_switch_type": suggestions.get("auto_switch_type"),
        "auto_direction": suggestions.get("auto_direction"),
        "auto_first_switch_turn": suggestions.get("auto_first_switch_turn"),
        "user_turns": cleaned_turns,
        "conversation": [
            {"role": turn.get("role"), "content": turn.get("content")}
            for turn in (row.get("conversation") or [])
            if isinstance(turn, dict)
        ],
    }


def sort_key(record: dict) -> tuple:
    return (
        0 if not record["flags"] else 1,
        -record["n_user_turns"],
        record.get("conversation_hash") or "",
    )


def write_jsonl(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False))
            handle.write("\n")


def write_codebook_md() -> None:
    CODEBOOK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Study 1 codebook", ""]
    lines.extend(f"- {line}" for line in CODEBOOK_LINES)
    lines.append("")
    CODEBOOK_PATH.write_text("\n".join(lines), encoding="utf-8")


def xlsx_char_ok(code: int) -> bool:
    if code in (9, 10, 13):
        return True
    if 0x20 <= code <= 0xD7FF:
        return True
    if 0xE000 <= code <= 0xFFFD:
        return not (0xFDD0 <= code <= 0xFDEF)
    if 0x10000 <= code <= 0x10FFFF:
        return (code & 0xFFFF) not in (0xFFFE, 0xFFFF)
    return False


def xlsx_text(value: object) -> object:
    """Drop characters Excel's XML refuses. JSONL keeps the original text."""
    if not isinstance(value, str):
        return value
    return "".join(char for char in value if xlsx_char_ok(ord(char)))


def write_workbook(records: list[dict]) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "label"
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    label_header_fill = PatternFill("solid", fgColor="C65911")
    label_header_font = Font(color="FFFFFF", bold=True)
    label_fill = PatternFill("solid", fgColor="FFF2CC")
    wrap = Alignment(wrap_text=True, vertical="top")

    for column, name in enumerate(HEADER, start=1):
        cell = sheet.cell(1, column, name)
        cell.alignment = wrap
        if column in LABEL_COLUMNS:
            cell.fill = label_header_fill
            cell.font = label_header_font
        else:
            cell.fill = header_fill
            cell.font = header_font

    for row_index, record in enumerate(records, start=2):
        user_texts = [turn["content"][:1000] for turn in record["user_turns"][:10]]
        user_texts.extend([""] * (10 - len(user_texts)))
        values = [
            row_index - 1,
            record["conversation_hash"],
            record["source"],
            record["language"],
            record["model"],
            record["n_user_turns"],
            record["clean_labels"],
            ", ".join(record["flags"]),
            record["auto_switch_type"],
            record["auto_direction"],
            record["auto_first_switch_turn"],
            None,
            None,
            None,
            None,
            None,
            None,
            *user_texts,
        ]
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_index, column, xlsx_text(value))
            cell.alignment = wrap
            if column in LABEL_COLUMNS:
                cell.fill = label_fill

    last_row = max(2, len(records) + 1)
    validations = [
        (12, '"yes,no"'),
        (13, '"between_turns,intra_sentential,both"'),
        (14, '"fa_to_en,en_to_fa,both"'),
        (16, '"technical_term,named_entity,whole_clause,mixed,other"'),
    ]
    for column, formula in validations:
        letter = get_column_letter(column)
        check = DataValidation(type="list", formula1=formula, allow_blank=True)
        check.error = "Choose a value from the list"
        check.errorTitle = "Invalid value"
        check.add(f"{letter}2:{letter}{last_row}")
        sheet.add_data_validation(check)
    turn_check = DataValidation(
        type="whole",
        operator="between",
        formula1="1",
        formula2="50",
        allow_blank=True,
    )
    turn_check.error = "Enter a whole number from 1 to 50"
    turn_check.errorTitle = "Invalid turn"
    turn_letter = get_column_letter(15)
    turn_check.add(f"{turn_letter}2:{turn_letter}{last_row}")
    sheet.add_data_validation(turn_check)

    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(HEADER))}{last_row}"
    widths = {
        1: 10,
        2: 36,
        3: 20,
        4: 20,
        5: 24,
        6: 14,
        7: 36,
        8: 36,
        9: 20,
        10: 18,
        11: 22,
    }
    for column in range(1, len(HEADER) + 1):
        if column >= 18:
            width = 40
        elif column in LABEL_COLUMNS:
            width = 22
        else:
            width = widths.get(column, 18)
        sheet.column_dimensions[get_column_letter(column)].width = width

    codebook = workbook.create_sheet("codebook")
    codebook["A1"] = "Study 1 codebook"
    codebook["A1"].font = Font(bold=True)
    for index, line in enumerate(CODEBOOK_LINES, start=2):
        cell = codebook.cell(index, 1, line)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    codebook.column_dimensions["A"].width = 120
    codebook.freeze_panes = "A2"
    workbook.save(XLSX_PATH)


def flag_counts(records: list[dict]) -> dict:
    counts = {name: 0 for name in FLAG_ORDER}
    counts["no_flags"] = 0
    for record in records:
        if not record["flags"]:
            counts["no_flags"] += 1
        for name in FLAG_ORDER:
            if name in record["flags"]:
                counts[name] += 1
    return counts


def removal_counts(records: list[dict]) -> dict:
    counts = {
        "records_with_removal": 0,
        "fenced_code": 0,
        "inline_code": 0,
        "url_or_email": 0,
        "code_like_line": 0,
    }
    for record in records:
        removals = record["removals"]
        if any(removals.values()):
            counts["records_with_removal"] += 1
        for key in ("fenced_code", "inline_code", "url_or_email", "code_like_line"):
            if removals[key]:
                counts[key] += 1
    return counts


def print_turn_sample(records: list[dict], title: str, limit: int, rng: random.Random) -> None:
    print(title)
    chosen = records if len(records) <= limit else rng.sample(records, limit)
    print(f"shown {len(chosen)} of {len(records)}")
    for record in chosen:
        print(record["conversation_hash"])
        print(record["clean_labels"])
        print(
            record["auto_switch_type"],
            record["auto_direction"],
            record["auto_first_switch_turn"],
        )
        for turn in record["user_turns"][:3]:
            print(f"U{turn['index']} {json.dumps(turn['content'][:150], ensure_ascii=False)}")
        print("---")


def print_dropped_sample(records: list[dict], rng: random.Random) -> None:
    print("DROPPED_SWITCH_DISAPPEARED")
    chosen = records if len(records) <= 8 else rng.sample(records, 8)
    print(f"shown {len(chosen)} of {len(records)}")
    for record in chosen:
        print(record["conversation_hash"])
        print(labels_text(record["user_script_labels"]))
        print(record["clean_labels"])
        for turn in record["user_turns"]:
            if turn["label"] == turn["clean_label"]:
                continue
            print(
                f"TURN {turn['index']} {turn['label']} -> {turn['clean_label']} "
                + json.dumps(turn["content"][:150], ensure_ascii=False)
            )
        print("---")


def self_check(step1) -> None:
    assert step1.script_label("سلام") == "fa"
    assert step1.script_label("hello") == "en"
    assert step1.has_language_switch(["fa", "none", "en"]) is True
    cleaned, removals = clean_user_turn("hello ```print(1)``` world")
    assert "print" not in cleaned and removals["fenced_code"]
    cleaned, removals = clean_user_turn("see `code` here")
    assert "code" not in cleaned and removals["inline_code"]
    cleaned, removals = clean_user_turn("go to https://example.com/a now")
    assert "http" not in cleaned and removals["url_or_email"]
    cleaned, removals = clean_user_turn("mail me a@b.co please")
    assert "a@b.co" not in cleaned and removals["url_or_email"]
    cleaned, removals = clean_user_turn("def foo():\n    return 1\nسلام")
    assert "def foo" not in cleaned and "سلام" in cleaned and removals["code_like_line"]
    assert is_code_like_line("{" * 5 + "a" * 5)
    assert not is_code_like_line("سلام این یک جمله معمولی است")
    assert not is_code_like_line("default value")
    assert is_code_like_line("def f():")
    assert is_code_like_line("<div>")
    assert is_code_like_line("SELECT * FROM t")
    assert flag_translation("Please translate this")
    assert flag_translation("به فارسی بنویس")
    assert not flag_translation("سلام")
    assert flag_pasted("word " * 201)
    assert flag_not_persian_letters("یہ ے ہے")
    assert not flag_not_persian_letters("سلام")
    suggestion = auto_suggestions(["fa", "en", "mixed"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "both"
    assert suggestion["auto_direction"] == "fa_to_en"
    assert suggestion["auto_first_switch_turn"] == 1
    suggestion = auto_suggestions(["mixed", "fa"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "intra_sentential"
    assert suggestion["auto_direction"] == "mixed_only"
    assert suggestion["auto_first_switch_turn"] == 1


def main() -> None:
    step1 = load_step1()
    self_check(step1)
    persian_rows = load_jsonl(RAW_PERSIAN, "persian_labelled")
    other_rows = load_jsonl(RAW_OTHER, "other_labelled")
    loaded = persian_rows + other_rows
    deduped, duplicate_dropped = dedup_first(loaded)
    after_toxic = [row for row in deduped if not is_toxic(row)]
    toxic_dropped = len(deduped) - len(after_toxic)

    pool = []
    stage2_persian = 0
    stage2_other = 0
    for row in after_toxic:
        if row["source"] == "persian_labelled":
            if row.get("has_switch") or row.get("has_mixed_turn"):
                pool.append(row)
                stage2_persian += 1
        elif other_has_persian_in_fa_or_mixed(row, step1.contains_persian_specific):
            pool.append(row)
            stage2_other += 1

    built = [build_record(row, step1) for row in pool]
    kept = [record for record in built if record["clean_has_switch"] or record["clean_has_mixed_turn"]]
    dropped_all = [record for record in built if not (record["clean_has_switch"] or record["clean_has_mixed_turn"])]
    dropped = [
        record
        for record in dropped_all
        if record.get("has_switch") or record.get("has_mixed_turn")
    ]
    kept.sort(key=sort_key)
    for index, record in enumerate(kept, start=1):
        record["row_id"] = index

    INTERIM.mkdir(parents=True, exist_ok=True)
    COUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(CANDIDATES_PATH, kept)
    write_jsonl(DROPPED_PATH, dropped)
    write_codebook_md()
    write_workbook(kept)

    counts = {
        "after_stage1_load": len(loaded),
        "after_stage1_dedup": len(deduped),
        "after_stage1_drop_toxic": len(after_toxic),
        "after_stage2_candidate_pool": len(pool),
        "after_stage3_candidate_pool": len(built),
        "after_stage4_keep_clean_switch_or_mix": len(kept),
        "after_stage5_sheet_rows": len(kept),
        "stage1_persian_labelled_loaded": len(persian_rows),
        "stage1_other_labelled_loaded": len(other_rows),
        "stage1_duplicate_rows_dropped": duplicate_dropped,
        "stage1_toxic_rows_dropped": toxic_dropped,
        "stage2_persian_labelled_kept": stage2_persian,
        "stage2_other_labelled_kept": stage2_other,
        "stage3_on_candidate_pool": removal_counts(built),
        "stage4_dropped_no_clean_switch_or_mix": len(dropped_all),
        "stage4_dropped_because_switch_or_mix_disappeared": len(dropped),
        "stage4_dropped_never_had_switch_or_mix": len(dropped_all) - len(dropped),
        "flags_before_clean_filter": flag_counts(built),
        "flags_on_kept": flag_counts(kept),
        "kept_by_source": {
            "persian_labelled": sum(record["source"] == "persian_labelled" for record in kept),
            "other_labelled": sum(record["source"] == "other_labelled" for record in kept),
        },
    }
    COUNTS_PATH.write_text(json.dumps(counts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False, indent=2))

    rng = random.Random(42)
    no_flags = [record for record in kept if not record["flags"]]
    translated = [record for record in kept if "flag_translation" in record["flags"]]
    not_persian = [record for record in kept if "flag_not_persian" in record["flags"]]
    print_turn_sample(no_flags, "KEPT_NO_FLAGS", 8, rng)
    print_dropped_sample(dropped, rng)
    print_turn_sample(translated, "FLAG_TRANSLATION", 5, rng)
    print_turn_sample(not_persian, "FLAG_NOT_PERSIAN", 5, rng)

    combinations: dict[str, int] = {}
    for record in kept:
        key = ", ".join(record["flags"]) if record["flags"] else "(none)"
        combinations[key] = combinations.get(key, 0) + 1
    print("SHEET_ROWS", len(kept))
    print("BY_SOURCE", json.dumps(counts["kept_by_source"], ensure_ascii=False))
    print("BY_FLAG_COMBINATION")
    for key, value in sorted(combinations.items(), key=lambda item: (-item[1], item[0])):
        print(f"{value}\t{key}")


if __name__ == "__main__":
    main()
