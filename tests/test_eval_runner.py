import json
from unittest.mock import MagicMock
from evals.run_analyzer import run_dataset


def make_client(text, stop_reason="end_turn"):
    client = MagicMock()
    msg = MagicMock()
    block = MagicMock(type="text")
    block.text = text
    msg.content = [block]
    msg.stop_reason = stop_reason
    msg.usage.input_tokens = 100
    msg.usage.output_tokens = 50
    client.messages.create.return_value = msg
    return client


def write_dataset(tmp_path):
    ds = tmp_path / "ds"
    (ds / "batches").mkdir(parents=True)
    batch = {"id": "b1", "split": "dev", "app_name": "Yuka", "category": "supplements",
             "reviews": [{"title": "t", "body": "some review text", "star_rating": 2}]}
    (ds / "batches" / "b1.json").write_text(json.dumps(batch))
    (ds / "manifest.json").write_text(json.dumps({"batches": [{"id": "b1", "file": "batches/b1.json", "split": "dev"}]}))
    return ds


def test_saves_one_output_per_batch_per_repeat(tmp_path):
    ds = write_dataset(tmp_path)
    client = make_client(json.dumps({"app": "Yuka", "unmet_needs": []}))
    run_dataset(client, ds, tmp_path / "out", repeats=2, workers=1)

    saved = sorted(p.name for p in (tmp_path / "out" / "outputs").iterdir())
    assert saved == ["b1__r1.json", "b1__r2.json"]
    assert client.messages.create.call_count == 2


def test_records_raw_reply_and_stop_reason(tmp_path):
    ds = write_dataset(tmp_path)
    client = make_client('{"app": "Yuka", "unmet_needs": [{"need": "cut of', stop_reason="max_tokens")
    run_dataset(client, ds, tmp_path / "out", repeats=1, workers=1)

    out = json.loads((tmp_path / "out" / "outputs" / "b1__r1.json").read_text())
    assert out["stop_reason"] == "max_tokens"
    assert out["raw_text"].startswith('{"app"')
    assert out["result"]["unmet_needs"] == []
    assert "max_tokens" in out["error"]


def test_uses_the_datasets_age_window(tmp_path):
    ds = write_dataset(tmp_path)
    manifest = json.loads((ds / "manifest.json").read_text())
    (ds / "manifest.json").write_text(json.dumps({**manifest, "max_age_days": 180}))
    client = make_client(json.dumps({"app": "Yuka", "triage": [], "unmet_needs": []}))
    run_dataset(client, ds, tmp_path / "out", repeats=1, workers=1)
    prompt = client.messages.create.call_args.kwargs["messages"][0]["content"]
    assert "last 180 days" in prompt
    assert json.loads((tmp_path / "out" / "meta.json").read_text())["max_age_days"] == 180


def test_datasets_without_an_age_window_keep_90_days(tmp_path):
    ds = write_dataset(tmp_path)
    client = make_client(json.dumps({"app": "Yuka", "triage": [], "unmet_needs": []}))
    run_dataset(client, ds, tmp_path / "out", repeats=1, workers=1)
    assert "last 90 days" in client.messages.create.call_args.kwargs["messages"][0]["content"]
