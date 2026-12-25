#!/usr/bin/env python3
"""Run ONE case of the Stan pilot against ONE model and write one result (trial prototype, experiments/stan_pilot/harness).

    uv run python experiments/stan_pilot/harness/run_case.py CASE.json --adapter fixture --fixture RESPONSE.json
    uv run python experiments/stan_pilot/harness/run_case.py CASE.json --dry-run

Input (one JSON file): {"run_id", "question", "packet": {"revision", "requested", "claims"}, "provenance"}.
The model sees `instructions.md` (system) plus the question and the packet (user). It never sees run_id or
provenance; provenance is opaque to this script and is not read.

Output (one JSON object, stdout or --out): {"run_id", "output", "metrics", "error"}.
  output   {"candidates": [...], "abstention_reason": ...} exactly as the model returned it, or null on error.
  error    null on success, else "<kind>: <detail>" with kind input_invalid | input_too_large | transport |
           empty_response | truncated_output | invalid_json | shape.
  metrics  model, reasoning_effort, input_tokens, output_tokens, cached_tokens, reasoning_tokens,
           elapsed_seconds, cost_usd; null when unknown (never 0 for unknown). Convention: input_tokens includes
           cached tokens and output_tokens includes reasoning tokens, as OpenAI-compatible usage reports them;
           elapsed_seconds is the wall time of the model call only (Emily's software records retrieval time).
Only the top-level shape is checked here ({candidates: list, abstention_reason}). Candidate fields, roles, claim
IDs and the evidence boundary are checked by the pilot's results validation, not by this script.

Adapters: `fixture` (default, offline: replays a saved response), `command` (a local program) and `openai`
(an OpenAI-compatible chat completions endpoint). The last two can reach a model and cost money, so they
refuse to run without --live. There are no retries and no fallback adapter. Exit code: 0 result written with
error null, 1 result written with an error, 2 usage problem and nothing written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = HERE / "instructions.md"
METRIC_KEYS = ("model", "reasoning_effort", "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens",
               "elapsed_seconds", "cost_usd")
USAGE_KEYS = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")


class TransportError(Exception):
    pass


@dataclass
class Reply:
    text: str | None
    usage: dict = field(default_factory=dict)
    model: str | None = None
    truncated: bool = False


# ------------------------------------------------------------------------------------------------ prompt
def build_prompt(case: dict, instructions: str) -> tuple[str, str]:
    """(system, user). Only the question and the packet reach the model."""
    packet = json.dumps(case["packet"], ensure_ascii=False)
    user = f"Question:\n{case['question']}\n\nPacket (JSON):\n{packet}"
    return instructions, user


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_case(case) -> None:
    if not isinstance(case, dict):
        raise ValueError("the input is not a JSON object")
    if not isinstance(case.get("question"), str) or not case["question"].strip():
        raise ValueError("question must be a non-empty string")
    packet = case.get("packet")
    if not isinstance(packet, dict) or not {"revision", "requested", "claims"} <= set(packet):
        raise ValueError("packet must be an object with revision, requested and claims")
    if not isinstance(packet["claims"], list) or not all(isinstance(c, dict) for c in packet["claims"]):
        raise ValueError("packet.claims must be a list of records")


# ------------------------------------------------------------------------------------------------ adapters
def fixture_adapter(args, system, user) -> Reply:
    if not args.fixture:
        raise ValueError("--adapter fixture needs --fixture FILE")
    saved = json.loads(Path(args.fixture).read_text())
    return Reply(saved.get("text"), saved.get("usage") or {}, saved.get("model"), bool(saved.get("truncated")))


def command_adapter(args, system, user) -> Reply:
    """Run a local program: it reads {"system","user","model","reasoning_effort"} on stdin and prints
    {"text", "usage": {...}, "model"?} on stdout."""
    if not args.command:
        raise ValueError("--adapter command needs --command")
    request = {"system": system, "user": user, "model": args.model, "reasoning_effort": args.reasoning_effort}
    try:
        done = subprocess.run(shlex.split(args.command), input=json.dumps(request), capture_output=True, text=True,
                              timeout=args.timeout)
    except subprocess.TimeoutExpired:
        raise TransportError(f"timeout after {args.timeout}s") from None
    except OSError as e:
        raise TransportError(f"cannot run command: {e}") from None
    if done.returncode:
        raise TransportError(f"command exited {done.returncode}: {done.stderr.strip()[:200]}")
    try:
        saved = json.loads(done.stdout)
    except ValueError:
        raise TransportError("command did not print a JSON object") from None
    return Reply(saved.get("text"), saved.get("usage") or {}, saved.get("model"), bool(saved.get("truncated")))


def openai_adapter(args, system, user) -> Reply:
    """POST {base_url}/chat/completions. The base URL has no default and the key comes from an environment variable."""
    import requests
    body = {"model": args.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if args.reasoning_effort:
        body["reasoning_effort"] = args.reasoning_effort
    if args.max_output_tokens:
        body["max_completion_tokens"] = args.max_output_tokens
    try:
        r = requests.post(args.base_url.rstrip("/") + "/chat/completions", json=body, timeout=args.timeout,
                          headers={"Authorization": "Bearer " + os.environ[args.api_key_env]})
    except requests.Timeout:
        raise TransportError(f"timeout after {args.timeout}s") from None
    except requests.RequestException as e:
        raise TransportError(type(e).__name__) from None
    if r.status_code != 200:
        raise TransportError(f"http {r.status_code}: {r.text.strip()[:200]}")
    try:
        data = r.json()
        choice = data["choices"][0]
        text = choice["message"].get("content")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise TransportError("unexpected response body") from None
    u = data.get("usage") or {}
    usage = {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens"),
             "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
             "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")}
    return Reply(text, usage, data.get("model"), choice.get("finish_reason") == "length")


ADAPTERS = {"fixture": fixture_adapter, "command": command_adapter, "openai": openai_adapter}


# ------------------------------------------------------------------------------------------------ result
def number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def cost(args, usage):
    """Dollars from the per-million-token rates given on the command line; null when a rate or a count is missing."""
    i, o, c = usage["input_tokens"], usage["output_tokens"], usage["cached_tokens"]
    if None in (i, o) or args.price_input is None or args.price_output is None:
        return None
    if c:
        if args.price_cached is None:
            return None
        return ((i - c) * args.price_input + c * args.price_cached + o * args.price_output) / 1e6
    return (i * args.price_input + o * args.price_output) / 1e6


def parse_output(text: str):
    """The model's JSON object, strictly: an optional code fence is removed, nothing else is repaired."""
    s = text.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", s, re.S)
    obj = json.loads(m.group(1) if m else s)
    if not isinstance(obj, dict) or set(obj) != {"candidates", "abstention_reason"} or not isinstance(obj["candidates"], list):
        raise TypeError("expected an object with exactly candidates (a list) and abstention_reason")
    return obj


