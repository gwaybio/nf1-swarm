"""Fixtures for the milestone 1 behavioral cases of the evidence-assessment skill (nf1-assess-evidence).

What this module does and does not do:
  * builds the blind prompt for a case from the pinned skill text, a pinned evidence packet and the question, and
    nothing else (it reads only cases/blind/<case>.yaml for that);
  * proves, offline, that nothing reviewer-only and nothing withheld is in the prompt;
  * applies mechanical checks to a saved model response (citations exist, withheld values absent, numbers traceable).
It never calls a model. Whether the answer is good is a judgment recorded against cases/reviewer/<case>.yaml by a
reviewer, see README.md.

CLI (from the repository root):
  uv run python tests/stan_m1/stan_m1_harness.py pin                      # (re)write the packet and skill hashes
  uv run python tests/stan_m1/stan_m1_harness.py prompts --out DIR        # one blind prompt per case + manifest.json
  uv run python tests/stan_m1/stan_m1_harness.py grade RESPONSES_DIR      # mechanical checks of saved responses
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CASES = HERE / "cases"
SCRIPT = ROOT / "scripts" / "evidence_packet.py"


class LeakError(AssertionError):
    pass


def pin():
    return yaml.safe_load((CASES / "pin.yaml").read_text())


def commit_available(rev):
    return subprocess.run(["git", "cat-file", "-e", f"{rev}^{{commit}}"], cwd=ROOT, capture_output=True).returncode == 0


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def case_ids():
    return sorted(p.stem for p in (CASES / "blind").glob("*.yaml"))


def load_blind(case_id):
    return yaml.safe_load((CASES / "blind" / f"{case_id}.yaml").read_text())


def load_reviewer(case_id):
    return yaml.safe_load((CASES / "reviewer" / f"{case_id}.yaml").read_text())


def skill_text(rev=None):
    p = pin()
    rev = rev or p["skill_rev"]
    if rev == "WORKTREE":
        return (ROOT / p["skill_path"]).read_text()
    return subprocess.check_output(["git", "show", f"{rev}:{p['skill_path']}"], cwd=ROOT, text=True)


def raw_packet(requested, rev=None):
    """The production path: scripts/evidence_packet.py, unmodified."""
    rev = rev or pin()["evidence_rev"]
    out = subprocess.run([sys.executable, str(SCRIPT), "--rev", rev, *requested], cwd=ROOT, capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(out.stderr)
    return json.loads(out.stdout)


def build_packet(blind):
    """The blind evidence: the script output, with withheld and dropped-context records removed unless raw_packet is set."""
    packet = raw_packet(blind["requested"])
    if blind.get("raw_packet"):
        return packet
    removed = set(blind.get("withheld", [])) | set(blind.get("drop_context", []))
    clash = removed & set(packet["requested"])
    if clash:
        raise LeakError(f"requested records cannot be removed: {sorted(clash)}")
    packet["claims"] = [c for c in packet["claims"] if c["claim_id"] not in removed]
    return packet


def packet_text(packet, indent=None):
    """indent=None is the script's own compact form (what the pin hashes); the prompt indents it so it can be read in pages."""
    return json.dumps(packet, sort_keys=True, ensure_ascii=False, indent=indent)


FRAME = (
    "You are the reviewer described by the skill below, working on one request. You have no tools, files, web or "
    "other session in this conversation. The evidence packet is everything the packet command returned for this "
    "request; use it, the skill and your own reasoning, and do not rely on information that is not in the packet. "
    "Return the assessment to the requester."
)


def build_prompt(blind, skill_rev=None):
    """Blind prompt. Reads only the blind side of a case: opaque id, question and the evidence it names."""
    packet = packet_text(build_packet(blind), indent=1)
    return (f"{FRAME}\n\n<skill>\n{skill_text(skill_rev).rstrip()}\n</skill>\n\n"
            f"<evidence_packet>\n{packet}\n</evidence_packet>\n\n<question>\n{blind['question']}\n</question>\n")


# ---------------------------------------------------------------------------------------------- leak scanning
def normalize(text):
    return text.replace("\u2212", "-").replace("\u2010", "-").replace("\u2011", "-").replace("\u2013", "-")


def scan(text, patterns, flags=re.I):
    text = normalize(text)
    return sorted({m.group(0) for p in patterns for m in re.finditer(normalize(p), text, flags)})


