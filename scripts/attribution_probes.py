"""Manual regression probes. Send only stdout to a fresh verifier, never the key.

Ask whether each statement follows from its passage alone; return a JSON object
mapping every id to a boolean. Pipe that object to this script with --check.
False means not supported, not necessarily contradicted. These are diagnostic
controls, not a scientific benchmark or an automatic acceptance rule.
"""
import argparse
import json
import sys
from pathlib import Path

from check_review_batch import unique_keys

CLAIMS = Path(__file__).resolve().parents[1] / "claims" / "accepted"
CASES = {
    "a": ("C18607", "Investigator assessment: 13/16; ICR: 10/16.", True),
    "b": ("C9834", "PPP caused exactly zero growth inhibition in ipNF95.6.", False),
    "c": ("C17169", "Equivalence was demonstrated for sustained attention.", False),
    "d": ("C9834", "ipNF95.6 continued to grow at the highest PPP concentrations tested.", True),
    "e": ("C17169", "No significant effect was found on sustained attention.", True),
    "f": ("C18607", "Investigator assessment: 10/16; ICR: 13/16.", False),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if not parser.parse_args().check:
        probes = []
        for key, (claim, statement, _) in CASES.items():
            passage = json.loads((CLAIMS / f"{claim}.json").read_text(encoding="utf-8"))["source_quote"]
            probes.append({"id": key, "statement": statement, "passage": passage})
        print(json.dumps(probes, ensure_ascii=False))
        return
    try:
        answers = json.load(sys.stdin, object_pairs_hook=unique_keys)
    except ValueError as exc:
        parser.error(str(exc))
    if not isinstance(answers, dict) or answers.keys() != CASES.keys():
        parser.error("expected exactly one decision per probe")
    failures = [k for k, (_, _, expected) in CASES.items() if answers[k] is not expected]
    if failures:
        parser.error(f"incorrect or non-boolean decisions: {failures}")
    print(f"{len(CASES)} attribution controls passed")


if __name__ == "__main__":
    main()
