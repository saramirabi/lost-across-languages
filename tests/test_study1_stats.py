"""Unit tests for the Study 1 Wilson intervals and Cohen's kappa."""

import math
from pathlib import Path

import pytest
import yaml

from lal.study1_stats import (
    AUDIT_N,
    MAIN_N,
    Z95,
    bootstrap_kappa_ci,
    choose_c2,
    cohens_kappa,
    confusion_matrix,
    load_sample_hashes,
    raw_agreement,
    second_rater_rows,
    validate_row,
    validate_sheet,
    wilson_fpc_interval,
    wilson_interval,
)

ROOT = Path(__file__).resolve().parents[1]


def test_wilson_zero_and_one_have_closed_forms():
    zero = wilson_interval(0, 10)
    upper = Z95 ** 2 / (10 + Z95 ** 2)
    assert zero["low"] == pytest.approx(0.0)
    assert zero["high"] == pytest.approx(upper)

    one = wilson_interval(10, 10)
    lower = 10 / (10 + Z95 ** 2)
    assert one["low"] == pytest.approx(lower)
    assert one["high"] == pytest.approx(1.0)


def test_wilson_half_is_symmetric():
    interval = wilson_interval(50, 100)
    assert interval["p"] == pytest.approx(0.5)
    assert interval["low"] == pytest.approx(1 - interval["high"])
    assert interval["low"] < 0.5 < interval["high"]


def test_wilson_fpc_matches_wilson_for_a_huge_population():
    plain = wilson_interval(30, 100)
    corrected = wilson_fpc_interval(30, 100, 10**12)
    assert corrected["low"] == pytest.approx(plain["low"], abs=1e-6)
    assert corrected["high"] == pytest.approx(plain["high"], abs=1e-6)


def test_wilson_fpc_collapses_when_the_sample_is_the_population():
    interval = wilson_fpc_interval(40, 100, 100)
    assert interval["low"] == pytest.approx(0.4)
    assert interval["high"] == pytest.approx(0.4)
    assert interval["fpc"] == 0


def test_wilson_fpc_is_narrower_than_wilson():
    plain = wilson_interval(80, 300)
    corrected = wilson_fpc_interval(80, 300, 710)
    assert corrected["low"] > plain["low"]
    assert corrected["high"] < plain["high"]


def test_cohens_kappa_known_value():
    left = [0, 0, 1, 1]
    right = [0, 1, 1, 1]
    assert cohens_kappa(left, right) == pytest.approx(0.5)
    assert raw_agreement(left, right) == pytest.approx(0.75)


def test_cohens_kappa_perfect_and_undefined():
    assert cohens_kappa(["yes", "no"], ["yes", "no"]) == pytest.approx(1.0)
    assert cohens_kappa(["yes", "yes"], ["yes", "yes"]) is None


def test_bootstrap_kappa_is_seeded_and_inside_bounds():
    left = ["yes", "yes", "no", "no", "yes", "no"]
    right = ["yes", "no", "no", "yes", "yes", "no"]
    first = bootstrap_kappa_ci(left, right, draws=200, seed=42)
    second = bootstrap_kappa_ci(left, right, draws=200, seed=42)
    assert first == second
    assert first["low"] <= first["kappa"] <= first["high"] or first["kappa"] is None
    matrix = confusion_matrix(left, right)
    assert matrix["counts"]["yes"]["yes"] == 2
    assert matrix["counts"]["no"]["no"] == 2


def test_choose_c2_uses_turn_4_below_30_rows():
    chosen = choose_c2([6] * 10)
    assert chosen["n"] == 10
    assert chosen["c2"] == 4
    assert chosen["distribution"]["6"] == 10


def test_choose_c2_accepts_a_whole_median_from_3_to_5():
    chosen = choose_c2([4] * 30)
    assert chosen["median"] == 4
    assert chosen["c2"] == 4
    assert chosen["iqr"] == 0


@pytest.mark.parametrize("turns", [[2] * 30, [6] * 30, [4, 5] * 15])
def test_choose_c2_does_not_invent_a_value(turns):
    chosen = choose_c2(turns)
    assert chosen["c2"] is None
    assert chosen["ask_user"] is True


def test_validate_missing_keep_and_turn_rules():
    assert validate_row({"KEEP": None}) == ["KEEP missing"]
    early = validate_row(
        {
            "KEEP": "yes",
            "SWITCH_TYPE": "between_turns",
            "DIRECTION": "fa_to_en",
            "FINGLISH": "no",
            "FIRST_SWITCH_TURN": 1,
            "n_user_turns": 4,
        }
    )
    assert any(item.startswith("FIRST_SWITCH_TURN below 2 for a between-turn switch") for item in early)
    too_late = validate_row(
        {
            "KEEP": "yes",
            "SWITCH_TYPE": "intra_sentential",
            "DIRECTION": "mixed_only",
            "FINGLISH": "no",
            "FIRST_SWITCH_TURN": 5,
            "INSERTED": "technical_term",
            "n_user_turns": 3,
        }
    )
    assert "FIRST_SWITCH_TURN larger than n_user_turns" in too_late
    ok = validate_row(
        {
            "KEEP": "yes",
            "SWITCH_TYPE": "between_turns",
            "DIRECTION": "en_to_fa",
            "FINGLISH": "yes",
            "FIRST_SWITCH_TURN": 2,
            "n_user_turns": 2,
        }
    )
    assert ok == []
    assert math.isfinite(wilson_interval(1, 3)["low"])


def test_original_sample_hashes_are_disjoint():
    loaded = load_sample_hashes()
    assert len(loaded["main_sample"]) == MAIN_N
    assert len(set(loaded["main_sample"])) == MAIN_N
    assert len(loaded["flag_audit"]) == AUDIT_N
    assert len(set(loaded["flag_audit"])) == AUDIT_N
    assert set(loaded["main_sample"]).isdisjoint(loaded["flag_audit"])


def test_blank_second_rater_stays_pending(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "study1_second_rater.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "main_sample"
    sheet.append(["conversation_hash", "KEEP", "SWITCH_TYPE", "turn_1"])
    sheet.append(["abc", None, None, "hello"])
    sheet.append(["def", None, None, "سلام"])
    book.save(path)
    book.close()
    assert second_rater_rows(path) is None

    filled = tmp_path / "filled.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "main_sample"
    sheet.append(["conversation_hash", "KEEP"])
    sheet.append(["abc", "yes"])
    sheet.append(["def", "no"])
    book.save(filled)
    book.close()
    rows = second_rater_rows(filled)
    assert [row["KEEP"] for row in rows] == ["yes", "no"]


def test_study2_c2_is_a_design_choice():
    config = yaml.safe_load((ROOT / "configs" / "study2.yaml").read_text(encoding="utf-8"))
    assert config["C1"] == 2
    assert config["C2"] == 4
    assert config["reason"] == (
        "The Study 1 median was 2, which equals C1; turn 4 is a design choice, not the median."
    )


def test_validate_sheet_rejects_a_replaced_hash():
    row = {
        "conversation_hash": "not-in-the-sample",
        "KEEP": "no",
        "EXCLUDE_REASON": "other",
    }
    result = validate_sheet([row], 1, "main_sample", {"original-hash"})
    assert result["ok"] is False
    problems = {item["hash"]: item["problems"] for item in result["failures"]}
    assert "hash is not in the original sample" in problems["not-in-the-sample"]
    assert problems["original-hash"] == ["original sample hash missing"]
