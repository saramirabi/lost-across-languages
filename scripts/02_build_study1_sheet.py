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
    "بازنویسی",
    "ویرایش کن",
    "rewrite",
    "paraphrase",
    "proofread",
    "rephrase",
    "بازنگری",
    "اصلاح کن",
    "ویراستاری",
    "fix the grammar",
    "correct the grammar",
)
TRANSLATION_RE = re.compile(r"به (?:زبان )?(?:انگلیسی|انگلسی|فارسی|عربی)")
FLAG_ORDER = (
    "flag_translation",
    "flag_pasted",
    "flag_code_removed",
    "flag_log_or_code_inline",
    "flag_not_persian",
    "flag_finglish",
)
FINGLISH_WORDS = frozenset(
    """
    slm salam salaam mrc merci mersi mamnoon mamnun chetori khubi khoobi
    man to mikham mikhay mikhad mikhayd chera chi chiye chie lotfan
    bebakhshid dorost kon bede begoo begu mishe nemishe nmishe nemidonam
    midoonam nemidunam midunam bara baraye ba va ham ye yek kheili kheyli
    khob khoob are areh na inja unja oonja alan khubam khobam moteshakeram
    tashakor mikonam mikoni mikone bokon nakon hast hastam chizi chiz
    oon ino ono koja chetor chejuri chejoori agar vali ama chon ro
    ra az dar bayad mitoonam mitunam mitooni mituni khoobe khube
    bale baleh khodam khodet khodesh shoma emrooz emruz farda diruz dirooz
    doost joon fekr dars ketab harf begir cheghadr cheghad chand
    ghalat eshtebah azizam zendegi khodahafez dorood inke mikhaym mikhan
    """.split()
)
AMBIGUOUS_FINGLISH = frozenset({"man", "to", "are", "na", "ba", "va", "ham", "ye"})
CODE_REMOVED_KEYS = ("fenced_code", "inline_code", "url_or_email", "code_like_line")
LOG_OR_CODE_KEYS = ("log_or_path", "code_token")

FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
FENCE_OPEN_RE = re.compile(r"```.*\Z", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s]+")
UNIX_PATH_RE = re.compile(r"(?:/home|/usr)/[^\s]+")
LOG_LINE_RE = re.compile(
    r"""^(?:traceback\b|file "|error\b|exception\b|>>>|\$)""",
    re.IGNORECASE,
)
LINE_NUMBER_RE = re.compile(r"\bline\s+\d+\b", re.IGNORECASE)
CODE_TOKEN_SYMBOLS = set("{}()[]=<>;")
DOT_TOKEN_RE = re.compile(r"[A-Za-z]\.[A-Za-z]")
SNAKE_RE = re.compile(r"[A-Za-z0-9]_[A-Za-z0-9]")
CAMEL_RE = re.compile(r"[a-z][A-Z]")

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
    "auto_first_switch_turn: 1-based index of the first user turn in the new language (en > fa gives 2). For mixed_only, the first mixed turn. For both, the earlier of that switch turn and the first mixed turn.",
    "auto_first_event: switch if auto_first_switch_turn is the new-language turn, mix if it is the first mixed turn.",
    "KEEP: Your include decision. Allowed values: yes, no.",
    "KEEP value yes: Include this conversation in Study 1.",
    "KEEP value no: Exclude this conversation from Study 1.",
    "EXCLUDE_REASON: Why KEEP is no. Allowed values: code_or_log, pasted_text, translation_or_rewrite, not_persian, finglish_only, no_real_switch, other. Leave blank when KEEP is yes.",
    "EXCLUDE_REASON value code_or_log: The switch is only code, a path, or a log.",
    "EXCLUDE_REASON value pasted_text: The turn is a pasted passage.",
    "EXCLUDE_REASON value translation_or_rewrite: The request is a translation or rewrite.",
    "EXCLUDE_REASON value not_persian: The conversation is not Persian.",
    "EXCLUDE_REASON value finglish_only: The Latin text is only Finglish.",
    "EXCLUDE_REASON value no_real_switch: There is no real language switch.",
    "EXCLUDE_REASON value other: Another reason.",
    "SWITCH_TYPE: Kind of language switch you see. Allowed values: between_turns, intra_sentential, both.",
    "SWITCH_TYPE value between_turns: The switch is between user turns.",
    "SWITCH_TYPE value intra_sentential: A user turn mixes Persian-script and Latin inside the turn.",
    "SWITCH_TYPE value both: The conversation has both a between-turn switch and an intra-sentential mix.",
    "DIRECTION: Direction of the switch. Allowed values: fa_to_en, en_to_fa, both, mixed_only.",
    "DIRECTION value fa_to_en: Persian-script to English.",
    "DIRECTION value en_to_fa: English to Persian-script.",
    "DIRECTION value both: The conversation switches in both directions.",
    "DIRECTION value mixed_only: There is a mixed turn and no fa/en switch.",
    "FINGLISH: Whether the Latin text is Finglish. Allowed values: yes, no.",
    "FINGLISH value yes: The Latin material is Finglish.",
    "FINGLISH value no: The Latin material is not Finglish.",
    "FIRST_SWITCH_TURN: 1-based index of the first user turn in the new language. Whole number from 1 to 50.",
    "For between_turns and both, FIRST_SWITCH_TURN is the first turn written fully in the other language, not the first mixed turn.",
    "INSERTED: What was inserted at the switch. Allowed values: technical_term, named_entity, whole_clause, quoted_content, mixed, other.",
    "INSERTED value technical_term: A technical term was inserted.",
    "INSERTED value named_entity: A name or named entity was inserted.",
    "INSERTED value whole_clause: A whole clause was inserted.",
    "INSERTED value quoted_content: Quoted content was inserted.",
    "INSERTED value mixed: More than one of these kinds was inserted.",
    "INSERTED value other: Something else was inserted.",
    "NOTES: Free text for anything the other columns do not capture.",
    "U1 to U10: Original text of user turns 1 to 10, each cut to 1000 characters.",
    "flag_translation: A user turn contains, case-insensitively, translate, translation, ترجمه, به انگلیسی, به فارسی, into English, to English, into Persian, to Persian, into Farsi, بازنویسی, ویرایش کن, rewrite, paraphrase, proofread, rephrase, بازنگری, اصلاح کن, ویراستاری, fix the grammar, correct the grammar, or به optionally followed by زبان and then انگلیسی, انگلسی, فارسی, or عربی.",
    "flag_pasted: A user turn has more than 200 words, or more than 70 percent of its characters are inside quotation marks (straight double quotes, curly quotes, or guillemets) or on lines that start with >.",
    "flag_code_removed: Cleaning removed a fenced code block, inline code, a URL, an email address, or a code-like line from a user turn.",
    "flag_log_or_code_inline: Code-like tokens are still removed before labelling. The flag is set only when a file path or log line was removed, or 3 or more code-like tokens were removed from one turn, or that removal changed the record's clean labels. Plain words such as arch linux, QEMU, and evanescent field stay.",
    "flag_not_persian: The WildChat language is Arabic, Urdu, or Hebrew, or a user turn contains an Urdu letter ے ں ٹ ڈ ڑ ھ or the Arabic letter ة.",
    "flag_finglish: A user turn labelled en or mixed is one Finglish token, or it has at least two Finglish tokens and one of them is not an ordinary English word (man, to, are, na, ba, va, ham, ye). A turn longer than 40 tokens needs two different words of that second kind. All-caps tokens of up to 5 letters are skipped. The script label is not changed.",
    "Sheets: main_sample is 300 rows from kept rows that do not have flag_translation or flag_not_persian, stratified by auto_switch_type with seed 1234 and then shuffled with seed 1234. Other flags stay visible. flag_audit is 15 flag_translation rows, 15 flag_not_persian rows, and every flag_finglish row, seed 1234, with no row also in main_sample. all_candidates lists every kept row with no label columns.",
    "Sort: all_candidates has rows with no flags first, then n_user_turns from largest to smallest, then conversation_hash. main_sample is not sorted by length.",
    "Cleaning: Remove fenced ``` blocks, inline `code`, URLs, email addresses, lines that are more than 15 percent the symbols {}();=<>[]/\\#$ or that start with def, class, import, function, return, public, #include, SELECT, var, const, let, or <div, plus file paths, log lines, and code-like tokens. Then relabel with the Step 1 script rule at ratio 0.8.",
]

