#!/usr/bin/env python3
"""Build curation_history and agent_type from the old by/date fields, then retire those fields (issue 186).

Events, each only from data the claim file holds:
  extracted  extraction_date, extracted_by
  verified   verification_date, verified_by            (only when both exist; none do today)
  accepted   curation_date, curated_by                 (status accepted)
  rejected   curation_date, curated_by, or when the claim has neither the date and agent of the git commit that
             added the file to claims/rejected/ (the reason then ends "[date and agent from git commit <hash>]");
             rejection_class and rejection_reason move onto this event
No `grounded` event is built: no old field records a grounding date. A date is never invented: an event with no
real date is left out and reported. A pending claim that has a curated_by or curation_date has no event for
them (pending has no curation event): the values are reported before the fields are removed.
agent_type is text_mining_agent for every claim (no claim records a human, claim_contract.yaml agent_type).
Then extracted_by, extraction_date, verified_by, verification_date, curated_by, curation_date, rejection_class
and rejection_reason are removed.

Usage: uv run python scripts/backfill/backfill_history.py [--apply]
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import REPO, run_backfill  # noqa: E402

RETIRED = ["extracted_by", "extraction_date", "verified_by", "verification_date", "curated_by", "curation_date",
           "rejection_class", "rejection_reason"]
AGENTS = {"dirk", "otto", "archie", "rey", "kim", "graude", "human"}


def git_event(path):
    """(short hash, date, agent) of the commit that added `path` to its folder, or None."""
    out = subprocess.run(["git", "log", "--format=%h|%cs|%an", "--diff-filter=AR", "--", str(path)],
                         capture_output=True, text=True, cwd=REPO).stdout.strip().splitlines()
    if not out:
        return None
    h, d, who = out[-1].split("|", 2)
    return h, d, who.split()[0].lower()


def transform(claim, ctx):
    notes = []
    history, status = [], claim.get("status")
    if claim.get("extraction_date") and claim.get("extracted_by"):
        history.append({"event": "extracted", "date": claim["extraction_date"], "agent": claim["extracted_by"]})
    else:
        notes.append({"field": "curation_history", "message": "no extraction_date or extracted_by: no extracted event"})
    if claim.get("verified_by") or claim.get("verification_date"):
        if claim.get("verified_by") and claim.get("verification_date"):
            history.append({"event": "verified", "date": claim["verification_date"], "agent": claim["verified_by"]})
        else:
            notes.append({"field": "curation_history", "message": f"verified_by {claim.get('verified_by')!r} and "
                          f"verification_date {claim.get('verification_date')!r} are not both set: no verified event"})
    curated_by, curated = claim.get("curated_by"), claim.get("curation_date")
    if status == "accepted":
        if curated_by and curated:
            history.append({"event": "accepted", "date": curated, "agent": curated_by})
        else:
            notes.append({"field": "curation_history", "message": "accepted claim without curated_by and curation_date: no accepted event"})
    elif status == "rejected":
        event = {"event": "rejected", "rejection_class": claim.get("rejection_class"), "reason": claim.get("rejection_reason")}
        if curated_by and curated:
            event.update(date=curated, agent=curated_by)
        else:
            found = ctx["git_event"](ctx["path"])
            if found and found[2] in AGENTS:
                h, d, who = found
                event.update(date=d, agent=who)
                event["reason"] = (f"{event['reason']} " if event["reason"] else "") + f"[date and agent from git commit {h}]"
            else:
                event = None
                notes.append({"field": "curation_history", "message": "rejected claim with no curation_date and no usable git commit: no rejected event"})
        if event:
            history.append({k: event[k] for k in ("event", "date", "agent", "reason", "rejection_class") if k in event})
    elif curated_by or curated:
        notes.append({"field": "curation_history", "message": f"{status} claim has curated_by {curated_by!r} and curation_date "
                      f"{curated!r}, which no curation event can hold (pending has none); values dropped with the retired fields"})
    if status == "rejected" and history and history[-1]["event"] == "rejected" and not history[-1].get("rejection_class"):
        notes.append({"field": "curation_history", "message": "rejected claim without a rejection_class"})
    claim["curation_history"] = history
    claim["agent_type"] = "text_mining_agent"
    for k in RETIRED:
        claim.pop(k, None)
    return claim, notes


if __name__ == "__main__":
    run_backfill("backfill_history", transform, touches=RETIRED + ["curation_history", "agent_type"],
                 fields=["curation_history", "agent_type"] + RETIRED, ctx={"git_event": git_event},
                 counts={"history has extracted event": lambda c: any(e.get("event") == "extracted" for e in c.get("curation_history") or []),
                         "history has accepted event": lambda c: any(e.get("event") == "accepted" for e in c.get("curation_history") or []),
                         "history has rejected event": lambda c: any(e.get("event") == "rejected" for e in c.get("curation_history") or [])})
