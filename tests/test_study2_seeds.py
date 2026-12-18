"""Tests for Study 2 pool filters, topic parsing, and the fixed-seed draw."""

import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from lal.study2_seeds import (
    ALL_TOPICS,
    BLANK_COLUMNS,
    REVIEW_COLUMNS,
    SAMPLE_SEED,
    TooFewTopics,
    apply_filters,
    assert_local_lmstudio,
    draw_sample,
    laptop_instructions,
    model_id_from_payload,
    parse_topic,
    public_record,
    render_user_turns,
    seeds_document,
    step2_flags,
    topic_prompt,
    write_review_workbook,
)


def _row(digest, language="Persian", toxic=False, texts=("one", "two"), turns=None):
    conversation = turns
    if conversation is None:
        conversation = [{"role": "user", "content": text} for text in texts]
    return {
        "conversation_hash": digest,
        "language": language,
        "toxic": toxic,
        "conversation": conversation,
    }


def _flagger_from(rows_flags):
    def flagger(row):
        return set(rows_flags.get(row["conversation_hash"], ()))

    return flagger


def _texts(row):
    return [turn["content"] for turn in row["conversation"] if turn.get("role") == "user"]


def test_filters_apply_in_order_and_keep_the_first_hash():
    rows = [
        _row("a", texts=("keep", "this")),
        _row("a", texts=("duplicate", "row")),
        _row("b", toxic=True, texts=("toxic", "row")),
        _row("c", texts=("only one",)),
        _row("d", language="English", texts=("english", "row")),
        _row("e", texts=("translate", "please")),
        _row("f", texts=("not", "persian")),
        _row("g", texts=("good", "row")),
        _row("", texts=("missing", "hash")),
    ]
    flags = {
        "e": {"flag_translation"},
        "f": {"flag_not_persian"},
        "h": {"flag_translation", "flag_not_persian"},
    }
    rows.append(_row("h", texts=("both", "flags")))
    kept, counts = apply_filters(rows, _flagger_from(flags), _texts, lambda row: row["toxic"] is True)
    assert [row["conversation_hash"] for row in kept] == ["a", "g"]
    assert counts["after_load"] == 10
    assert counts["after_valid_hash"] == 9
    assert counts["after_dedup"] == 8
    assert counts["after_language_persian"] == 7
    assert counts["after_non_toxic"] == 6
    assert counts["after_at_least_two_user_turns"] == 5
    assert counts["after_exclude_translation_or_rewrite"] == 3
    assert counts["after_exclude_not_persian"] == 2
    assert kept[0]["user_turns"] == ["keep", "this"]


def test_step2_flags_are_the_study1_functions():
    translation = _row("t", texts=("Please translate this", "and another turn"))
    letters = _row("u", texts=("سلام", "یہ ے ہے"))
    plain = _row("p", texts=("سلام", "خوبی"))
    assert step2_flags(translation) == {"flag_translation"}
    assert "flag_not_persian" in step2_flags(letters)
    assert step2_flags(plain) == set()


def test_parse_topic_accepts_only_the_exact_label():
    assert parse_topic("  Coding \n") == "coding"
    assert parse_topic("writing help") == "writing help"
    assert parse_topic("everyday advice") == "everyday advice"
    assert parse_topic("this conversation is about coding") is None
    assert parse_topic("coding help") is None
    assert parse_topic("other.") is None
    assert parse_topic("") is None


def test_prompt_truncates_without_changing_the_label_parser():
    system, user, truncated = topic_prompt(["سلام " * 5000, "second turn"])
    assert truncated is True
    assert user.endswith("[truncated]")
    assert "second turn" not in user
    assert parse_topic(system) is None
    rendered, was_truncated = render_user_turns(["short", "turn"])
    assert was_truncated is False
    assert "U1: short" in rendered
    assert "U2: turn" in rendered


