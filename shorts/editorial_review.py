#!/usr/bin/env python3
"""Independent cross-model Editorial Agent for NF1 Shorts.

Runs BEFORE ElevenLabs narration or video encoding on a fresh, tool-free model
session (`script_agent.ask`) to check viewer-facing editorial quality:
  1. Does the script genuinely answer the opening question (including 'why' if asked)?
  2. Does the closing scene deliver a concrete 'so what' takeaway?
  3. Is the tone warm, sensitive, person-first, jargon-free, and focused on 1-2 numbers?
  4. Are statements faithful to the cited accepted claims without inventing conclusions?
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EDITORIAL_PROMPT = """You are an independent science-communication editor reviewing a 30-second vertical YouTube Short script for people living with NF1, their families, and friends.
Read the Editorial Brief, the script (question + scenes), and the cited accepted NF1 claims.
Evaluate from the viewer's perspective (NOT hyper-literal pedantic quote-policing):
1. answers_question: Does Scene 1+ genuinely answer the opening question? If the question asks "why", does the script actually explain why? If it cites relative odds, does a lay viewer understand what that means?
2. has_so_what: Does the closing scene give a concrete takeaway the viewer can now explain (why it matters for understanding NF1), rather than a recap or bare number?
3. warm_and_accessible: Is the tone warm, respectful, person-first, and calm for families? Are unfamiliar terms defined plainly? Are numbers restrained (1-3 memorable numbers total, not a wall of stats)?
4. evidence_faithful: Are all claims and numbers faithful to the cited accepted claims without inventing unsupported facts or medical advice?

Return ONLY a single JSON object with keys:
- "decision": "approve" or "revise" (approve ONLY if all four booleans are true)
- "answers_question": boolean
- "has_so_what": boolean
- "warm_and_accessible": boolean
- "evidence_faithful": boolean
- "summary": one concise sentence describing the main viewer takeaway or biggest gap
- "edits": list of at most 3 short, concrete editorial edits (empty list if approved)"""


def load_cited_claims(spec: dict[str, Any], repo: Path = REPO) -> dict[str, dict[str, Any]]:
    cids = sorted({cid for sc in spec.get("scenes", []) for cid in sc.get("support", [])})
    claims: dict[str, dict[str, Any]] = {}
    for cid in cids:
        fp = repo / "claims" / "accepted" / f"{cid}.json"
        if fp.is_file():
            raw = json.loads(fp.read_text())
            claims[cid] = {
                "claim_text": raw.get("claim_text"),
                "source_quote": raw.get("source_quote"),
                "source_year": raw.get("source_year"),
                "source_pmid": raw.get("source_pmid"),
            }
    return claims


def validate_editorial_result(result: dict[str, Any]) -> dict[str, Any]:
    required = {"decision", "answers_question", "has_so_what", "warm_and_accessible", "evidence_faithful", "summary", "edits"}
    if not isinstance(result, dict) or not required.issubset(result):
        raise ValueError(f"Editorial review missing keys: {sorted(required - set(result or {}))}")
    if result["decision"] not in ("approve", "revise"):
        raise ValueError(f"Invalid editorial decision: {result['decision']!r}")
    for key in ("answers_question", "has_so_what", "warm_and_accessible", "evidence_faithful"):
        if not isinstance(result[key], bool):
            raise ValueError(f"Editorial field {key!r} must be boolean")
    if not isinstance(result["edits"], list):
        raise ValueError("Editorial 'edits' must be a list")
    all_ok = all(result[k] for k in ("answers_question", "has_so_what", "warm_and_accessible", "evidence_faithful"))
    if result["decision"] == "approve" and not all_ok:
        result = dict(result, decision="revise")
    return result


def review_script(spec: dict[str, Any], repo: Path = REPO) -> dict[str, Any]:
    import script_agent

    brief = (ROOT / "EDITORIAL_BRIEF.md").read_text()
    payload = {
        "editorial_brief": brief,
        "question": spec["question"],
        "scenes": [
            {"scene": i + 1, "title": sc["title"], "voice": sc["voice"], "support": sc["support"]}
            for i, sc in enumerate(spec["scenes"])
        ],
        "cited_claims": load_cited_claims(spec, repo),
    }
    raw = script_agent.ask(EDITORIAL_PROMPT, payload, stage="editorial_agent")
    return validate_editorial_result(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="Episode spec JSON file")
    parser.add_argument("--out", type=Path, help="Optional JSON path to save editorial review")
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text())
    result = review_script(spec)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    print(text)
    return 0 if result["decision"] == "approve" else 1


if __name__ == "__main__":
    sys.exit(main())
