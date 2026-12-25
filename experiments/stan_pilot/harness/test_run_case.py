"""Offline tests for run_case.py: no network except a localhost stub, no model, no cost.

Run:  uv run --extra dev pytest experiments/stan_pilot/harness -q
"""
import importlib.util
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("run_case", HERE / "run_case.py")
rc = importlib.util.module_from_spec(spec)
sys.modules["run_case"] = rc
spec.loader.exec_module(rc)

GOOD = {"candidates": [], "abstention_reason": "The records do not combine: they measure different endpoints."}
SECRET_PROVENANCE = "PROVENANCE-SENTINEL-9f3"
SECRET_RUN_ID = "RUN-SENTINEL-77"


def case(**over):
    c = {"run_id": SECRET_RUN_ID, "question": "Does X change how Y is read?",
         "packet": {"revision": "abc123", "requested": ["C1"],
                    "claims": [{"claim_id": "C1", "claim_text": "First observation text."},
                               {"claim_id": "C2", "claim_text": "Second observation text."}]},
         "provenance": {"arm": SECRET_PROVENANCE, "expected": "NEVER SHOWN"}}
    c.update(over)
    return c


def write(tmp_path, name, obj):
    p = tmp_path / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return str(p)


def go(tmp_path, capsys, c, *flags, fixture=None):
    argv = [write(tmp_path, "case.json", c)]
    if fixture is not None:
        argv += ["--adapter", "fixture", "--fixture", write(tmp_path, "fx.json", fixture)]
    code = rc.main(argv + list(flags))
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip().startswith("{") and "system_sha256" not in out else out)


def test_success_has_exactly_the_contract_keys_and_null_error(tmp_path, capsys):
    code, res = go(tmp_path, capsys, case(), fixture={"text": json.dumps(GOOD), "usage": {"input_tokens": 10, "output_tokens": 5, "cached_tokens": 0, "reasoning_tokens": 2}})
    assert code == 0
    assert set(res) == {"run_id", "output", "metrics", "error"}
    assert res["run_id"] == SECRET_RUN_ID and res["error"] is None and res["output"] == GOOD
    assert tuple(res["metrics"]) == rc.METRIC_KEYS
    assert res["metrics"]["input_tokens"] == 10 and res["metrics"]["reasoning_tokens"] == 2
    assert isinstance(res["metrics"]["elapsed_seconds"], float)


def test_the_example_case_runs_offline_from_the_files_in_the_repository(capsys):
    code = rc.main([str(HERE / "example_case.json"), "--fixture", str(HERE / "example_response.json")])
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["error"] is None and len(res["output"]["candidates"]) == 1
    assert res["metrics"]["model"] == "fixture-model" and res["metrics"]["cost_usd"] is None


def test_the_model_sees_only_instructions_question_and_packet(tmp_path):
    system, user = rc.build_prompt(case(), "INSTR")
    assert system == "INSTR"
    for text in ("Does X change how Y is read?", "abc123", "First observation text.", "Second observation text.", "C2"):
        assert text in user
    for hidden in (SECRET_RUN_ID, SECRET_PROVENANCE, "NEVER SHOWN", "provenance", "run_id"):
        assert hidden not in system and hidden not in user