def result(run_id, output, metrics, error):
    return {"run_id": run_id, "output": output, "metrics": {k: metrics.get(k) for k in METRIC_KEYS}, "error": error}


def run(case: dict, args, instructions: str, raw_sink=None) -> dict:
    run_id = case["run_id"]
    metrics = {"model": args.model, "reasoning_effort": args.reasoning_effort}
    try:
        check_case(case)
    except ValueError as e:
        return result(run_id, None, metrics, f"input_invalid: {e}")
    system, user = build_prompt(case, instructions)
    if args.max_input_chars and len(system) + len(user) > args.max_input_chars:
        return result(run_id, None, metrics, f"input_too_large: {len(system) + len(user)} characters, limit {args.max_input_chars}; nothing is truncated")
    started = time.monotonic()
    try:
        reply = ADAPTERS[args.adapter](args, system, user)
    except TransportError as e:
        metrics["elapsed_seconds"] = round(time.monotonic() - started, 3)
        return result(run_id, None, metrics, f"transport: {e}")
    metrics["elapsed_seconds"] = round(time.monotonic() - started, 3)
    usage = {k: number(reply.usage.get(k)) for k in USAGE_KEYS}
    metrics.update(usage)
    metrics["model"] = reply.model or args.model
    metrics["cost_usd"] = cost(args, usage)
    if raw_sink is not None:
        raw_sink(reply.text)
    if not isinstance(reply.text, str) or not reply.text.strip():
        return result(run_id, None, metrics, "empty_response: the model returned no text")
    try:
        output = parse_output(reply.text)
    except ValueError as e:
        kind = "truncated_output" if reply.truncated else "invalid_json"
        return result(run_id, None, metrics, f"{kind}: {e}")
    except TypeError as e:
        return result(run_id, None, metrics, f"shape: {e}")
    return result(run_id, output, metrics, None)


