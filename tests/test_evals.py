import sys

import pytest
import yaml

from evals import run
from evals.voice import word_errors


def result(passed, silent=0):
    return dict(passed=passed, problems=[], silent=silent, right=1, total=1, flagged=0, shown=1)


def test_score_is_the_lowest_run_and_silent_errors_add_up():
    s = run.summarize([([result(True), result(True)], 10, 0.2), ([result(True), result(False, 1)], 10, 0.2)])
    assert (s["pass_low"], s["pass_high"], s["silent_errors"], s["runs"]) == (50.0, 100.0, 1, 2)
    assert s["tokens_per_run"] == 5 and s["cost_per_message_usd"] == 0.1


def call(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["run", *args])
    return run.main()


def test_empty_set_is_an_error_and_not_a_pass(monkeypatch, tmp_path):
    (tmp_path / "holdout.yaml").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(run, "HERE", tmp_path)
    assert call(monkeypatch, "--set", "holdout") == 2


@pytest.mark.parametrize("minimum,code", [("70", 0), ("80", 1)])
def test_minimum_is_checked_on_the_low_score(monkeypatch, minimum, code):
    assert call(monkeypatch, "--runs", "2", "--min-pass", minimum) == code


def test_holdout_shares_no_message_with_the_main_set():
    cases = yaml.safe_load((run.HERE / "cases.yaml").read_text(encoding="utf-8"))
    holdout = yaml.safe_load((run.HERE / "holdout.yaml").read_text(encoding="utf-8")) or []
    assert not {c["input"] for c in cases} & {h["input"] for h in holdout}


@pytest.mark.parametrize("heard,errors", [("ארבע חלב", 0), ("ארבע, חלב!", 0), ("4 חלב", 1), ("ארבע קרטון חלב", 1), ("חלב", 1), ("", 2)])
def test_word_errors(heard, errors):
    assert word_errors("ארבע חלב", heard) == (errors, 2)