INFO_HEADER = [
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
    "auto_first_event",
]
LABEL_HEADER = [
    "KEEP",
    "EXCLUDE_REASON",
    "SWITCH_TYPE",
    "DIRECTION",
    "FINGLISH",
    "FIRST_SWITCH_TURN",
    "INSERTED",
    "NOTES",
]
U_HEADER = [f"U{i}" for i in range(1, 11)]
LIST_VALIDATIONS = {
    "KEEP": '"yes,no"',
    "EXCLUDE_REASON": '"code_or_log,pasted_text,translation_or_rewrite,not_persian,finglish_only,no_real_switch,other"',
    "SWITCH_TYPE": '"between_turns,intra_sentential,both"',
    "DIRECTION": '"fa_to_en,en_to_fa,both,mixed_only"',
    "FINGLISH": '"yes,no"',
    "INSERTED": '"technical_term,named_entity,whole_clause,quoted_content,mixed,other"',
}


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


def clean_user_turn(text: str) -> tuple[str, str, dict]:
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
    before_log = "\n".join(kept_lines)
    cleaned, log_hit, token_count = strip_logs_and_code_tokens(before_log)
    removals["log_or_path"] = log_hit
    removals["code_token"] = token_count > 0
    removals["code_token_count"] = token_count
    return cleaned, before_log, removals


def log_or_code_inline_flag(turn_removals: list[dict], labels_with: list[str], labels_without: list[str]) -> bool:
    if any(item["log_or_path"] for item in turn_removals):
        return True
    if any(item["code_token_count"] >= 3 for item in turn_removals):
        return True
    return labels_with != labels_without


def plain_word(text: str) -> bool:
    return any(char.isalnum() for char in text) and all(char.isalnum() or char in "-'" for char in text)


def is_code_token(token: str) -> bool:
    sentence_edge = set(".,;:!?\"'`")
    core = token
    while core and core[0] in sentence_edge:
        core = core[1:]
    while core and core[-1] in sentence_edge:
        core = core[:-1]
    if not core:
        return False
    open_to_close = {"(": ")", "[": "]", "{": "}", "<": ">"}
    close_brackets = set(open_to_close.values())
    body = core
    if body[0] in open_to_close:
        body = body[1:]
    if body and body[-1] in close_brackets:
        body = body[:-1]
    if body != core and plain_word(body):
        return False
    if any(char in CODE_TOKEN_SYMBOLS for char in core):
        return True
    if DOT_TOKEN_RE.search(core) or SNAKE_RE.search(core) or CAMEL_RE.search(core):
        return True
    return False


def strip_logs_and_code_tokens(text: str) -> tuple[str, bool, int]:
    log_hit = False
    token_count = 0
    cleaned, win_n = WIN_PATH_RE.subn(" ", text)
    cleaned, unix_n = UNIX_PATH_RE.subn(" ", cleaned)
    if win_n or unix_n:
        log_hit = True
    kept_lines = []
    for line in cleaned.split("\n"):
        stripped = line.lstrip()
        if LOG_LINE_RE.match(stripped) or LINE_NUMBER_RE.search(line):
            log_hit = True
            continue
        kept_lines.append(line)
    parts = re.split(r"(\s+)", "\n".join(kept_lines))
    kept_parts = []
    for part in parts:
        if part == "" or part.isspace():
            kept_parts.append(part)
            continue
        if is_code_token(part):
            token_count += 1
            continue
        kept_parts.append(part)
    return "".join(kept_parts), log_hit, token_count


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
    if any(phrase in folded for phrase in TRANSLATION_PHRASES):
        return True
    return TRANSLATION_RE.search(text) is not None


def turn_tokens(text: str) -> list[str]:
    return [raw.lower() for raw in raw_tokens(text)]


def raw_tokens(text: str) -> list[str]:
    tokens = []
    for raw in text.split():
        token = raw.strip(".,;:!?\"'`()[]{}<>/\\")
        if token:
            tokens.append(token)
    return tokens


def is_finglish_turn(text: str, label: str) -> bool:
    if label not in ("en", "mixed"):
        return False
    tokens = raw_tokens(text)
    if not tokens:
        return False
    hits = []
    distinctive = []
    for raw in tokens:
        key = raw.lower()
        if key not in FINGLISH_WORDS:
            continue
        if raw.isupper() and len(raw) <= 5 and len(tokens) > 1:
            continue
        hits.append(key)
        if key not in AMBIGUOUS_FINGLISH:
            distinctive.append(key)
    if len(tokens) == 1:
        return len(hits) == 1
    if len(hits) < 2 or not distinctive:
        return False
    if len(tokens) > 40:
        return len(set(distinctive)) >= 2
    return True


