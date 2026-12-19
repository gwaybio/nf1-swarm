#!/usr/bin/env python3
"""
Claim ID lifecycle management.

Three stages:
  1. Extraction — Dirk deposits a claim with a temporary 8-char hex pending_id.
                  No C#### is assigned yet; the counter does not advance.
  2. Acceptance — Rey calls accept_claim(). C#### is assigned atomically from
                  the Neo4j counter, file is moved to claims/accepted/C####.json.
  3. Rejection  — Rey calls reject_claim(). R#### is assigned atomically from a
                  separate Neo4j counter, file is moved to claims/rejected/R####.json.
                  R#### claims never consume C#### IDs.
  4. Resurrection — a resurrected R#### claim goes back to pending with a new
                    pending_id, then through the normal accept path. The new
                    accepted claim carries resurrected_from = "R####".

Usage (Dirk — extraction):
    from scripts.reserve_claim_id import generate_pending_id
    claim["pending_id"] = generate_pending_id()   # e.g. "a3f8c21b"
    # save to claims/pending/pending_a3f8c21b.json

Usage (Rey — acceptance):
    from scripts.reserve_claim_id import accept_claim
    with driver.session() as s:
        cid = accept_claim("a3f8c21b", s,
                           curated_by="rey", curation_date="2026-11-21")   # appends the `accepted` event

Usage (Rey — rejection):
    from scripts.reserve_claim_id import reject_claim
    with driver.session() as s:
        rid = reject_claim("a3f8c21b", s, "structural",
                           "Predicate not in edge_constraints")   # appends the `rejected` event
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from neo4j import Session

REPO_ROOT     = Path(__file__).parent.parent
PENDING_DIR   = REPO_ROOT / "claims" / "pending"
SECONDARY_DIR = REPO_ROOT / "claims" / "secondary"
ACCEPTED_DIR  = REPO_ROOT / "claims" / "accepted"
REJECTED_DIR  = REPO_ROOT / "claims" / "rejected"

_PENDING_PREFIX = "pending_"


# ── ID generators ─────────────────────────────────────────────────────────────

def generate_pending_id() -> str:
    """Return an 8-char lowercase hex string for a new pending claim."""
    return secrets.token_hex(4)


def pending_filename(pending_id: str) -> Path:
    return PENDING_DIR / f"{_PENDING_PREFIX}{pending_id}.json"


def secondary_filename(pending_id: str) -> Path:
    return SECONDARY_DIR / f"{_PENDING_PREFIX}{pending_id}.json"


def format_claim_id(prefix: str, value: int) -> str:
    """Format a positive integer counter value as '<prefix><4+ zero-padded digits>'."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Counter value must be a positive integer, got {value!r}")
    return f"{prefix}{value:04d}"


def _next_neo4j_counter(session: Session, counter_name: str, prefix: str) -> str:
    """Atomically increment a Neo4j counter and return the formatted ID."""
    result = session.run(
        """
        MATCH (c:Counter {name: $name})
        CALL apoc.lock.nodes([c])
        SET c.value = c.value + 1
        RETURN c.value AS value
        """,
        name=counter_name,
    )
    record = result.single()
    if record is None:
        raise RuntimeError(
            f"Counter '{counter_name}' not found in Neo4j. "
            "Run scripts/build_graph.py --apply --schema to initialise the counters."
        )
    return format_claim_id(prefix, record["value"])


def next_claim_id(session: Session) -> str:
    """Atomically increment the claim_id counter in Neo4j and return the next C####+ ID."""
    return _next_neo4j_counter(session, "claim_id", "C")


# ── Claim lifecycle ───────────────────────────────────────────────────────────

