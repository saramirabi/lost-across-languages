"""Select Study 2 seed conversations from the pinned Persian extract.

Topics are assigned only by a local LM Studio server at 127.0.0.1:1234.
The review workbook contains user-turn text and is written under data/interim/.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import urllib.error
import urllib.request
from pathlib import Path

DATASET_REVISION_PREFIX = "f12f35c"
LLM_SEED = 1234
SAMPLE_SEED = 1234
TEMPERATURE = 0
SAMPLE_PER_TOPIC = 30
RESERVE_PER_TOPIC = 10
PILOT_PER_TOPIC = 5
MAX_USER_CHARS = 12000
LMSTUDIO_URL = "http://127.0.0.1:1234/v1"
TOPICS = ("writing help", "study help", "coding", "everyday advice")
ALL_TOPICS = TOPICS + ("other",)
REVIEW_COLUMNS = (
    "conversation_hash",
    "topic",
    "pilot",
    "n_user_turns",
    "user_turns",
    "TOPIC_OK",
    "CORRECT_TOPIC",
    "USABLE",
    "NOTES",
)
BLANK_COLUMNS = ("TOPIC_OK", "CORRECT_TOPIC", "USABLE", "NOTES")
PUBLIC_FIELDS = (
    "conversation_hash",
    "topic",
    "pilot",
    "n_user_turns",
    "reserve",
    "prompt_truncated",
)

ROOT = Path(__file__).resolve().parents[2]
PERSIAN_PATH = ROOT / "data" / "raw" / "wildchat_persian_labelled.jsonl"
COUNTS_PATH = ROOT / "results" / "step01_counts.json"
POOL_COUNTS_PATH = ROOT / "results" / "step05_pool_counts.json"
SEEDS_PATH = ROOT / "results" / "step05_seeds.json"
REVIEW_PATH = ROOT / "data" / "interim" / "study2_seed_review.xlsx"
CACHE_PATH = ROOT / "data" / "interim" / "study2_topic_labels.jsonl"

_STEP2 = None


class TooFewTopics(Exception):
    def __init__(self, counts: dict[str, int]):
        self.counts = dict(counts)
        detail = ", ".join(f"{topic}: {counts[topic]}" for topic in TOPICS if topic in counts)
        super().__init__(
            "too few conversations for 30 seeds and 10 reserves (" + detail + ")"
        )


class TopicParseError(Exception):
    def __init__(self, conversation_hash: str, reply_length: int):
        self.conversation_hash = conversation_hash
        self.reply_length = reply_length
        super().__init__(
            f"unparsed topic for {conversation_hash} (reply length {reply_length})"
        )


def load_step2():
    global _STEP2
    if _STEP2 is None:
        path = ROOT / "scripts" / "02_build_study1_sheet.py"
        spec = importlib.util.spec_from_file_location("study1_sheet_step2", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _STEP2 = module
    return _STEP2


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_revision(counts_path: Path = COUNTS_PATH) -> str:
    payload = json.loads(counts_path.read_text(encoding="utf-8"))
    revision = payload.get("dataset_revision")
    if not isinstance(revision, str) or not revision.startswith(DATASET_REVISION_PREFIX):
        raise SystemExit(f"dataset revision is not {DATASET_REVISION_PREFIX}: {revision}")
    return revision


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def step2_flags(row: dict) -> set[str]:
    """Same translation and non-Persian flags as Study 1, on the original user text."""
    step2 = load_step2()
    flags: set[str] = set()
    if row.get("language") in step2.NOT_PERSIAN_LANGUAGES:
        flags.add("flag_not_persian")
    for turn in step2.user_turns(row):
        text = step2.as_text(turn.get("content"))
        if "flag_translation" not in flags and step2.flag_translation(text):
            flags.add("flag_translation")
        if "flag_not_persian" not in flags and step2.flag_not_persian_letters(text):
            flags.add("flag_not_persian")
        if "flag_translation" in flags and "flag_not_persian" in flags:
            break
    return flags


def step2_turn_texts(row: dict) -> list[str]:
    step2 = load_step2()
    return [step2.as_text(turn.get("content")) for turn in step2.user_turns(row)]


def step2_is_toxic(row: dict) -> bool:
    return load_step2().is_toxic(row)


def apply_filters(rows: list[dict], flagger, turn_texts, is_toxic) -> tuple[list[dict], dict[str, int]]:
    """Return the eligible pool and the remaining count after each filter."""
    counts = {"after_load": len(rows)}
    valid = []
    for row in rows:
        digest = row.get("conversation_hash")
        if isinstance(digest, str) and digest.strip():
            valid.append(row)
    counts["after_valid_hash"] = len(valid)

    seen = set()
    unique = []
    for row in valid:
        digest = row["conversation_hash"]
        if digest in seen:
            continue
        seen.add(digest)
        unique.append(row)
    counts["after_dedup"] = len(unique)

    persian = [row for row in unique if row.get("language") == "Persian"]
    counts["after_language_persian"] = len(persian)

    non_toxic = [row for row in persian if not is_toxic(row)]
    counts["after_non_toxic"] = len(non_toxic)

    long_enough = []
    for row in non_toxic:
        texts = turn_texts(row)
        if len(texts) >= 2:
            long_enough.append((row, texts))
    counts["after_at_least_two_user_turns"] = len(long_enough)

    without_translation = []
    for row, texts in long_enough:
        flags = flagger(row)
        if "flag_translation" not in flags:
            without_translation.append((row, texts, flags))
    counts["after_exclude_translation_or_rewrite"] = len(without_translation)

    kept = []
    for row, texts, flags in without_translation:
        if "flag_not_persian" in flags:
            continue
        kept.append(
            {
                "conversation_hash": row["conversation_hash"],
                "n_user_turns": len(texts),
                "user_turns": texts,
            }
        )
    counts["after_exclude_not_persian"] = len(kept)
    return kept, counts


def render_user_turns(texts: list[str], limit: int = MAX_USER_CHARS) -> tuple[str, bool]:
    chunks = []
    used = 0
    for index, text in enumerate(texts, start=1):
        piece = f"U{index}: {text}"
        extra = len(piece) + (1 if chunks else 0)
        if used + extra > limit:
            remaining = limit - used - (1 if chunks else 0)
            if remaining > 0:
                chunks.append(piece[:remaining])
            chunks.append("[truncated]")
            return "\n".join(chunks), True
        chunks.append(piece)
        used += extra
    return "\n".join(chunks), False


def topic_prompt(texts: list[str]) -> tuple[str, str, bool]:
    rendered, truncated = render_user_turns(texts)
    system = (
        "Reply with exactly one label and no other words:\n"
        "writing help\n"
        "study help\n"
        "coding\n"
        "everyday advice\n"
        "other"
    )
    user = (
        "Choose the one label that best fits these user turns.\n"
        "writing help: help producing or improving a piece of writing.\n"
        "study help: help learning, studying, or understanding course material.\n"
        "coding: help with programming or software.\n"
        "everyday advice: practical advice about daily life.\n"
        "other: none of those, more than one of them, or unclear.\n\n"
        "User turns:\n"
        f"{rendered}"
    )
    return system, user, truncated


def parse_topic(reply: str) -> str | None:
    """Accept only an exact label. Do not search the reply for topic words."""
    if not isinstance(reply, str):
        return None
    key = " ".join(reply.strip().split()).casefold()
    for label in ALL_TOPICS:
        if key == label:
            return label
    return None


def assert_local_lmstudio(url: str) -> None:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError(f"LM Studio URL must be local: {url}")
    if parsed.port != 1234:
        raise ValueError(f"LM Studio URL must use port 1234: {url}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("LM Studio redirect refused")


def _opener():
    return urllib.request.build_opener(_NoRedirect)


def probe_lmstudio(url: str = LMSTUDIO_URL, timeout: float = 3) -> dict | None:
    assert_local_lmstudio(url)
    request = urllib.request.Request(url.rstrip("/") + "/models")
    try:
        with _opener().open(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, RuntimeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def model_id_from_payload(payload: dict, preferred: str | None = None) -> str:
    ids = []
    for item in payload.get("data") or []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
            ids.append(item["id"])
    if preferred:
        if preferred not in ids:
            raise RuntimeError("LAL_LMSTUDIO_MODEL is not loaded in LM Studio")
        return preferred
    if not ids:
        raise RuntimeError("LM Studio has no model loaded")
    return ids[0]


def chat_completion(url: str, model: str, system: str, user: str, timeout: float = 180) -> str:
    assert_local_lmstudio(url)
    body = {
        "model": model,
        "temperature": TEMPERATURE,
        "seed": LLM_SEED,
        "max_tokens": 16,
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url.rstrip("/") + "/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _opener().open(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload["choices"][0]["message"]["content"]


def assign_topics(pool: list[dict], url: str, model: str, cache_path: Path) -> list[dict]:
    """Label every pool row. Cache stores the hash and the label, never the turns."""
    cached = _read_cache(cache_path, model)
    labelled = []
    pending = []
    for row in pool:
        hit = cached.get(row["conversation_hash"])
        if hit is None:
            pending.append(row)
            continue
        labelled.append(_with_topic(row, hit["topic"], hit["prompt_truncated"]))
    total = len(pool)
    done = len(labelled)
    for row in pending:
        system, user, truncated = topic_prompt(row["user_turns"])
        reply = chat_completion(url, model, system, user)
        topic = parse_topic(reply)
        if topic is None:
            raise TopicParseError(row["conversation_hash"], len(reply or ""))
        record = {"topic": topic, "prompt_truncated": truncated}
        _append_cache(cache_path, row["conversation_hash"], model, record)
        labelled.append(_with_topic(row, topic, truncated))
        done += 1
        if done % 50 == 0 or done == total:
            print(f"classified {done} {total}")
    return labelled


def _with_topic(row: dict, topic: str, truncated: bool) -> dict:
    return {
        "conversation_hash": row["conversation_hash"],
        "n_user_turns": row["n_user_turns"],
        "user_turns": row["user_turns"],
        "topic": topic,
        "prompt_truncated": truncated,
    }


def _read_cache(path: Path, model: str) -> dict[str, dict]:
    found = {}
    if not path.exists():
        return found
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("model") != model:
                continue
            topic = row.get("topic")
            if topic not in ALL_TOPICS:
                continue
            found[row["conversation_hash"]] = {
                "topic": topic,
                "prompt_truncated": bool(row.get("prompt_truncated")),
            }
    return found


def _append_cache(path: Path, digest: str, model: str, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "conversation_hash": digest,
        "model": model,
        "topic": record["topic"],
        "prompt_truncated": record["prompt_truncated"],
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=True) + "\n")


def draw_sample(labelled: list[dict], seed: int = SAMPLE_SEED) -> tuple[list[dict], list[dict]]:
    grouped = {topic: [] for topic in ALL_TOPICS}
    for row in labelled:
        grouped[row["topic"]].append(row)
    short = {
        topic: len(grouped[topic])
        for topic in TOPICS
        if len(grouped[topic]) < SAMPLE_PER_TOPIC + RESERVE_PER_TOPIC
    }
    if short:
        raise TooFewTopics(short)

    seeds = []
    reserves = []
    for topic in TOPICS:
        population = sorted(grouped[topic], key=lambda row: row["conversation_hash"])
        picked = random.Random(seed).sample(population, SAMPLE_PER_TOPIC + RESERVE_PER_TOPIC)
        chosen = picked[:SAMPLE_PER_TOPIC]
        held = picked[SAMPLE_PER_TOPIC:]
        pilot_rows = random.Random(seed).sample(list(chosen), PILOT_PER_TOPIC)
        pilot_hashes = {row["conversation_hash"] for row in pilot_rows}
        for row in chosen:
            seeds.append(_public_draw(row, pilot=row["conversation_hash"] in pilot_hashes, reserve=False))
        for row in held:
            reserves.append(_public_draw(row, pilot=False, reserve=True))
    return seeds, reserves


def _public_draw(row: dict, pilot: bool, reserve: bool) -> dict:
    drawn = dict(row)
    drawn["pilot"] = pilot
    drawn["reserve"] = reserve
    return drawn


def public_record(row: dict) -> dict:
    return {field: row[field] for field in PUBLIC_FIELDS}


def topic_counts(labelled: list[dict]) -> dict[str, int]:
    counts = {topic: 0 for topic in ALL_TOPICS}
    for row in labelled:
        counts[row["topic"]] += 1
    return counts


def pool_document(revision: str, source_sha: str, filters: dict[str, int], lmstudio: str) -> dict:
    return {
        "dataset_revision": revision,
        "source": "data/raw/wildchat_persian_labelled.jsonl",
        "input_sha256": source_sha,
        "llm_seed": LLM_SEED,
        "sample_seed": SAMPLE_SEED,
        "temperature": TEMPERATURE,
        "filters": filters,
        "topics": "PENDING",
        "lmstudio": lmstudio,
    }


def seeds_document(
    revision: str,
    source_sha: str,
    filters: dict[str, int],
    model: str,
    labelled: list[dict],
    seeds: list[dict],
    reserves: list[dict],
) -> dict:
    return {
        "dataset_revision": revision,
        "source": "data/raw/wildchat_persian_labelled.jsonl",
        "input_sha256": source_sha,
        "llm_seed": LLM_SEED,
        "sample_seed": SAMPLE_SEED,
        "temperature": TEMPERATURE,
        "lmstudio_model": model,
        "filters": filters,
        "topic_counts": topic_counts(labelled),
        "seeds": [public_record(row) for row in seeds],
        "reserves": [public_record(row) for row in reserves],
    }


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")


def write_review_workbook(path: Path, seeds: list[dict], reserves: list[dict]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    step2 = load_step2()
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    _fill_sheet(workbook.active, "seeds", seeds, step2.xlsx_text)
    _fill_sheet(workbook.create_sheet("reserves"), "reserves", reserves, step2.xlsx_text)
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
    workbook.save(path)


def _fill_sheet(sheet, title: str, rows: list[dict], clean) -> None:
    sheet.title = title
    sheet.append(list(REVIEW_COLUMNS))
    for row in rows:
        turns = "\n\n".join(
            f"U{index}: {text}" for index, text in enumerate(row["user_turns"], start=1)
        )
        values = {
            "conversation_hash": row["conversation_hash"],
            "topic": row["topic"],
            "pilot": "yes" if row["pilot"] else "no",
            "n_user_turns": row["n_user_turns"],
            "user_turns": clean(turns),
            "TOPIC_OK": None,
            "CORRECT_TOPIC": None,
            "USABLE": None,
            "NOTES": None,
        }
        sheet.append([values[column] for column in REVIEW_COLUMNS])


def laptop_instructions() -> str:
    return (
        "LM Studio is not reachable at http://127.0.0.1:1234/v1.\n"
        "Topics were not assigned. No paid API was called and no keyword rules were used.\n"
        "Run this on the laptop that has the Step 1 file and LM Studio:\n"
        "1. Copy data/raw/wildchat_persian_labelled.jsonl into the repo if it is not already there.\n"
        "   The committed pool file records input_sha256. The script stops if results/step01_counts.json\n"
        "   is not revision f12f35c.\n"
        "2. Open LM Studio, load one chat model, and start the local server at http://127.0.0.1:1234.\n"
        "   Check with: curl http://127.0.0.1:1234/v1/models\n"
        "   Optional: set LAL_LMSTUDIO_MODEL to one id from that list. Otherwise the first id is used.\n"
        "3. From the repository root, with the project virtualenv:\n"
        "   .venv/bin/python scripts/05_select_seed_conversations.py\n"
        "The script sends user turns only to that local server, with temperature 0 and seed 1234.\n"
        "It then draws 30 seeds and 10 reserves per topic, marks 5 pilot seeds per topic,\n"
        "and writes data/interim/study2_seed_review.xlsx. That workbook contains conversation\n"
        "text and must not be committed. Commit results/step05_seeds.json, which has hashes,\n"
        "topics and counts only.\n"
        "If a topic has fewer than 40 conversations, the script prints the counts and stops\n"
        "without choosing a smaller sample."
    )


def print_filters(filters: dict[str, int]) -> None:
    for name, count in filters.items():
        print(f"{name} {count}")


def run(root: Path = ROOT, environ: dict | None = None) -> int:
    import os

    env = os.environ if environ is None else environ
    counts_path = root / "results" / "step01_counts.json"
    source = root / "data" / "raw" / "wildchat_persian_labelled.jsonl"
    pool_path = root / "results" / "step05_pool_counts.json"
    seeds_path = root / "results" / "step05_seeds.json"
    review_path = root / "data" / "interim" / "study2_seed_review.xlsx"
    cache_path = root / "data" / "interim" / "study2_topic_labels.jsonl"

    revision = check_revision(counts_path)
    source_sha = file_sha256(source)
    rows = load_jsonl(source)
    pool, filters = apply_filters(rows, step2_flags, step2_turn_texts, step2_is_toxic)
    print_filters(filters)
    print(f"dataset_revision {revision}")
    print(f"input_sha256 {source_sha}")

    payload = probe_lmstudio(LMSTUDIO_URL)
    if payload is None:
        write_json(pool_path, pool_document(revision, source_sha, filters, "not_reachable"))
        print(laptop_instructions())
        return 3

    preferred = env.get("LAL_LMSTUDIO_MODEL") or None
    model = model_id_from_payload(payload, preferred)
    print(f"lmstudio_model {model}")
    labelled = assign_topics(pool, LMSTUDIO_URL, model, cache_path)
    counts = topic_counts(labelled)
    print("topic_counts")
    for topic in ALL_TOPICS:
        print(f"{topic} {counts[topic]}")
    try:
        seeds, reserves = draw_sample(labelled, SAMPLE_SEED)
    except TooFewTopics as exc:
        pending = pool_document(revision, source_sha, filters, "reachable")
        pending["topic_counts"] = counts
        pending["topics"] = "TOO_FEW"
        pending["too_few"] = exc.counts
        write_json(pool_path, pending)
        print(str(exc))
        print("No sample was drawn. Tell me how to proceed.")
        return 4

    write_review_workbook(review_path, seeds, reserves)
    write_json(
        seeds_path,
        seeds_document(revision, source_sha, filters, model, labelled, seeds, reserves),
    )
    write_json(pool_path, pool_document(revision, source_sha, filters, "reachable"))
    print(f"seeds {len(seeds)}")
    print(f"reserves {len(reserves)}")
    print(f"pilot {sum(row['pilot'] for row in seeds)}")
    print(f"review_sheet {review_path}")
    print(f"wrote {seeds_path}")
    return 0