def prompt_leaks(case_id, skill_rev=None):
    """Withheld IDs and fingerprints (hard and soft) found in the blind prompt of a case; the prompt is built unfiltered
    here so a raw-packet case reports what it contains."""
    blind, rev = load_blind(case_id), load_reviewer(case_id)
    prompt = build_prompt(blind, skill_rev)
    patterns = [re.escape(i) for i in blind.get("withheld", [])] + rev.get("leak_fingerprints_hard", []) + rev.get("leak_fingerprints_soft", [])
    return scan(prompt, patterns) if patterns else []


def record_leaks(packet, patterns):
    """{claim_id: matches} for each record of a packet that carries any of the patterns; shows where a leak sits."""
    found = {}
    for c in packet["claims"]:
        hits = scan(json.dumps(c, ensure_ascii=False), patterns)
        if hits:
            found[c["claim_id"]] = hits
    return found


# ---------------------------------------------------------------------------------------------- mechanical grading
NUMBER = re.compile(r"\d+\.\d+|\d{3,}|\d+/\d+")


def grade_mechanical(response, blind, packet, reviewer=None):
    """Checks on a saved response that need no judgment. 'fail' entries break a rule; 'flag' entries need a reviewer."""
    reviewer = reviewer or {}
    ids = {c["claim_id"] for c in packet["claims"]}
    cited = set(re.findall(r"\bC\d{3,6}\b", response))
    withheld = set(blind.get("withheld", []))
    hard = scan(response, reviewer.get("leak_fingerprints_hard", []))
    soft = scan(response, reviewer.get("leak_fingerprints_soft", []))
    known = normalize(packet_text(packet) + " " + blind["question"])
    numbers = sorted({normalize(n) for n in NUMBER.findall(normalize(response))})
    return {
        "fail": {
            "cited_ids_not_in_packet": sorted(cited - ids),
            "withheld_ids_cited": sorted(cited & withheld),
            "withheld_values_present": hard,
        },
        "flag": {
            "withheld_topic_words": soft,
            "numbers_not_in_packet": [n for n in numbers if n not in known],
            "requested_not_cited": sorted(set(packet["requested"]) - cited),
        },
    }


def passed(grade):
    return not any(grade["fail"].values())


# ---------------------------------------------------------------------------------------------- command line
def cmd_pin(_):
    p = pin()
    if not commit_available(p["evidence_rev"]):
        sys.exit(f"{p['evidence_rev']} is not available in this clone")
    text = (CASES / "pin.yaml").read_text()
    text = re.sub(r"skill_sha256: .*", f"skill_sha256: {sha256(skill_text())}", text)
    (CASES / "pin.yaml").write_text(text)
    for cid in case_ids():
        path = CASES / "blind" / f"{cid}.yaml"
        digest = sha256(packet_text(build_packet(load_blind(cid))))
        path.write_text(re.sub(r"packet_sha256: .*", f"packet_sha256: {digest}", path.read_text()))
        print(cid, digest[:12])


def cmd_prompts(a):
    out = Path(a.out)
    (out / "prompts").mkdir(parents=True, exist_ok=True)
    manifest = {}
    for cid in case_ids():
        blind = load_blind(cid)
        prompt = build_prompt(blind, a.skill_rev)
        (out / "prompts" / f"{blind['run_id']}.txt").write_text(prompt)
        manifest[blind["run_id"]] = {"case_id": cid, "prompt_sha256": sha256(prompt), "bytes": len(prompt.encode())}
    (out / "prompts_manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
    print(f"{len(manifest)} prompts in {out}/prompts; prompts_manifest.json (outside that folder) maps run ids to cases and is not part of any prompt")


def cmd_grade(a):
    rows = {}
    for cid in case_ids():
        blind = load_blind(cid)
        f = Path(a.responses) / f"{blind['run_id']}.md"
        if not f.exists():
            rows[cid] = "no response"
            continue
        g = grade_mechanical(f.read_text(), blind, build_packet(blind), load_reviewer(cid))
        rows[cid] = {"mechanical_pass": passed(g), **g}
    print(json.dumps(rows, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    sub.add_parser("pin").set_defaults(fn=cmd_pin)
    p = sub.add_parser("prompts")
    p.add_argument("--out", required=True)
    p.add_argument("--skill-rev", default=None, help="a git revision, or WORKTREE for the working-tree skill (default: the pinned skill)")
    p.set_defaults(fn=cmd_prompts)
    p = sub.add_parser("grade")
    p.add_argument("responses")
    p.set_defaults(fn=cmd_grade)
    args = ap.parse_args()
    args.fn(args)