def test_dry_run_prints_the_prompt_and_hashes_and_calls_no_adapter(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(rc.ADAPTERS, "fixture", lambda *a: pytest.fail("an adapter was called"))
    code = rc.main([write(tmp_path, "case.json", case()), "--dry-run"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["system_sha256"] == rc.sha(out["system"]) and out["user_sha256"] == rc.sha(out["user"])
    assert out["system"] == rc.INSTRUCTIONS.read_text()
    assert SECRET_PROVENANCE not in json.dumps(out)


def test_instructions_state_the_output_contract_and_carry_no_grading_text():
    t = rc.INSTRUCTIONS.read_text()
    for word in ("candidates", "abstention_reason", "statement", "scope", "justification", "limitations", "evidence",
                 "claim_id", "role", "contribution", "supports", "challenges", "qualifies", "context"):
        assert word in t
    for word in ("grader", "expected answer", "rubric", "benchmark"):
        assert word not in t.lower()


def test_a_code_fence_is_accepted_but_other_text_is_not_repaired(tmp_path, capsys):
    code, res = go(tmp_path, capsys, case(), fixture={"text": "```json\n" + json.dumps(GOOD) + "\n```"})
    assert code == 0 and res["output"] == GOOD
    code, res = go(tmp_path, capsys, case(), fixture={"text": "Here you go: " + json.dumps(GOOD)})
    assert code == 1 and res["output"] is None and res["error"].startswith("invalid_json:")


@pytest.mark.parametrize("text", ['{"candidates": []}', '{"candidates": "x", "abstention_reason": null}', "[1]",
                                  json.dumps({**GOOD, "extra": 1})])
def test_wrong_top_level_shape_is_a_shape_error_with_null_output(tmp_path, capsys, text):
    code, res = go(tmp_path, capsys, case(), fixture={"text": text})
    assert code == 1 and res["output"] is None and res["error"].startswith("shape:")


def test_truncated_and_empty_responses_are_told_apart(tmp_path, capsys):
    code, res = go(tmp_path, capsys, case(), fixture={"text": '{"candidates": [', "truncated": True})
    assert res["error"].startswith("truncated_output:")
    code, res = go(tmp_path, capsys, case(), fixture={"text": "  "})
    assert res["error"].startswith("empty_response:")


def test_unknown_usage_is_null_not_zero_and_cost_is_null_without_rates(tmp_path, capsys):
    code, res = go(tmp_path, capsys, case(), fixture={"text": json.dumps(GOOD), "usage": {"input_tokens": 10}})
    m = res["metrics"]
    assert m["input_tokens"] == 10 and m["output_tokens"] is None and m["cached_tokens"] is None
    assert m["reasoning_tokens"] is None and m["cost_usd"] is None and m["model"] is None


def test_cost_from_stated_rates_only():
    class A:
        price_input, price_output, price_cached = 2.0, 10.0, 0.5
    u = {"input_tokens": 1000, "output_tokens": 100, "cached_tokens": 0, "reasoning_tokens": None}
    assert rc.cost(A, u) == pytest.approx((1000 * 2 + 100 * 10) / 1e6)
    assert rc.cost(A, {**u, "cached_tokens": 400}) == pytest.approx((600 * 2 + 400 * 0.5 + 100 * 10) / 1e6)
    A.price_cached = None
    assert rc.cost(A, {**u, "cached_tokens": 400}) is None          # a cached price is never guessed
    assert rc.cost(A, {**u, "output_tokens": None}) is None
    A.price_output = None
    assert rc.cost(A, u) is None


@pytest.mark.parametrize("bad", [case(question=" "), case(packet={"revision": "r"}), case(packet={"revision": "r", "requested": [], "claims": "x"})])
def test_a_bad_case_is_an_input_error_and_calls_nothing(tmp_path, capsys, monkeypatch, bad):
    monkeypatch.setitem(rc.ADAPTERS, "fixture", lambda *a: pytest.fail("an adapter was called"))
    code, res = go(tmp_path, capsys, bad)
    assert code == 1 and res["output"] is None and res["error"].startswith("input_invalid:") and res["run_id"] == SECRET_RUN_ID


@pytest.mark.parametrize("raw", ["not json", "[]", '{"question": "q"}', '{"run_id": ""}'])
def test_without_a_run_id_nothing_is_written(tmp_path, capsys, raw):
    assert rc.main([write(tmp_path, "case.json", raw)]) == 2
    assert capsys.readouterr().out == ""


def test_a_prompt_over_the_limit_is_refused_not_truncated(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(rc.ADAPTERS, "fixture", lambda *a: pytest.fail("an adapter was called"))
    code, res = go(tmp_path, capsys, case(), "--max-input-chars", "50")
    assert code == 1 and res["error"].startswith("input_too_large:") and "nothing is truncated" in res["error"]


def test_external_adapters_need_live_and_do_nothing_without_it(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(rc.subprocess, "run", lambda *a, **k: pytest.fail("a program was run"))
    p = write(tmp_path, "case.json", case())
    assert rc.main([p, "--adapter", "command", "--command", "echo hi"]) == 2
    assert rc.main([p, "--adapter", "openai", "--base-url", "http://127.0.0.1:9", "--model", "m"]) == 2
    assert capsys.readouterr().out == ""


def test_openai_adapter_needs_url_model_and_key_before_any_request(tmp_path, capsys, monkeypatch):
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("a request was sent"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    p = write(tmp_path, "case.json", case())
    assert rc.main([p, "--adapter", "openai", "--live"]) == 2
    assert rc.main([p, "--adapter", "openai", "--live", "--base-url", "http://127.0.0.1:9", "--model", "m"]) == 2


def test_out_refuses_to_overwrite_and_save_raw_keeps_the_text(tmp_path, capsys):
    out = tmp_path / "result.json"
    out.write_text("keep me")
    fx = write(tmp_path, "fx.json", {"text": json.dumps(GOOD)})
    base = [write(tmp_path, "case.json", case()), "--fixture", fx]
    assert rc.main(base + ["--out", str(out)]) == 2 and out.read_text() == "keep me"
    raw = tmp_path / "raw.txt"
    assert rc.main(base + ["--out", str(out), "--force", "--save-raw", str(raw)]) == 0
    assert json.loads(out.read_text())["output"] == GOOD and json.loads(raw.read_text()) == GOOD


def test_command_adapter_gets_the_prompt_and_reports_usage_and_elapsed(tmp_path, capsys):
    prog = tmp_path / "prog.py"
    prog.write_text("import json, sys, time\nr = json.load(sys.stdin)\ntime.sleep(0.05)\n"
                    "assert 'First observation text.' in r['user'] and r['model'] == 'm1' and r['reasoning_effort'] == 'low'\n"
                    "print(json.dumps({'text': json.dumps(%r), 'usage': {'input_tokens': 7, 'output_tokens': 3}}))\n" % GOOD)
    code = rc.main([write(tmp_path, "case.json", case()), "--adapter", "command", "--live", "--model", "m1", "--reasoning-effort", "low",
                    "--command", f"{sys.executable} {prog}", "--price-input", "1", "--price-output", "2"])
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["output"] == GOOD
    m = res["metrics"]
    assert (m["model"], m["reasoning_effort"], m["input_tokens"], m["output_tokens"]) == ("m1", "low", 7, 3)
    assert m["elapsed_seconds"] >= 0.05 and m["cost_usd"] == pytest.approx(13e-6)


def test_command_adapter_failure_is_a_transport_error(tmp_path, capsys):
    prog = tmp_path / "prog.py"
    prog.write_text("import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    code = rc.main([write(tmp_path, "case.json", case()), "--adapter", "command", "--live", "--command", f"{sys.executable} {prog}"])
    res = json.loads(capsys.readouterr().out)
    assert code == 1 and res["output"] is None and res["error"].startswith("transport: command exited 3: boom")
    assert res["metrics"]["elapsed_seconds"] is not None and res["metrics"]["input_tokens"] is None


class Stub:
    """A localhost stand-in for an OpenAI-compatible endpoint: records every request it gets."""

    def __init__(self, status=200, body=None):
        self.requests, self.status = [], status
        self.body = body
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers["Content-Length"])
                outer.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "json": json.loads(self.rfile.read(n))})
                data = json.dumps(outer.body if outer.status == 200 else {"error": "stub failure"}).encode()
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def stub():
    made = []

    def make(**kw):
        made.append(Stub(**kw))
        return made[-1]
    yield make
    for s in made:
        s.close()


def live_args(tmp_path, s, *extra):
    return [write(tmp_path, "case.json", case()), "--adapter", "openai", "--live", "--base-url", s.url, "--model", "m-asked",
            "--reasoning-effort", "high", "--max-output-tokens", "4000", *extra]


def test_openai_adapter_sends_the_prompt_and_maps_usage(tmp_path, capsys, monkeypatch, stub):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    s = stub(body={"model": "m-served", "choices": [{"message": {"content": json.dumps(GOOD)}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 900, "completion_tokens": 250, "prompt_tokens_details": {"cached_tokens": 300},
                             "completion_tokens_details": {"reasoning_tokens": 100}}})
    code = rc.main(live_args(tmp_path, s, "--price-input", "2", "--price-output", "10", "--price-cached", "0.5"))
    res = json.loads(capsys.readouterr().out)
    assert code == 0 and res["output"] == GOOD and len(s.requests) == 1
    req = s.requests[0]
    assert req["path"] == "/v1/chat/completions" and req["auth"] == "Bearer test-key"
    j = req["json"]
    assert j["model"] == "m-asked" and j["reasoning_effort"] == "high" and j["max_completion_tokens"] == 4000
    assert [m["role"] for m in j["messages"]] == ["system", "user"] and "Second observation text." in j["messages"][1]["content"]
    assert SECRET_RUN_ID not in json.dumps(j) and SECRET_PROVENANCE not in json.dumps(j) and "test-key" not in json.dumps(j)
    m = res["metrics"]
    assert (m["model"], m["input_tokens"], m["output_tokens"], m["cached_tokens"], m["reasoning_tokens"]) == ("m-served", 900, 250, 300, 100)
    assert m["cost_usd"] == pytest.approx((600 * 2 + 300 * 0.5 + 250 * 10) / 1e6)
    assert "test-key" not in json.dumps(res)


def test_openai_adapter_http_error_is_one_transport_error_and_is_not_retried(tmp_path, capsys, monkeypatch, stub):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    s = stub(status=500)
    code = rc.main(live_args(tmp_path, s))
    res = json.loads(capsys.readouterr().out)
    assert code == 1 and res["output"] is None and res["error"].startswith("transport: http 500") and len(s.requests) == 1
    assert res["metrics"]["model"] == "m-asked" and res["metrics"]["output_tokens"] is None


def test_openai_adapter_length_finish_is_a_truncated_output(tmp_path, capsys, monkeypatch, stub):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    s = stub(body={"choices": [{"message": {"content": '{"candidates": [{"stat'}, "finish_reason": "length"}], "usage": {}})
    code = rc.main(live_args(tmp_path, s))
    res = json.loads(capsys.readouterr().out)
    assert code == 1 and res["error"].startswith("truncated_output:") and res["output"] is None


def test_elapsed_seconds_covers_the_model_call(tmp_path, capsys, monkeypatch):
    def slow(args, system, user):
        time.sleep(0.05)
        return rc.Reply(json.dumps(GOOD))
    monkeypatch.setitem(rc.ADAPTERS, "fixture", slow)
    code = rc.main([write(tmp_path, "case.json", case())])
    assert json.loads(capsys.readouterr().out)["metrics"]["elapsed_seconds"] >= 0.05