def accept_claim(
    pending_id: str,
    session: Session,
    curated_by: str,
    curation_date: str,
) -> str:
    """
    Accept a pending claim.

    Assigns the next C#### ID (via Neo4j 'claim_id' counter), sets
    status='accepted', appends an `accepted` event (agent curated_by, date
    curation_date) to curation_history, then atomically moves the file to
    claims/accepted/C####.json. A human acceptor makes the claim's agent_type
    manual_validation_of_automated_agent (claim_contract.yaml agent_type), unless a
    person wrote it (manual_agent).

    Uses an OS-level rename (atomic on POSIX) of the pending file to a
    lock-name first, so a competing call for the same pending_id fails
    before any terminal record is written.

    Refuses (ValueError) a claim with source_tier "secondary": it restates a review's citation
    and cannot be accepted (claim_contract.yaml source_tier). The refusal happens before any
    counter moves, and the pending file is put back.

    Returns the assigned C#### ID.
    """
    src = pending_filename(pending_id)
    if not src.exists():
        sec_src = secondary_filename(pending_id)
        if sec_src.exists():
            src = sec_src
        else:
            raise FileNotFoundError(f"Pending claim not found: {src}")

    # Atomically claim exclusive ownership by renaming the pending file.
    # If two callers race, the second rename raises FileNotFoundError.
    lock = src.with_suffix(".lock")
    os.rename(src, lock)

    try:
        claim = json.loads(lock.read_text())
        if claim.get("source_tier") == "secondary":
            raise ValueError(
                f"Cannot accept pending claim {pending_id}: source_tier is 'secondary' "
                "(it restates a cited paper; extract from the primary paper instead)"
            )
        cid = _next_neo4j_counter(session, "claim_id", "C")

        claim["claim_id"]      = cid
        claim["status"]        = "accepted"
        claim["pending_id"]    = None
        claim["curation_history"] = list(claim.get("curation_history") or []) + [
            {"event": "accepted", "date": curation_date, "agent": curated_by}]
        if curated_by == "human" and claim.get("agent_type") == "text_mining_agent":
            claim["agent_type"] = "manual_validation_of_automated_agent"

        dest = ACCEPTED_DIR / f"{cid}.json"
        dest.write_text(json.dumps(claim, indent=2) + "\n")
        lock.unlink()
    except Exception:
        # Restore pending file so the claim is not lost on failure
        os.rename(lock, src)
        raise

    return cid


def reject_claim(
    pending_id: str,
    session: Session,
    rejection_class: str,
    rejection_reason: str = "",
    agent: str = "rey",
    rejection_date: str | None = None,
) -> str:
    """
    Reject a pending claim.

    Assigns the next R#### ID (via Neo4j 'rejection_id' counter), sets
    status='rejected' and appends a `rejected` event (agent, date, rejection_class,
    reason) to curation_history, then moves the file to claims/rejected/R####.json.
    rejection_date defaults to today.

    Uses the same atomic-rename lock as accept_claim.

    Returns the assigned R#### ID.
    """
    if rejection_class not in ("structural", "biological"):
        raise ValueError(
            f"rejection_class must be 'structural' or 'biological', got {rejection_class!r}"
        )

    src = pending_filename(pending_id)
    if not src.exists():
        sec_src = secondary_filename(pending_id)
        if sec_src.exists():
            src = sec_src
        else:
            raise FileNotFoundError(f"Pending claim not found: {src}")

    lock = src.with_suffix(".lock")
    os.rename(src, lock)

    try:
        claim = json.loads(lock.read_text())
        rid = _next_neo4j_counter(session, "rejection_id", "R")

        claim["claim_id"]        = rid
        claim["status"]          = "rejected"
        claim["pending_id"]      = None
        event = {"event": "rejected", "date": rejection_date or date.today().isoformat(), "agent": agent,
                 "rejection_class": rejection_class}
        if rejection_reason:
            event["reason"] = rejection_reason
        claim["curation_history"] = list(claim.get("curation_history") or []) + [event]

        dest = REJECTED_DIR / f"{rid}.json"
        dest.write_text(json.dumps(claim, indent=2) + "\n")
        lock.unlink()
    except Exception:
        os.rename(lock, src)
        raise

    return rid


def resurrect_claim(rejected_id: str, reason: str, agent: str = "rey",
                    resurrection_date: str | None = None) -> str:
    """
    Move a rejected R#### claim back to pending with a fresh pending_id.

    Sets resurrected_from = R####, clears claim_id, resets status to 'pending', and appends a
    `resurrected` event (agent, date, reason) to curation_history. The reason is required and cites
    the new paper. Returns the new pending_id. Rey calls accept_claim() on it after re-grounding.
    """
    if not str(reason or "").strip():
        raise ValueError("a resurrected event needs a reason (cite the new paper)")
    src = REJECTED_DIR / f"{rejected_id}.json"
    if not src.exists():
        raise FileNotFoundError(f"Rejected claim not found: {src}")

    claim = json.loads(src.read_text())
    new_pending_id = generate_pending_id()

    claim["pending_id"]       = new_pending_id   # Fix: must set before writing
    claim["resurrected_from"] = rejected_id
    claim["claim_id"]         = None
    claim["status"]           = "pending"
    # The history keeps the rejected event (the only home of the rejection fields) and gains the resurrected one
    claim["curation_history"] = list(claim.get("curation_history") or []) + [
        {"event": "resurrected", "date": resurrection_date or date.today().isoformat(), "agent": agent,
         "reason": reason}]

    dest = pending_filename(new_pending_id)
    dest.write_text(json.dumps(claim, indent=2) + "\n")
    src.unlink()
    return new_pending_id
