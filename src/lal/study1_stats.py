"""Study 1 label statistics.

Reads only the pinned labelling workbook and, if present, a second-rater
workbook. Dataset revision is the WildChat pin f12f35c. Outputs are hashes,
labels and counts. Conversation text is never written.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from pathlib import Path

SEED = 42
Z95 = 1.959963984540054
POOL_N = 710
MAIN_N = 300
AUDIT_N = 37
DATASET_REVISION = "f12f35c1a0a6084770f68fa40a6167d36b1984e1"
UNLABELLED_WORKBOOK_SHA256 = "613e6b8edad7cfb87d804d6e8eea226274f1124c639d5247d179f0132f35708d"
WORKBOOK_SHA256 = "536ce7c35b76b983f476a6185f3c517bd1557ba62f5426926ff624fbba6bc90c"
BOOTSTRAP_DRAWS = 10000

KEEP_VALUES = {"yes", "no"}
EXCLUDE_VALUES = {
    "code_or_log",
    "pasted_text",
    "translation_or_rewrite",
    "not_persian",
    "finglish_only",
    "no_real_switch",
    "other",
}
SWITCH_VALUES = {"between_turns", "intra_sentential", "both"}
DIRECTION_VALUES = {"fa_to_en", "en_to_fa", "both", "mixed_only"}
FINGLISH_VALUES = {"yes", "no"}
INSERTED_VALUES = {
    "technical_term",
    "named_entity",
    "whole_clause",
    "quoted_content",
    "mixed",
    "other",
}
BETWEEN_TURN = {"between_turns", "both"}
MIXING = {"intra_sentential", "both"}
FLAG_REASON = {
    "flag_translation": "translation_or_rewrite",
    "flag_not_persian": "not_persian",
    "flag_finglish": "finglish_only",
    "flag_pasted": "pasted_text",
    "flag_code_removed": "code_or_log",
    "flag_log_or_code_inline": "code_or_log",
}
LABEL_FIELDS = (
    "KEEP",
    "EXCLUDE_REASON",
    "SWITCH_TYPE",
    "DIRECTION",
    "FINGLISH",
    "FIRST_SWITCH_TURN",
    "INSERTED",
)
READ_FIELDS = ("conversation_hash", "n_user_turns", "flags", *LABEL_FIELDS)

ROOT = Path(__file__).resolve().parents[2]
WORKBOOK_PATH = ROOT / "data" / "interim" / "study1_labelling.xlsx"
SECOND_RATER_CANDIDATES = (
    ROOT / "data" / "interim" / "study1_second_rater.xlsx",
    ROOT / "data" / "interim" / "study1_rater2.xlsx",
    ROOT / "data" / "labels" / "study1_second_rater.xlsx",
    ROOT / "data" / "labels" / "study1_rater2.xlsx",
)
COUNTS_PATH = ROOT / "results" / "step01_counts.json"
SAMPLE_HASHES_PATH = ROOT / "results" / "study1_sample_hashes.json"
JSON_PATH = ROOT / "results" / "step04_study1_stats.json"
REPORT_PATH = ROOT / "results" / "step04_study1_report.md"


def wilson_interval(successes: int, n: int, z: float = Z95) -> dict:
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    phat = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (phat + z2 / (2 * n)) / denom
    margin = z * math.sqrt(phat * (1 - phat) / n + z2 / (4 * n * n)) / denom
    return {
        "successes": successes,
        "n": n,
        "p": phat,
        "low": max(0.0, centre - margin),
        "high": min(1.0, centre + margin),
    }


def wilson_fpc_interval(successes: int, n: int, population: int, z: float = Z95) -> dict:
    """Wilson score interval with SRS finite-population correction.

    The score equation uses variance p(1-p)/n * (N-n)/(N-1).
    """
    if population < n:
        raise ValueError("population must be at least n")
    if population <= 1:
        raise ValueError("population must be greater than 1")
    base = wilson_interval(successes, n, z)
    phat = base["p"]
    fpc = (population - n) / (population - 1)
    c = (z * z) * fpc / n
    if c == 0:
        low = high = phat
    else:
        disc = (2 * phat + c) ** 2 - 4 * (1 + c) * phat * phat
        root = math.sqrt(max(0.0, disc))
        denom = 2 * (1 + c)
        low = (2 * phat + c - root) / denom
        high = (2 * phat + c + root) / denom
    return {
        "successes": successes,
        "n": n,
        "population": population,
        "p": phat,
        "fpc": fpc,
        "low": max(0.0, low),
        "high": min(1.0, high),
    }


def cohens_kappa(left: list, right: list) -> float | None:
    if len(left) != len(right):
        raise ValueError("ratings must have the same length")
    n = len(left)
    if n == 0:
        raise ValueError("ratings must not be empty")
    labels = set(left) | set(right)
    po = sum(a == b for a, b in zip(left, right)) / n
    pe = 0.0
    for label in labels:
        pe += (left.count(label) / n) * (right.count(label) / n)
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def bootstrap_kappa_ci(
    left: list,
    right: list,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = SEED,
    alpha: float = 0.05,
) -> dict:
    point = cohens_kappa(left, right)
    rng = random.Random(seed)
    n = len(left)
    samples = []
    undefined = 0
    for _ in range(draws):
        idx = [rng.randrange(n) for _ in range(n)]
        kappa = cohens_kappa([left[i] for i in idx], [right[i] for i in idx])
        if kappa is None:
            undefined += 1
        else:
            samples.append(kappa)
    samples.sort()
    low = _percentile(samples, alpha / 2)
    high = _percentile(samples, 1 - alpha / 2)
    return {
        "kappa": point,
        "low": low,
        "high": high,
        "draws": draws,
        "defined_draws": len(samples),
        "undefined_draws": undefined,
        "seed": seed,
    }


def _percentile(sorted_values: list[float], probability: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = probability * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def raw_agreement(left: list, right: list) -> float:
    if len(left) != len(right) or not left:
        raise ValueError("ratings must be non-empty and aligned")
    return sum(a == b for a, b in zip(left, right)) / len(left)


def confusion_matrix(left: list, right: list) -> dict:
    labels = sorted({str(item) for item in left} | {str(item) for item in right})
    counts = {row: {col: 0 for col in labels} for row in labels}
    for a, b in zip(left, right):
        counts[str(a)][str(b)] += 1
    return {"rows": "rater_1", "columns": "rater_2", "labels": labels, "counts": counts}


def _whole(value: float) -> bool:
    return abs(value - round(value)) < 1e-9


def summarise_turns(turns: list[int]) -> dict:
    n = len(turns)
    distribution = {}
    for turn in sorted(turns):
        distribution[str(turn)] = distribution.get(str(turn), 0) + 1
    if n == 0:
        return {
            "n": 0,
            "median": None,
            "q1": None,
            "q3": None,
            "iqr": None,
            "distribution": distribution,
        }
    median = statistics.median(turns)
    if n == 1:
        q1 = q3 = float(turns[0])
    else:
        quartiles = statistics.quantiles(turns, n=4, method="inclusive")
        q1, q3 = quartiles[0], quartiles[2]
    return {
        "n": n,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "distribution": distribution,
    }


def choose_c2(turns: list[int]) -> dict:
    summary = summarise_turns(turns)
    n = summary["n"]
    median = summary["median"]
    if n < 30:
        summary["c2"] = 4
        summary["c2_reason"] = "n < 30, so C2 is turn 4"
        return summary
    if median is None or not _whole(median) or median < 3 or median > 5:
        summary["c2"] = None
        summary["c2_reason"] = (
            "The median is not a whole number from 3 to 5. No C2 value was chosen."
        )
        summary["ask_user"] = True
        return summary
    summary["c2"] = int(round(median))
    summary["c2_reason"] = "C2 is the median first-switch turn"
    return summary


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _text(value) -> str | None:
    if _blank(value):
        return None
    return str(value).strip()


def validate_row(row: dict) -> list[str]:
    problems = []
    keep = _text(row.get("KEEP"))
    if keep not in KEEP_VALUES:
        problems.append("KEEP missing" if keep is None else f"KEEP invalid: {keep}")
        return problems
    reason = _text(row.get("EXCLUDE_REASON"))
    if keep == "no":
        if reason is None:
            problems.append("EXCLUDE_REASON missing")
        elif reason not in EXCLUDE_VALUES:
            problems.append(f"EXCLUDE_REASON invalid: {reason}")
    elif reason is not None:
        problems.append("EXCLUDE_REASON set while KEEP is yes")
    if keep == "no":
        return problems
    switch = _text(row.get("SWITCH_TYPE"))
    direction = _text(row.get("DIRECTION"))
    finglish = _text(row.get("FINGLISH"))
    inserted = _text(row.get("INSERTED"))
    if switch is None:
        problems.append("SWITCH_TYPE missing")
    elif switch not in SWITCH_VALUES:
        problems.append(f"SWITCH_TYPE invalid: {switch}")
    if direction is None:
        problems.append("DIRECTION missing")
    elif direction not in DIRECTION_VALUES:
        problems.append(f"DIRECTION invalid: {direction}")
    if finglish is None:
        problems.append("FINGLISH missing")
    elif finglish not in FINGLISH_VALUES:
        problems.append(f"FINGLISH invalid: {finglish}")
    turn = row.get("FIRST_SWITCH_TURN")
    n_turns = row.get("n_user_turns")
    if _blank(turn):
        problems.append("FIRST_SWITCH_TURN missing")
    else:
        try:
            turn_n = int(turn)
            if isinstance(turn, float) and not turn.is_integer():
                raise ValueError
            if str(turn).strip() != str(turn_n) and not (isinstance(turn, (int, float))):
                raise ValueError
        except (TypeError, ValueError):
            problems.append(f"FIRST_SWITCH_TURN invalid: {turn}")
        else:
            if turn_n < 1:
                problems.append("FIRST_SWITCH_TURN below 1")
            if switch in BETWEEN_TURN and turn_n < 2:
                problems.append(f"FIRST_SWITCH_TURN below 2 for a between-turn switch: {turn_n}")
            if isinstance(n_turns, int) and turn_n > n_turns:
                problems.append("FIRST_SWITCH_TURN larger than n_user_turns")
    if switch in MIXING:
        if inserted is None:
            problems.append("INSERTED missing")
        elif inserted not in INSERTED_VALUES:
            problems.append(f"INSERTED invalid: {inserted}")
    elif inserted is not None and inserted not in INSERTED_VALUES:
        problems.append(f"INSERTED invalid: {inserted}")
    return problems


def load_sample_hashes() -> dict[str, list[str]]:
    payload = json.loads(SAMPLE_HASHES_PATH.read_text(encoding="utf-8"))
    if payload.get("unlabelled_workbook_sha256") != UNLABELLED_WORKBOOK_SHA256:
        raise SystemExit("sample hash file is not pinned to the original unlabelled workbook")
    loaded = {}
    for name, expected_n in (("main_sample", MAIN_N), ("flag_audit", AUDIT_N)):
        hashes = payload[name]
        if len(hashes) != expected_n or len(set(hashes)) != expected_n:
            raise SystemExit(f"{name} sample hashes are not {expected_n} unique rows")
        loaded[name] = hashes
    if set(loaded["main_sample"]) & set(loaded["flag_audit"]):
        raise SystemExit("a hash is in both the main sample and the flag audit")
    return loaded


def validate_sheet(
    rows: list[dict],
    expected_n: int,
    name: str,
    expected_hashes: set[str] | None = None,
) -> dict:
    failures = []
    if len(rows) != expected_n:
        failures.append({"hash": None, "problems": [f"{name} row count is {len(rows)}, expected {expected_n}"]})
    seen = {}
    for row in rows:
        digest = _text(row.get("conversation_hash")) or ""
        problems = []
        if not digest:
            problems.append("conversation_hash missing")
        elif digest in seen:
            problems.append("duplicate hash")
        else:
            seen[digest] = True
            if expected_hashes is not None and digest not in expected_hashes:
                problems.append("hash is not in the original sample")
        problems.extend(validate_row(row))
        if problems:
            failures.append({"hash": digest or None, "problems": problems})
    if expected_hashes is not None:
        for digest in sorted(expected_hashes - set(seen)):
            failures.append({"hash": digest, "problems": ["original sample hash missing"]})
    return {"sheet": name, "rows": len(rows), "ok": not failures, "failures": failures}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_second_rater() -> Path | None:
    for path in SECOND_RATER_CANDIDATES:
        if path.is_file():
            return path
    return None


def read_sheet(
    path: Path,
    sheet_name: str,
    fields: tuple[str, ...] | None = None,
    required: tuple[str, ...] | None = None,
) -> list[dict]:
    from openpyxl import load_workbook

    wanted = READ_FIELDS if fields is None else fields
    needed = wanted if required is None else required
    workbook = load_workbook(path, read_only=True, data_only=True)
    if sheet_name not in workbook.sheetnames:
        workbook.close()
        raise ValueError(f"{path} has no sheet {sheet_name}")
    sheet = workbook[sheet_name]
    rows = sheet.iter_rows(values_only=True)
    header = [str(cell) if cell is not None else "" for cell in next(rows)]
    missing = [name for name in needed if name not in header]
    if missing:
        workbook.close()
        raise ValueError(f"{path} sheet {sheet_name} is missing {', '.join(missing)}")
    index = {name: header.index(name) for name in wanted if name in header}
    records = []
    for values in rows:
        if values is None or all(cell is None for cell in values):
            continue
        record = {}
        for name, column in index.items():
            record[name] = values[column] if column < len(values) else None
        if isinstance(record.get("n_user_turns"), float) and record["n_user_turns"].is_integer():
            record["n_user_turns"] = int(record["n_user_turns"])
        records.append(record)
    workbook.close()
    return records


def second_rater_sheet(path: Path) -> str | None:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    names = list(workbook.sheetnames)
    workbook.close()
    if "main_sample" in names:
        return "main_sample"
    for name in names:
        if name != "codebook":
            return name
    return None


def second_rater_rows(path: Path) -> list[dict] | None:
    """Rows for kappa, or None while the sheet is missing or not filled in.

    A blank KEEP column is unfilled. Kappa stays pending and the run does not fail.
    """
    sheet_name = second_rater_sheet(path)
    if sheet_name is None:
        return None
    try:
        rows = read_sheet(
            path,
            sheet_name,
            fields=("conversation_hash", *LABEL_FIELDS),
            required=("conversation_hash", "KEEP"),
        )
    except ValueError:
        return None
    if not rows or any(_blank(row.get("KEEP")) for row in rows):
        return None
    return rows


def count_values(rows: list[dict], field: str) -> dict:
    counts = {}
    for row in rows:
        key = _text(row.get(field)) or "(blank)"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def share_block(successes: int, n: int, population: int) -> dict:
    wilson = wilson_interval(successes, n)
    fpc = wilson_fpc_interval(successes, n, population)
    estimate = wilson["p"] * population
    return {
        "successes": successes,
        "n": n,
        "pool": population,
        "share": wilson["p"],
        "wilson_95": {"low": wilson["low"], "high": wilson["high"]},
        "wilson_fpc_95": {"low": fpc["low"], "high": fpc["high"], "fpc": fpc["fpc"]},
        "estimated_count_in_pool": estimate,
        "estimated_count_wilson_95": {"low": wilson["low"] * population, "high": wilson["high"] * population},
        "estimated_count_fpc_95": {"low": fpc["low"] * population, "high": fpc["high"] * population},
    }


def precision_for_flag(rows: list[dict], flag: str) -> dict | None:
    reason = FLAG_REASON.get(flag)
    selected = [row for row in rows if flag in (_text(row.get("flags")) or "")]
    if not selected:
        return None
    hits = 0
    for row in selected:
        if _text(row.get("KEEP")) == "no" and _text(row.get("EXCLUDE_REASON")) == reason:
            hits += 1
    interval = wilson_interval(hits, len(selected))
    return {
        "flag": flag,
        "confirmed_reason": reason,
        "confirmed": hits,
        "n": len(selected),
        "precision": interval["p"],
        "wilson_95": {"low": interval["low"], "high": interval["high"]},
    }


def switch_rows_both_kept(rater1: list[dict], rater2: list[dict]) -> tuple[list, list, int]:
    """SWITCH_TYPE kappa uses rows both raters kept. A row either rater excluded is left out."""
    by_hash = {_text(row.get("conversation_hash")): row for row in rater2}
    left = []
    right = []
    excluded = 0
    for row in rater1:
        other = by_hash.get(_text(row.get("conversation_hash")))
        if other is None:
            continue
        if _text(row.get("KEEP")) == "yes" and _text(other.get("KEEP")) == "yes":
            left.append(_text(row.get("SWITCH_TYPE")))
            right.append(_text(other.get("SWITCH_TYPE")))
        else:
            excluded += 1
    return left, right, excluded


def _pct(count: int, n: int) -> float | None:
    if n == 0:
        return None
    return 100 * count / n


def analyse(main_rows: list[dict], audit_rows: list[dict], rater2: list[dict] | None) -> dict:
    kept = [row for row in main_rows if _text(row.get("KEEP")) == "yes"]
    kept_n = len(kept)
    main_share = share_block(kept_n, len(main_rows), POOL_N)
    reasons = count_values([row for row in main_rows if _text(row.get("KEEP")) == "no"], "EXCLUDE_REASON")
    among = {}
    for field in ("SWITCH_TYPE", "DIRECTION", "FINGLISH"):
        counts = count_values(kept, field)
        among[field] = [
            {"value": key, "count": value, "percent": _pct(value, kept_n)}
            for key, value in counts.items()
        ]
    mixing = [row for row in kept if _text(row.get("SWITCH_TYPE")) in MIXING]
    inserted_counts = count_values(mixing, "INSERTED")
    among["INSERTED_in_sentence_mixing"] = {
        "n": len(mixing),
        "counts": [
            {"value": key, "count": value, "percent": _pct(value, len(mixing))}
            for key, value in inserted_counts.items()
        ],
    }
    between = [
        int(row["FIRST_SWITCH_TURN"])
        for row in kept
        if _text(row.get("SWITCH_TYPE")) in BETWEEN_TURN and not _blank(row.get("FIRST_SWITCH_TURN"))
    ]
    between_long = [
        int(row["FIRST_SWITCH_TURN"])
        for row in kept
        if _text(row.get("SWITCH_TYPE")) in BETWEEN_TURN
        and isinstance(row.get("n_user_turns"), int)
        and row["n_user_turns"] >= 6
        and not _blank(row.get("FIRST_SWITCH_TURN"))
    ]
    c2 = choose_c2(between)
    c2_long = summarise_turns(between_long)
    audit = []
    for flag in FLAG_REASON:
        block = precision_for_flag(audit_rows, flag)
        if block is not None:
            audit.append(block)
    if rater2 is None:
        reliability = "PENDING"
    else:
        by_hash = {_text(row.get("conversation_hash")): row for row in rater2}
        keep_left = []
        keep_right = []
        for row in main_rows:
            other = by_hash.get(_text(row.get("conversation_hash")))
            if other is None:
                continue
            keep_left.append(_text(row.get("KEEP")))
            keep_right.append(_text(other.get("KEEP")))
        switch_left, switch_right, switch_excluded = switch_rows_both_kept(main_rows, rater2)
        reliability = {
            "n_paired": len(keep_left),
            "KEEP": {
                "raw_agreement": raw_agreement(keep_left, keep_right) if keep_left else None,
                "kappa": bootstrap_kappa_ci(keep_left, keep_right) if keep_left else None,
                "confusion": confusion_matrix(keep_left, keep_right) if keep_left else None,
            },
            "SWITCH_TYPE": {
                "handling": (
                    "Cohen's kappa for SWITCH_TYPE uses only rows both raters marked KEEP = yes. "
                    "A row that either rater excluded is omitted, not imputed."
                ),
                "n_both_kept": len(switch_left),
                "n_either_excluded": switch_excluded,
                "raw_agreement": raw_agreement(switch_left, switch_right) if switch_left else None,
                "kappa": bootstrap_kappa_ci(switch_left, switch_right) if switch_left else None,
                "confusion": confusion_matrix(switch_left, switch_right) if switch_left else None,
            },
        }
    return {
        "main_sample": main_share,
        "exclude_reason": reasons,
        "among_keep_yes": among,
        "c2_between_turn": c2,
        "c2_between_turn_6plus_user_turns": c2_long,
        "reliability": reliability,
        "flag_audit_precision": audit,
    }


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def render_report(payload: dict) -> str:
    lines = ["# Study 1 statistics", ""]
    lines.append("## Input paths")
    lines.append("")
    for item in payload["paths"]:
        lines.append(f"- {item}")
    lines.append("")
    if not payload["validation"]["ok"]:
        lines.append("## Validation failed")
        lines.append("")
        lines.append("Statistics were not computed. Labels were not changed.")
        lines.append("")
        lines.append("| sheet | hash | problems |")
        lines.append("| --- | --- | --- |")
        for sheet in payload["validation"]["sheets"]:
            for failure in sheet["failures"]:
                problems = "; ".join(failure["problems"])
                lines.append(f"| {sheet['sheet']} | {failure['hash'] or ''} | {problems} |")
        lines.append("")
        if payload["second_rater"] == "PENDING":
            lines.append("Second rater file: PENDING. Kappa was not estimated.")
            lines.append("")
        return "\n".join(lines)
    stats = payload["statistics"]
    share = stats["main_sample"]
    lines.append("## Main sample")
    lines.append("")
    lines.append("| quantity | value |")
    lines.append("| --- | --- |")
    lines.append(f"| KEEP = yes | {share['successes']} / {share['n']} |")
    lines.append(f"| share | {_fmt(share['share'])} |")
    lines.append(f"| Wilson 95% CI | {_fmt(share['wilson_95']['low'])} to {_fmt(share['wilson_95']['high'])} |")
    lines.append(
        f"| Wilson FPC 95% CI | {_fmt(share['wilson_fpc_95']['low'])} to {_fmt(share['wilson_fpc_95']['high'])} |"
    )
    lines.append(f"| estimated count in pool of {share['pool']} | {_fmt(share['estimated_count_in_pool'])} |")
    lines.append(
        "| estimated count, Wilson 95% | "
        f"{_fmt(share['estimated_count_wilson_95']['low'])} to {_fmt(share['estimated_count_wilson_95']['high'])} |"
    )
    lines.append(
        "| estimated count, FPC 95% | "
        f"{_fmt(share['estimated_count_fpc_95']['low'])} to {_fmt(share['estimated_count_fpc_95']['high'])} |"
    )
    lines.append("")
    lines.append("### EXCLUDE_REASON")
    lines.append("")
    lines.append("| reason | count |")
    lines.append("| --- | --- |")
    for key, value in stats["exclude_reason"].items():
        lines.append(f"| {key} | {value} |")
    lines.append("")
    lines.append("### Among KEEP = yes")
    lines.append("")
    for field in ("SWITCH_TYPE", "DIRECTION", "FINGLISH"):
        lines.append(f"#### {field}")
        lines.append("")
        lines.append("| value | count | percent |")
        lines.append("| --- | --- | --- |")
        for item in stats["among_keep_yes"][field]:
            lines.append(f"| {item['value']} | {item['count']} | {_fmt(item['percent'])} |")
        lines.append("")
    inserted = stats["among_keep_yes"]["INSERTED_in_sentence_mixing"]
    lines.append("#### INSERTED, in-sentence mixing only")
    lines.append("")
    lines.append(f"n = {inserted['n']}")
    lines.append("")
    lines.append("| value | count | percent |")
    lines.append("| --- | --- | --- |")
    for item in inserted["counts"]:
        lines.append(f"| {item['value']} | {item['count']} | {_fmt(item['percent'])} |")
    lines.append("")
    lines.append("## C2 switch turn")
    lines.append("")
    for title, block in (
        ("KEEP = yes, between-turn switch", stats["c2_between_turn"]),
        ("KEEP = yes, between-turn switch, 6 or more user turns", stats["c2_between_turn_6plus_user_turns"]),
    ):
        lines.append(f"### {title}")
        lines.append("")
        lines.append("| quantity | value |")
        lines.append("| --- | --- |")
        lines.append(f"| n | {block['n']} |")
        lines.append(f"| median | {_fmt(block['median'])} |")
        lines.append(f"| Q1 | {_fmt(block['q1'])} |")
        lines.append(f"| Q3 | {_fmt(block['q3'])} |")
        lines.append(f"| IQR | {_fmt(block['iqr'])} |")
        if "c2" in block:
            lines.append(f"| C2 | {_fmt(block['c2'])} |")
            lines.append(f"| reason | {block['c2_reason']} |")
        lines.append("")
        lines.append("| FIRST_SWITCH_TURN | count |")
        lines.append("| --- | --- |")
        for turn, count in block["distribution"].items():
            lines.append(f"| {turn} | {count} |")
        lines.append("")
    if stats["c2_between_turn"].get("ask_user"):
        lines.append(stats["c2_between_turn"]["c2_reason"] + " Please choose the C2 turn.")
        lines.append("")
    lines.append("## Reliability")
    lines.append("")
    if stats["reliability"] == "PENDING":
        lines.append("PENDING. Kappa was not estimated.")
        lines.append("")
    else:
        rel = stats["reliability"]
        lines.append(rel["SWITCH_TYPE"]["handling"])
        lines.append("")
        for name in ("KEEP", "SWITCH_TYPE"):
            block = rel[name]
            lines.append(f"### {name}")
            lines.append("")
            kappa = block["kappa"] or {}
            lines.append("| quantity | value |")
            lines.append("| --- | --- |")
            lines.append(f"| raw agreement | {_fmt(block['raw_agreement'])} |")
            lines.append(f"| kappa | {_fmt(kappa.get('kappa'))} |")
            lines.append(f"| bootstrap 95% CI | {_fmt(kappa.get('low'))} to {_fmt(kappa.get('high'))} |")
            lines.append("")
            matrix = block["confusion"]
            if matrix:
                labels = matrix["labels"]
                header = "| rater 1 \\ rater 2 | " + " | ".join(labels) + " |"
                lines.append(header)
                lines.append("| --- | " + " | ".join("---" for _ in labels) + " |")
                for row_name in labels:
                    cells = " | ".join(str(matrix["counts"][row_name][col]) for col in labels)
                    lines.append(f"| {row_name} | {cells} |")
                lines.append("")
    lines.append("## Flag audit precision")
    lines.append("")
    lines.append("A row confirms a filter when KEEP = no and EXCLUDE_REASON matches that filter.")
    lines.append("")
    lines.append("| flag | confirmed | n | precision | Wilson 95% CI |")
    lines.append("| --- | --- | --- | --- | --- |")
    for item in stats["flag_audit_precision"]:
        lines.append(
            f"| {item['flag']} | {item['confirmed']} | {item['n']} | {_fmt(item['precision'])} | "
            f"{_fmt(item['wilson_95']['low'])} to {_fmt(item['wilson_95']['high'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def check_revision() -> None:
    recorded = json.loads(COUNTS_PATH.read_text(encoding="utf-8"))["dataset_revision"]
    if recorded != DATASET_REVISION or not DATASET_REVISION.startswith("f12f35c"):
        raise SystemExit(f"dataset revision is not the pinned f12f35c file: {recorded}")


def main() -> int:
    check_revision()
    paths = [
        f"dataset revision {DATASET_REVISION}",
        f"main sample and flag audit: {WORKBOOK_PATH}",
    ]
    second = find_second_rater()
    rater2 = None
    if second is None:
        searched = ", ".join(str(path) for path in SECOND_RATER_CANDIDATES)
        paths.append(f"second rater: PENDING. Searched {searched}")
    else:
        rater2 = second_rater_rows(second)
        if rater2 is None:
            paths.append(
                f"second rater: PENDING. {second} is not filled in, so kappa was not estimated."
            )
        else:
            paths.append(f"second rater: {second}")
    for line in paths:
        print(line)
    if not WORKBOOK_PATH.is_file():
        raise SystemExit(f"pinned workbook is missing: {WORKBOOK_PATH}")
    digest = file_sha256(WORKBOOK_PATH)
    if digest != WORKBOOK_SHA256:
        raise SystemExit(f"workbook hash {digest} does not match the pin {WORKBOOK_SHA256}")
    sample_hashes = load_sample_hashes()
    main_rows = read_sheet(WORKBOOK_PATH, "main_sample")
    audit_rows = read_sheet(WORKBOOK_PATH, "flag_audit")
    main_check = validate_sheet(main_rows, MAIN_N, "main_sample", set(sample_hashes["main_sample"]))
    audit_check = validate_sheet(audit_rows, AUDIT_N, "flag_audit", set(sample_hashes["flag_audit"]))
    ok = main_check["ok"] and audit_check["ok"]
    payload = {
        "dataset_revision": DATASET_REVISION,
        "workbook_sha256": digest,
        "unlabelled_workbook_sha256": UNLABELLED_WORKBOOK_SHA256,
        "seed": SEED,
        "paths": paths,
        "second_rater": "PENDING" if rater2 is None else str(second),
        "validation": {"ok": ok, "sheets": [main_check, audit_check]},
    }
    status = 0
    if not ok:
        status = 2
        print("VALIDATION FAILED")
        for sheet in (main_check, audit_check):
            for failure in sheet["failures"]:
                print(f"{sheet['sheet']}\t{failure['hash'] or ''}\t{'; '.join(failure['problems'])}")
        print("Stopped. Statistics were not computed and labels were not changed.")
    else:
        payload["statistics"] = analyse(main_rows, audit_rows, rater2)
    JSON_PATH.write_text(json.dumps(payload, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render_report(payload), encoding="utf-8")
    print(f"wrote {JSON_PATH}")
    print(f"wrote {REPORT_PATH}")
    return status