def flag_pasted(text: str) -> bool:
    if len(text.split()) > 200:
        return True
    return quote_or_paste_fraction(text) > 0.70


def flag_not_persian_letters(text: str) -> bool:
    return any(char in URDU_OR_ARABIC_LETTERS for char in text)


def first_fa_en_switch(labels: list[str]) -> tuple[str, int] | None:
    kept = [(index, label) for index, label in enumerate(labels) if label in ("fa", "en")]
    for (_left_i, left), (right_i, right) in zip(kept, kept[1:]):
        if left != right:
            direction = "fa_to_en" if left == "fa" else "en_to_fa"
            return direction, right_i + 1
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
    mix_index = first_mixed_turn(labels)
    if switch is not None and mix_index is not None:
        direction, switch_index = switch
        if switch_index <= mix_index:
            turn_index = switch_index
            event = "switch"
        else:
            turn_index = mix_index
            event = "mix"
    elif switch is not None:
        direction, turn_index = switch
        event = "switch"
    else:
        direction = "mixed_only"
        turn_index = mix_index
        event = "mix"
    return {
        "auto_switch_type": switch_type,
        "auto_direction": direction,
        "auto_first_switch_turn": turn_index,
        "auto_first_event": event,
    }


def labels_text(labels: list[str]) -> str:
    return " > ".join(labels)


def build_record(row: dict, step1) -> dict:
    labels = list(row.get("user_script_labels") or [])
    turns = user_turns(row)
    cleaned_turns = []
    clean_labels = []
    labels_without_log = []
    turn_removals = []
    removal_any = {
        "fenced_code": False,
        "inline_code": False,
        "url_or_email": False,
        "code_like_line": False,
        "log_or_path": False,
        "code_token": False,
    }
    flags = []
    language = row.get("language")
    not_persian = language in NOT_PERSIAN_LANGUAGES
    translation = False
    pasted = False
    finglish = False
    for index, turn in enumerate(turns):
        original = as_text(turn.get("content"))
        stored = labels[index] if index < len(labels) else step1.script_label(original)
        cleaned, before_log, removals = clean_user_turn(original)
        clean_label = step1.script_label(cleaned)
        clean_labels.append(clean_label)
        labels_without_log.append(step1.script_label(before_log))
        turn_removals.append(removals)
        for key, hit in removals.items():
            if key == "code_token_count":
                continue
            if hit:
                removal_any[key] = True
        if flag_translation(original):
            translation = True
        if flag_pasted(original):
            pasted = True
        if flag_not_persian_letters(original):
            not_persian = True
        if is_finglish_turn(original, stored):
            finglish = True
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
    if any(removal_any[key] for key in CODE_REMOVED_KEYS):
        flags.append("flag_code_removed")
    if log_or_code_inline_flag(turn_removals, clean_labels, labels_without_log):
        flags.append("flag_log_or_code_inline")
    if not_persian:
        flags.append("flag_not_persian")
    if finglish:
        flags.append("flag_finglish")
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
        "auto_first_event": suggestions.get("auto_first_event"),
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


def record_values(record: dict, row_id: int, with_labels: bool) -> list:
    user_texts = [turn["content"][:1000] for turn in record["user_turns"][:10]]
    user_texts.extend([""] * (10 - len(user_texts)))
    info = [
        row_id,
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
        record["auto_first_event"],
    ]
    if not with_labels:
        return info + user_texts
    blanks = [None] * len(LABEL_HEADER)
    return info + blanks + user_texts


def add_validations(sheet, header: list[str], last_row: int) -> None:
    for name, formula in LIST_VALIDATIONS.items():
        column = header.index(name) + 1
        letter = get_column_letter(column)
        check = DataValidation(type="list", formula1=formula, allow_blank=True)
        check.error = "Choose a value from the list"
        check.errorTitle = "Invalid value"
        check.add(f"{letter}2:{letter}{last_row}")
        sheet.add_data_validation(check)
    column = header.index("FIRST_SWITCH_TURN") + 1
    letter = get_column_letter(column)
    turn_check = DataValidation(
        type="whole",
        operator="between",
        formula1="1",
        formula2="50",
        allow_blank=True,
    )
    turn_check.error = "Enter a whole number from 1 to 50"
    turn_check.errorTitle = "Invalid turn"
    turn_check.add(f"{letter}2:{letter}{last_row}")
    sheet.add_data_validation(turn_check)


