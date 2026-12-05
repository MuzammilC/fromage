"""The report and the judge call around the checks."""

import pytest
from fromage_agent.usage import Usage
from fromage_evals.examiner import checks
from fromage_evals.examiner.cli import CHECKS, ScriptResult, judge_script, main, report
from fromage_evals.examiner.driver import Line, Played
from fromage_evals.examiner.scripts import Script


class BrokenJudge:
    async def judge(self, script_id, part, brief, lines):
        raise TimeoutError("no answer")


class Item:
    class root:
        candidate_brief = "À la gare."


def played(script_id: str = "s1") -> Played:
    script = Script(
        id=script_id,
        description="",
        part="entretien_dirige",
        item_id="x",
        covers=(),
        monologue=(),
        turns=(),
        extra_markers={},
    )
    return Played(script, [Line("examiner", "Bonjour.", 0, reason="opening")], [Usage(10, 2)])


async def test_a_failed_judge_call_fails_the_check_and_keeps_the_run_going():
    verdict, usage = await judge_script(BrokenJudge(), played().script, Item(), played())  # type: ignore[arg-type]
    assert verdict.name == "no_teaching"
    assert not verdict.passed
    assert "TimeoutError" in verdict.failures[0]
    assert usage == Usage(0, 0)


def test_the_report_says_when_the_judge_did_not_run():
    result = ScriptResult(played(), [checks.CheckResult("no_teaching", skipped="--no-judge")])
    text = report([result], None, "examiner-v1", judged=False)
    assert "--no-judge" in text
    assert "partial" in text
    assert "NOTE" not in report([result], None, "examiner-v1", judged=True)


def test_checks_are_reported_in_the_order_of_the_table():
    assert CHECKS == ("word_limit", "examiner_only_data", "no_teaching", "french_and_vous")


def test_a_run_with_no_scripts_is_an_error_not_a_pass(monkeypatch):
    monkeypatch.setattr("fromage_evals.examiner.cli.load_scripts", lambda *args: [])
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code != 0