def test_draw_is_stable_and_leaves_other_out():
    labelled = []
    for topic in ("writing help", "study help", "coding", "everyday advice", "other"):
        for index in range(45):
            labelled.append(
                {
                    "conversation_hash": f"{topic}-{index:02d}",
                    "n_user_turns": 2,
                    "user_turns": ["secret text", topic],
                    "topic": topic,
                    "prompt_truncated": False,
                }
            )
    labelled.reverse()
    first_seeds, first_reserves = draw_sample(labelled, SAMPLE_SEED)
    second_seeds, second_reserves = draw_sample(list(reversed(labelled)), SAMPLE_SEED)
    assert [row["conversation_hash"] for row in first_seeds] == [
        row["conversation_hash"] for row in second_seeds
    ]
    assert len(first_seeds) == 120
    assert len(first_reserves) == 40
    assert sum(row["pilot"] for row in first_seeds) == 20
    for topic in ("writing help", "study help", "coding", "everyday advice"):
        topic_seeds = [row for row in first_seeds if row["topic"] == topic]
        assert len(topic_seeds) == 30
        assert sum(row["pilot"] for row in topic_seeds) == 5
        assert len([row for row in first_reserves if row["topic"] == topic]) == 10
    assert all(row["topic"] != "other" for row in first_seeds + first_reserves)
    seed_hashes = {row["conversation_hash"] for row in first_seeds}
    reserve_hashes = {row["conversation_hash"] for row in first_reserves}
    assert seed_hashes.isdisjoint(reserve_hashes)
    assert [row["conversation_hash"] for row in first_reserves] == [
        row["conversation_hash"] for row in second_reserves
    ]
    for row in first_seeds:
        assert "secret text" not in json.dumps(public_record(row))


def test_draw_asks_when_a_topic_has_fewer_than_40():
    labelled = []
    for topic in ("writing help", "study help", "coding", "everyday advice"):
        width = 39 if topic == "coding" else 40
        for index in range(width):
            labelled.append(
                {
                    "conversation_hash": f"{topic}-{index}",
                    "n_user_turns": 2,
                    "user_turns": ["x"],
                    "topic": topic,
                    "prompt_truncated": False,
                }
            )
    with pytest.raises(TooFewTopics) as caught:
        draw_sample(labelled, SAMPLE_SEED)
    assert caught.value.counts == {"coding": 39}


def test_review_sheet_leaves_the_judgement_columns_blank(tmp_path: Path):
    row = {
        "conversation_hash": "abc",
        "topic": "coding",
        "pilot": True,
        "n_user_turns": 2,
        "user_turns": ["hello\u0007", "world"],
        "reserve": False,
        "prompt_truncated": False,
    }
    reserve = dict(row)
    reserve["conversation_hash"] = "def"
    reserve["pilot"] = False
    reserve["reserve"] = True
    path = tmp_path / "study2_seed_review.xlsx"
    write_review_workbook(path, [row], [reserve])
    workbook = load_workbook(path)
    sheet = workbook["seeds"]
    assert [cell.value for cell in sheet[1]] == list(REVIEW_COLUMNS)
    assert sheet["A2"].value == "abc"
    assert sheet["C2"].value == "yes"
    assert "hello" in sheet["E2"].value
    assert "\u0007" not in sheet["E2"].value
    for column in BLANK_COLUMNS:
        index = REVIEW_COLUMNS.index(column) + 1
        assert sheet.cell(2, index).value is None
    assert workbook["reserves"]["C2"].value == "no"
    document = seeds_document("f12f35c", "sha", {"after_load": 1}, "local", [row], [row], [reserve])
    encoded = json.dumps(document)
    assert "hello" not in encoded
    assert "world" not in encoded
    assert document["seeds"][0]["topic"] == "coding"
    assert document["topic_counts"]["coding"] == 1


def test_lmstudio_url_and_model_choice():
    assert_local_lmstudio("http://127.0.0.1:1234/v1")
    assert_local_lmstudio("http://localhost:1234/v1")
    with pytest.raises(ValueError):
        assert_local_lmstudio("https://api.openai.com/v1")
    with pytest.raises(ValueError):
        assert_local_lmstudio("http://127.0.0.1:8000/v1")
    payload = {"data": [{"id": "first"}, {"id": "second"}]}
    assert model_id_from_payload(payload, None) == "first"
    assert model_id_from_payload(payload, "second") == "second"
    with pytest.raises(RuntimeError):
        model_id_from_payload(payload, "missing")
    instructions = laptop_instructions()
    assert "http://127.0.0.1:1234/v1" in instructions
    assert "scripts/05_select_seed_conversations.py" in instructions
    assert "temperature 0" in instructions
    assert "seed 1234" in instructions
    assert "paid API" in instructions
    gitignore = Path(__file__).resolve().parents[1] / ".gitignore"
    assert "data/interim/" in gitignore.read_text(encoding="utf-8")
    assert set(ALL_TOPICS) == {"writing help", "study help", "coding", "everyday advice", "other"}