def fill_sheet(sheet, records: list[dict], with_labels: bool) -> None:
    header = INFO_HEADER + (LABEL_HEADER if with_labels else []) + U_HEADER
    label_names = set(LABEL_HEADER)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    label_header_fill = PatternFill("solid", fgColor="C65911")
    label_header_font = Font(color="FFFFFF", bold=True)
    label_fill = PatternFill("solid", fgColor="FFF2CC")
    wrap = Alignment(wrap_text=True, vertical="top")
    for column, name in enumerate(header, start=1):
        cell = sheet.cell(1, column, name)
        cell.alignment = wrap
        if name in label_names:
            cell.fill = label_header_fill
            cell.font = label_header_font
        else:
            cell.fill = header_fill
            cell.font = header_font
    for row_index, record in enumerate(records, start=2):
        values = record_values(record, row_index - 1, with_labels)
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_index, column, xlsx_text(value))
            cell.alignment = wrap
            if header[column - 1] in label_names:
                cell.fill = label_fill
    last_row = max(2, len(records) + 1)
    if with_labels and records:
        add_validations(sheet, header, last_row)
    sheet.freeze_panes = "C2"
    u_start = header.index("U1") + 1
    for column, name in enumerate(header, start=1):
        if column >= u_start:
            width = 40
        elif name in label_names:
            width = 24
        elif name == "conversation_hash":
            width = 36
        elif name in ("clean_labels", "flags"):
            width = 36
        else:
            width = 18
        sheet.column_dimensions[get_column_letter(column)].width = width


