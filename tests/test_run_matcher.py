import argparse
import json
import shutil
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from evals.run_matcher import _UsageClient, findings_from_run, findings_from_runs, group_findings, main


def write_run(tmp_path):
    ds = tmp_path / "ds"
    (ds / "batches").mkdir(parents=True)
    batch = {"id": "loop__app", "split": "dev", "loop_name": "Loop", "category": "c", "app_name": "App",
             "app_id": "1", "reviews": [{"source_id": "s1", "body": "b", "star_rating": 2},
                                        {"source_id": "s2", "body": "b", "star_rating": 1}]}
    (ds / "batches" / "loop__app.json").write_text(json.dumps(batch))
    (ds / "manifest.json").write_text(json.dumps(
        {"batches": [{"id": "loop__app", "file": "batches/loop__app.json", "split": "dev"}]}))
    run = tmp_path / "run"
    (run / "outputs").mkdir(parents=True)
    need = {"user": "people who feel judged", "need": "people who feel judged about their weight",
            "description": "d", "evidence_quotes": ["q"], "review_indices": [1, 2],
            "hard_to_fix": {"test": "none", "why": "w"}, "workaround": None, "pay_or_switch": None,
            "intensity": None, "counter_evidence": None, "opportunity_score": 2}
    (run / "outputs" / "loop__app__r1.json").write_text(json.dumps(
        {"batch_id": "loop__app", "repeat": 1, "result": {"unmet_needs": [need]}}))
    (run / "meta.json").write_text(json.dumps({"dataset": "ds"}))
    return ds, run


def fake_match(calls):
    """One row per app (joining the app's existing row), one person per row."""
    def match(client, loop_name, category, state, findings):
        calls.append({"loop": loop_name, "state": state, "ids": [f["id"] for f in findings]})
        existing = {r["app_id"]: r["key"] for r in state["rows"]}
        rows = [{"key": existing.get(f["app_id"], f"new-{i}"), "finding_ids": [f["id"]], "name": f["need"],
                 "description": "d", "score": 2, "rationale": "r"} for i, f in enumerate(findings, 1)]
        people = [{"opportunity_key": next((o["key"] for o in state["opportunities"] if r["key"] in o["row_keys"]),
                                           "new"),
                   "row_keys": [r["key"]], "name": r["name"], "description": "d",
                   "hard_to_fix": {"test": "none", "why": "w"}, "workaround": None, "pay_or_switch": None,
                   "intensity": None, "counter_evidence": None, "score": 2, "rationale": "r"} for r in rows]
        return {"rows": rows, "people": people}
    return match


def test_findings_from_run_numbers_findings_and_maps_reviews(tmp_path):
    ds, run = write_run(tmp_path)
    [f] = findings_from_run(run, ds, start_id=10, loop_moves={})["Loop"]
    assert f["id"] == 10 and f["app_id"] == "1" and f["review_ids"] == ["s1", "s2"]
    assert f["signals"]["user"] == "people who feel judged" and f["score"] == 2


def test_apps_moved_after_the_freeze_join_their_new_loop(tmp_path):
    ds, run = write_run(tmp_path)
    assert list(findings_from_run(run, ds, loop_moves={"1": "Calorie tracker apps"})) == ["Calorie tracker apps"]


def test_findings_from_several_runs_get_unique_ids(tmp_path):
    ds, run = write_run(tmp_path)
    by_loop = findings_from_runs([run, run], tmp_path, start_id=1)
    assert [f["id"] for f in by_loop["Loop"]] == [1, 2]