# ------------------------------------------------------------------------------------------------ command line
def parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("case", help="the input JSON file")
    p.add_argument("--adapter", choices=sorted(ADAPTERS), default="fixture")
    p.add_argument("--fixture", help="fixture adapter: JSON file {text, usage?, model?, truncated?}")
    p.add_argument("--command", help="command adapter: program and arguments (no shell)")
    p.add_argument("--base-url", help="openai adapter: endpoint base URL (no default)")
    p.add_argument("--api-key-env", default="OPENAI_API_KEY", help="openai adapter: environment variable holding the key")
    p.add_argument("--live", action="store_true", help="allow the command and openai adapters (they can reach a model and cost money)")
    p.add_argument("--model")
    p.add_argument("--reasoning-effort")
    p.add_argument("--max-output-tokens", type=int)
    p.add_argument("--max-input-chars", type=int, help="refuse (never truncate) a prompt longer than this; a character proxy, not a token ceiling")
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("--price-input", type=float, help="USD per million input tokens")
    p.add_argument("--price-output", type=float, help="USD per million output tokens")
    p.add_argument("--price-cached", type=float, help="USD per million cached input tokens")
    p.add_argument("--instructions", default=str(INSTRUCTIONS))
    p.add_argument("--out", help="write the result here (default stdout); refuses to overwrite without --force")
    p.add_argument("--save-raw", help="also write the model's raw text here (scratch, never the repository)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="print the exact prompt and its hashes; call nothing, write no result")
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        case = json.loads(Path(a.case).read_text())
        run_id = case["run_id"]
        assert isinstance(run_id, str) and run_id
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        print("the input must be a JSON object with a non-empty string run_id", file=sys.stderr)
        return 2
    instructions = Path(a.instructions).read_text()
    if a.dry_run:
        try:
            check_case(case)
        except ValueError as e:
            print(f"input_invalid: {e}", file=sys.stderr)
            return 2
        system, user = build_prompt(case, instructions)
        print(json.dumps({"system": system, "user": user, "system_sha256": sha(system), "user_sha256": sha(user)}, indent=2, ensure_ascii=False))
        return 0
    if a.adapter != "fixture" and not a.live:
        print(f"--adapter {a.adapter} can reach a model and cost money: add --live to allow it. Nothing was done.", file=sys.stderr)
        return 2
    if a.adapter == "openai":
        if not a.base_url or not a.model:
            print("--adapter openai needs --base-url and --model (neither has a default)", file=sys.stderr)
            return 2
        if not os.environ.get(a.api_key_env):
            print(f"{a.api_key_env} is not set in the environment. Nothing was done.", file=sys.stderr)
            return 2
    if a.out and Path(a.out).exists() and not a.force:
        print(f"{a.out} exists; pass --force to overwrite. Nothing was done.", file=sys.stderr)
        return 2
    sink = (lambda t: Path(a.save_raw).write_text(t or "")) if a.save_raw else None
    try:
        res = run(case, a, instructions, sink)
    except ValueError as e:      # an adapter that is misused (for example a missing fixture file option)
        print(str(e), file=sys.stderr)
        return 2
    text = json.dumps(res, indent=2, ensure_ascii=False) + "\n"
    if a.out:
        Path(a.out).write_text(text)
    else:
        sys.stdout.write(text)
    return 0 if res["error"] is None else 1


if __name__ == "__main__":
    sys.exit(main())