def write_workbook(main_sample: list[dict], flag_audit: list[dict], all_rows: list[dict]) -> None:
    workbook = Workbook()
    main_sheet = workbook.active
    main_sheet.title = "main_sample"
    fill_sheet(main_sheet, main_sample, with_labels=True)
    audit_sheet = workbook.create_sheet("flag_audit")
    fill_sheet(audit_sheet, flag_audit, with_labels=True)
    all_sheet = workbook.create_sheet("all_candidates")
    fill_sheet(all_sheet, all_rows, with_labels=False)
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
        "log_or_path": 0,
        "code_token": 0,
    }
    for record in records:
        removals = record["removals"]
        if any(removals.values()):
            counts["records_with_removal"] += 1
        for key in counts:
            if key != "records_with_removal" and removals.get(key):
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
            record["auto_first_event"],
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
    assert len(FINGLISH_WORDS) >= 80
    cleaned, _before, removals = clean_user_turn("hello ```print(1)``` world")
    assert "print" not in cleaned and removals["fenced_code"]
    cleaned, _before, removals = clean_user_turn("see `code` here")
    assert "code" not in cleaned and removals["inline_code"]
    cleaned, _before, removals = clean_user_turn("go to https://example.com/a now")
    assert "http" not in cleaned and removals["url_or_email"]
    cleaned, _before, removals = clean_user_turn("mail me a@b.co please")
    assert "a@b.co" not in cleaned and removals["url_or_email"]
    cleaned, _before, removals = clean_user_turn("def foo():\n    return 1\nسلام")
    assert "def foo" not in cleaned and "سلام" in cleaned and removals["code_like_line"]
    cleaned, _before, removals = clean_user_turn("چگونه QEMU را در arch linux اجرا کنم")
    assert "QEMU" in cleaned and "arch linux" in cleaned and not removals["code_token"]
    cleaned, _before, removals = clean_user_turn("evanescent field")
    assert cleaned.strip() == "evanescent field"
    cleaned, before, removals = clean_user_turn("use request.security here")
    assert "request.security" not in cleaned and removals["code_token"]
    assert removals["code_token_count"] == 1
    assert step1.script_label(cleaned) == step1.script_label(before)
    assert not log_or_code_inline_flag([removals], [step1.script_label(cleaned)], [step1.script_label(before)])
    cleaned, _before, removals = clean_user_turn("open C:\\Users\\a\\file.txt please")
    assert "C:\\" not in cleaned and removals["log_or_path"]
    assert log_or_code_inline_flag([removals], ["en"], ["en"])
    assert log_or_code_inline_flag([{"log_or_path": False, "code_token_count": 3}], ["fa"], ["fa"])
    assert log_or_code_inline_flag([{"log_or_path": False, "code_token_count": 1}], ["fa"], ["mixed"])
    assert flag_translation("این متن را بازنگری کن")
    assert flag_translation("اصلاح کن")
    assert flag_translation("ویراستاری")
    assert flag_translation("Please fix the grammar")
    assert flag_translation("Correct the grammar here")
    assert is_code_like_line("{" * 5 + "a" * 5)
    assert not is_code_like_line("سلام این یک جمله معمولی است")
    assert not is_code_like_line("default value")
    assert is_code_like_line("def f():")
    assert is_code_like_line("<div>")
    assert is_code_like_line("SELECT * FROM t")
    assert flag_translation("Please translate this")
    assert flag_translation("به فارسی بنویس")
    assert flag_translation("rewrite this")
    assert flag_translation("به انگلسی")
    assert flag_translation("بازنویسی کن")
    assert not flag_translation("سلام")
    assert is_finglish_turn("slm", "en")
    assert is_finglish_turn("man mikham", "mixed")
    assert not is_finglish_turn("hello world", "en")
    assert not is_finglish_turn("to be or not to be", "en")
    assert not is_finglish_turn("how to identify unknown material by NIST ms/ms library", "en")
    assert not is_finglish_turn(("Alan went to the store. " * 30), "en")
    assert not is_finglish_turn("slm", "fa")
    assert not is_code_token("level;")
    assert not is_code_token("(or")
    assert is_code_token("{if(randomnumber")
    assert is_code_token("->")
    assert is_code_token("request.security")
    assert flag_pasted("word " * 201)
    assert flag_not_persian_letters("یہ ے ہے")
    assert not flag_not_persian_letters("سلام")
    suggestion = auto_suggestions(["en", "fa"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "between_turns"
    assert suggestion["auto_direction"] == "en_to_fa"
    assert suggestion["auto_first_switch_turn"] == 2
    assert suggestion["auto_first_event"] == "switch"
    suggestion = auto_suggestions(["fa", "en", "mixed"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "both"
    assert suggestion["auto_direction"] == "fa_to_en"
    assert suggestion["auto_first_switch_turn"] == 2
    assert suggestion["auto_first_event"] == "switch"
    suggestion = auto_suggestions(["fa", "mixed", "en"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "both"
    assert suggestion["auto_direction"] == "fa_to_en"
    assert suggestion["auto_first_switch_turn"] == 2
    assert suggestion["auto_first_event"] == "mix"
    suggestion = auto_suggestions(["mixed", "fa"], step1.has_language_switch)
    assert suggestion["auto_switch_type"] == "intra_sentential"
    assert suggestion["auto_direction"] == "mixed_only"
    assert suggestion["auto_first_switch_turn"] == 1
    assert suggestion["auto_first_event"] == "mix"


def stratified_main_sample(no_flags: list[dict], n: int, seed: int) -> tuple[list[dict], dict[str, int]]:
    by_type: dict[str, list[dict]] = {}
    for record in no_flags:
        by_type.setdefault(record["auto_switch_type"], []).append(record)
    for rows in by_type.values():
        rows.sort(key=lambda record: record["conversation_hash"])
    types = sorted(by_type)
    total = len(no_flags)
    quotas = {}
    remainders = []
    assigned = 0
    for name in types:
        exact = n * len(by_type[name]) / total if total else 0
        base = int(exact)
        quotas[name] = min(base, len(by_type[name]))
        assigned += quotas[name]
        remainders.append((exact - base, name))
    leftover = n - assigned
    remainders.sort(key=lambda item: (-item[0], item[1]))
    for _fraction, name in remainders:
        if leftover <= 0:
            break
        spare = len(by_type[name]) - quotas[name]
        if spare <= 0:
            continue
        quotas[name] += 1
        leftover -= 1
    if leftover > 0:
        for name in types:
            if leftover <= 0:
                break
            spare = len(by_type[name]) - quotas[name]
            take = min(spare, leftover)
            quotas[name] += take
            leftover -= take
    rng = random.Random(seed)
    picked = []
    strata = {}
    for name in types:
        pool = by_type[name]
        k = quotas[name]
        chosen = list(pool) if k >= len(pool) else rng.sample(pool, k)
        strata[name] = len(chosen)
        picked.extend(chosen)
    random.Random(seed).shuffle(picked)
    return picked, strata


def sample_group(kept: list[dict], predicate, limit: int, used: set, rng: random.Random) -> list[dict]:
    pool = [record for record in kept if predicate(record) and record["conversation_hash"] not in used]
    pool.sort(key=lambda record: record["conversation_hash"])
    take = min(limit, len(pool))
    sample = list(pool) if take == len(pool) else rng.sample(pool, take)
    for record in sample:
        used.add(record["conversation_hash"])
    return sample


def sample_flag_audit(kept: list[dict], seed: int) -> tuple[list[dict], dict[str, int]]:
    rng = random.Random(seed)
    used = set()
    translation = sample_group(kept, lambda record: "flag_translation" in record["flags"], 15, used, rng)
    not_persian = sample_group(kept, lambda record: "flag_not_persian" in record["flags"], 15, used, rng)
    finglish_rows = [record for record in kept if "flag_finglish" in record["flags"]]
    finglish_rows.sort(key=lambda record: record["conversation_hash"])
    finglish = []
    for record in finglish_rows:
        if record["conversation_hash"] not in used:
            used.add(record["conversation_hash"])
            finglish.append(record)
    chosen = translation + not_persian + finglish
    counts = {
        "flag_translation": len(translation),
        "flag_not_persian": len(not_persian),
        "flag_finglish": sum("flag_finglish" in record["flags"] for record in chosen),
    }
    return chosen, counts


def main_sample_pool(kept: list[dict], audit_hashes: set) -> list[dict]:
    return [
        record
        for record in kept
        if "flag_translation" not in record["flags"]
        and "flag_not_persian" not in record["flags"]
        and record["conversation_hash"] not in audit_hashes
    ]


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

    flag_audit, audit_counts = sample_flag_audit(kept, 1234)
    audit_hashes = {record["conversation_hash"] for record in flag_audit}
    sample_pool = main_sample_pool(kept, audit_hashes)
    main_sample, strata = stratified_main_sample(sample_pool, 300, 1234)

    INTERIM.mkdir(parents=True, exist_ok=True)
    COUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(CANDIDATES_PATH, kept)
    write_jsonl(DROPPED_PATH, dropped)
    write_codebook_md()
    write_workbook(main_sample, flag_audit, kept)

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
        "main_sample": {
            "rows": len(main_sample),
            "pool": len(sample_pool),
            "by_auto_switch_type": strata,
            "flags_inside": flag_counts(main_sample),
        },
        "flag_audit": {
            "rows": len(flag_audit),
            "by_flag": audit_counts,
        },
        "all_candidates_rows": len(kept),
    }
    COUNTS_PATH.write_text(json.dumps(counts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False, indent=2))

    print("MAIN_SAMPLE_POOL", len(sample_pool))
    print("MAIN_SAMPLE_STRATA")
    for name, size in strata.items():
        print(name, size)
    print("MAIN_SAMPLE_FLAGS")
    inside = flag_counts(main_sample)
    for name in list(FLAG_ORDER) + ["no_flags"]:
        print(name, inside[name])

    review_hashes = [
        "dc6fbd7c67a594621bdd9e053a0d975e",
        "393ecf9df292eb808d9012e04d31fdcc",
        "3bf25d12a4353fed092fe558fa4aa341",
    ]
    by_hash = {record["conversation_hash"]: record for record in kept}
    by_hash.update({record["conversation_hash"]: record for record in dropped_all})
    print("REVIEW_HASHES")
    for digest in review_hashes:
        record = by_hash.get(digest)
        if record is None:
            print(digest, "MISSING")
            continue
        print(digest)
        print(", ".join(record["flags"]) if record["flags"] else "(none)")
        print(
            record["auto_switch_type"],
            record["auto_direction"],
            record["auto_first_switch_turn"],
            record["auto_first_event"],
        )
    main_hashes = {record["conversation_hash"] for record in main_sample}
    finglish_hashes = {record["conversation_hash"] for record in kept if "flag_finglish" in record["flags"]}
    assert not (main_hashes & audit_hashes)
    assert finglish_hashes <= audit_hashes
    print("DC6_IN_MAIN_SAMPLE", "yes" if "dc6fbd7c67a594621bdd9e053a0d975e" in main_hashes else "no")


if __name__ == "__main__":
    main()