def test_the_second_run_builds_on_the_first(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("evals.run_matcher.match_findings", fake_match(calls))
    ds, run = write_run(tmp_path)
    states = group_findings(None, findings_from_run(run, ds, start_id=1, loop_moves={}), {"Loop": "c"}, now="run-1")
    states = group_findings(None, findings_from_run(run, ds, start_id=2, loop_moves={}), {"Loop": "c"},
                            states=states, now="run-2")
    assert calls[1]["state"]["rows"][0]["key"] == "r1"
    [r] = states["Loop"]["rows"]
    assert r["finding_ids"] == [1, 2]
    assert len(states["Loop"]["opportunities"]) == 1


def fake_message(text, input_tokens=3, output_tokens=4):
    """What the Anthropic client returns: a thinking block first, then the answer."""
    return SimpleNamespace(
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
        content=[SimpleNamespace(type="thinking", thinking="hmm"), SimpleNamespace(type="text", text=text)])


def evals_dir_with_run(tmp_path):
    """tmp_path/ev laid out like evals/: datasets/ds and runs/run, as write_run builds them."""
    ds, run = write_run(tmp_path)
    ev = tmp_path / "ev"
    (ev / "datasets").mkdir(parents=True)
    (ev / "runs").mkdir()
    ds.rename(ev / "datasets" / "ds")
    run.rename(ev / "runs" / "run")
    return ev


def test_usage_client_keeps_replies():
    inner = MagicMock()
    inner.messages.create.return_value = fake_message("the plan")
    client = _UsageClient(inner)
    client.messages.create(model="m")
    assert client.replies == [{"loop": None, "text": "the plan"}]
    assert (client.input_tokens, client.output_tokens) == (3, 4)
    client.current_loop = "Weather"
    client.messages.create(model="m")
    assert client.replies[1] == {"loop": "Weather", "text": "the plan"}
    assert (client.input_tokens, client.output_tokens) == (6, 8)


def test_a_reply_without_a_text_block_is_kept_as_empty_text():
    inner = MagicMock()
    message = fake_message("unused")
    message.content = [SimpleNamespace(type="thinking", thinking="hmm")]
    inner.messages.create.return_value = message
    client = _UsageClient(inner)
    client.messages.create(model="m")
    assert client.replies == [{"loop": None, "text": ""}]
    assert (client.input_tokens, client.output_tokens) == (3, 4)


def test_a_failed_plan_saves_the_replies(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    inner = MagicMock()
    inner.messages.create.return_value = fake_message("a plan that breaks a rule")

    def breaks_a_rule(client, loop_name, category, state, findings):
        client.messages.create(model="m")  # the paid call whose reply must not be lost
        raise ValueError("Findings not placed in any row: [1]")

    monkeypatch.setattr("evals.run_matcher.match_findings", breaks_a_rule)
    args = argparse.Namespace(label="x", from_run=["run"], then_run=None)
    with pytest.raises(SystemExit) as exit_info:
        main(args, _UsageClient(inner), evals_dir=ev)
    assert exit_info.value.code == 1
    failed = json.loads((ev / "runs" / "x" / "failed.json").read_text())
    assert failed["error"] == "Findings not placed in any row: [1]"
    assert failed["replies"] == [{"loop": "Loop", "text": "a plan that breaks a rule"}]
    assert failed["tokens"]["input"] == 3 and failed["tokens"]["output"] == 4 and "cost_usd" in failed["tokens"]
    assert not (ev / "runs" / "x" / "grouping.json").exists()


def test_main_writes_the_grouping_for_one_run_and_for_two(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    monkeypatch.setattr("evals.run_matcher.match_findings", fake_match([]))
    client = _UsageClient(MagicMock())
    main(argparse.Namespace(label="x", from_run=["run"], then_run=None), client, evals_dir=ev)
    one = json.loads((ev / "runs" / "x" / "grouping.json").read_text())
    assert [r["finding_ids"] for r in one["states"]["Loop"]["rows"]] == [[1]]
    assert one["tokens"]["input"] == 0 and "cost_usd" in one["tokens"]
    assert "after_first_run" not in one and not (ev / "runs" / "x" / "failed.json").exists()

    main(argparse.Namespace(label="y", from_run=["run"], then_run="run"), client, evals_dir=ev)
    two = json.loads((ev / "runs" / "y" / "grouping.json").read_text())
    assert two["then_run"] == "run"
    assert [r["finding_ids"] for r in two["after_first_run"]["Loop"]["rows"]] == [[1]]
    assert [r["finding_ids"] for r in two["states"]["Loop"]["rows"]] == [[1, 2]]


def never_called(*args, **kwargs):
    pytest.fail("match_findings was called, so a paid call could have been made")


def test_a_missing_then_run_exits_before_any_paid_call(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    monkeypatch.setattr("evals.run_matcher.match_findings", never_called)
    args = argparse.Namespace(label="x", from_run=["run"], then_run="typo")
    with pytest.raises(SystemExit) as exit_info:
        main(args, _UsageClient(MagicMock()), evals_dir=ev)
    assert "typo" in str(exit_info.value.code)
    assert not (ev / "runs" / "x").exists()


def test_a_missing_from_run_or_dataset_exits_before_any_paid_call(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    monkeypatch.setattr("evals.run_matcher.match_findings", never_called)
    with pytest.raises(SystemExit, match="nope"):
        main(argparse.Namespace(label="x", from_run=["run", "nope"], then_run=None),
             _UsageClient(MagicMock()), evals_dir=ev)
    (ev / "runs" / "no-meta").mkdir()
    with pytest.raises(SystemExit, match="no-meta"):
        main(argparse.Namespace(label="x", from_run=["no-meta"], then_run=None),
             _UsageClient(MagicMock()), evals_dir=ev)
    (ev / "runs" / "no-dataset").mkdir()
    (ev / "runs" / "no-dataset" / "meta.json").write_text(json.dumps({"dataset": "gone"}))
    with pytest.raises(SystemExit, match="gone"):
        main(argparse.Namespace(label="x", from_run=["no-dataset"], then_run=None),
             _UsageClient(MagicMock()), evals_dir=ev)
    assert not (ev / "runs" / "x").exists()


@pytest.mark.parametrize("error", [ValueError("Findings not placed in any row: [2]"),
                                   RuntimeError("Findings not placed in any row: [2]")])
def test_a_failed_second_run_keeps_the_first_runs_state(tmp_path, monkeypatch, error):
    ev = evals_dir_with_run(tmp_path)
    inner = MagicMock()
    inner.messages.create.return_value = fake_message("a plan")
    calls = []
    first_run_match = fake_match(calls)

    def second_call_breaks_a_rule(client, loop_name, category, state, findings):
        client.messages.create(model="m")
        if calls:
            raise error
        return first_run_match(client, loop_name, category, state, findings)

    monkeypatch.setattr("evals.run_matcher.match_findings", second_call_breaks_a_rule)
    with pytest.raises(SystemExit) as exit_info:
        main(argparse.Namespace(label="x", from_run=["run"], then_run="run"), _UsageClient(inner), evals_dir=ev)
    assert exit_info.value.code == 1
    failed = json.loads((ev / "runs" / "x" / "failed.json").read_text())
    assert failed["error"] == "Findings not placed in any row: [2]"
    assert failed["replies"] == [{"loop": "Loop", "text": "a plan"}] * 2
    assert [r["finding_ids"] for r in failed["after_first_run"]["Loop"]["rows"]] == [[1]]


def test_a_failed_first_run_has_no_first_run_state(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)

    def breaks_a_rule(client, loop_name, category, state, findings):
        raise ValueError("Findings not placed in any row: [1]")

    monkeypatch.setattr("evals.run_matcher.match_findings", breaks_a_rule)
    with pytest.raises(SystemExit):
        main(argparse.Namespace(label="x", from_run=["run"], then_run="run"), _UsageClient(MagicMock()), evals_dir=ev)
    assert "after_first_run" not in json.loads((ev / "runs" / "x" / "failed.json").read_text())


def test_an_error_that_is_not_a_value_error_still_saves_the_replies(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    inner = MagicMock()
    inner.messages.create.return_value = fake_message("paid for")

    def network_goes_down(client, loop_name, category, state, findings):
        client.messages.create(model="m")
        raise RuntimeError("529 overloaded")

    monkeypatch.setattr("evals.run_matcher.match_findings", network_goes_down)
    with pytest.raises(SystemExit) as exit_info:
        main(argparse.Namespace(label="x", from_run=["run"], then_run=None), _UsageClient(inner), evals_dir=ev)
    assert exit_info.value.code == 1
    failed = json.loads((ev / "runs" / "x" / "failed.json").read_text())
    assert failed["error"] == "529 overloaded"
    assert failed["replies"] == [{"loop": "Loop", "text": "paid for"}]
    assert failed["tokens"]["input"] == 3


def copy_run(ev, name, dataset="ds", **record_fields):
    """A copy of runs/run named `name` on `dataset`, with record_fields set on every saved output."""
    shutil.copytree(ev / "runs" / "run", ev / "runs" / name)
    (ev / "runs" / name / "meta.json").write_text(json.dumps({"dataset": dataset}))
    for path in (ev / "runs" / name / "outputs").glob("*.json"):
        record = json.loads(path.read_text())
        record.update(record_fields)
        path.write_text(json.dumps(record))
    return ev / "runs" / name


def copy_dataset(ev, name, source_prefix):
    """A copy of datasets/ds whose reviews have different source ids (source_prefix + 1, 2, ...)."""
    shutil.copytree(ev / "datasets" / "ds", ev / "datasets" / name)
    path = ev / "datasets" / name / "batches" / "loop__app.json"
    batch = json.loads(path.read_text())
    for i, review in enumerate(batch["reviews"], 1):
        review["source_id"] = f"{source_prefix}{i}"
    path.write_text(json.dumps(batch))


def test_a_second_run_naming_a_batch_its_dataset_lacks_exits_before_any_paid_call(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    copy_run(ev, "half-2", batch_id="ghost__app")
    monkeypatch.setattr("evals.run_matcher.match_findings", never_called)
    with pytest.raises(SystemExit) as exit_info:
        main(argparse.Namespace(label="x", from_run=["run"], then_run="half-2"), _UsageClient(MagicMock()),
             evals_dir=ev)
    assert "half-2: ghost__app" in str(exit_info.value.code)
    assert not (ev / "runs" / "x").exists()


def test_the_second_run_is_read_before_the_first_is_paid_for(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    copy_run(ev, "half-2", result={"unmet_needs": [{"description": "a finding with no name"}]})
    monkeypatch.setattr("evals.run_matcher.match_findings", never_called)
    with pytest.raises(KeyError):
        main(argparse.Namespace(label="x", from_run=["run"], then_run="half-2"), _UsageClient(MagicMock()),
             evals_dir=ev)
    assert not (ev / "runs" / "x").exists()


@pytest.mark.parametrize("fields, why", [({"error": "invalid JSON"}, "invalid JSON"),
                                         ({"stop_reason": "max_tokens"}, "cut off")])
def test_errored_analyzer_outputs_stop_the_run_before_any_paid_call(tmp_path, monkeypatch, fields, why):
    ev = evals_dir_with_run(tmp_path)
    copy_run(ev, "bad", **fields)
    monkeypatch.setattr("evals.run_matcher.match_findings", never_called)
    for args in (argparse.Namespace(label="x", from_run=["bad"], then_run=None),
                 argparse.Namespace(label="x", from_run=["run"], then_run="bad")):
        with pytest.raises(SystemExit) as exit_info:
            main(args, _UsageClient(MagicMock()), evals_dir=ev)
        assert "bad: loop__app: " in str(exit_info.value.code) and why in str(exit_info.value.code)
    assert not (ev / "runs" / "x").exists()


def test_findings_come_from_repeat_1_even_when_it_does_not_sort_first(tmp_path):
    ds, run = write_run(tmp_path)
    record = json.loads((run / "outputs" / "loop__app__r1.json").read_text())
    record["repeat"] = 2
    record["result"]["unmet_needs"][0]["need"] = "from repeat 2"
    (run / "outputs" / "loop__app__a.json").write_text(json.dumps(record))  # sorts before ...__r1.json
    [f] = findings_from_run(run, ds, loop_moves={})["Loop"]
    assert f["need"] == "people who feel judged about their weight"


def test_two_runs_on_different_datasets_with_the_same_batch_id(tmp_path, monkeypatch):
    ev = evals_dir_with_run(tmp_path)
    copy_dataset(ev, "ds2", "t")
    copy_run(ev, "half-2", dataset="ds2")
    monkeypatch.setattr("evals.run_matcher.match_findings", fake_match([]))
    main(argparse.Namespace(label="x", from_run=["run"], then_run="half-2"), _UsageClient(MagicMock()),
         evals_dir=ev)
    grouping = json.loads((ev / "runs" / "x" / "grouping.json").read_text())
    [row] = grouping["states"]["Loop"]["rows"]
    assert row["finding_ids"] == [1, 2]
    assert row["review_ids"] == ["s1", "s2", "t1", "t2"]
