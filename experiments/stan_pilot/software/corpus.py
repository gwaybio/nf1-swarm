"""Read-only access to the accepted claims at a pinned Git revision, plus the small indexes the retrieval routes use.

No network, no database, no model. The corpus is streamed from `git archive <rev> claims/accepted`, the same source as
scripts/evidence_packet.py, and held in memory for the life of the process.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import tarfile
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TRIAL_ID = re.compile(r"\bNCT\d{8}\b", re.I)
TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
STOPWORDS = frozenset(
    "a an and are as at be by for from has have in into is it its of on or that the their these this to was were "
    "what which with about does do how why whether can could should would not no than then there them they we you".split()
)


def resolve_revision(rev: str, repo: Path = REPO_ROOT) -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"], cwd=repo, text=True
    ).strip()


def load_accepted(rev: str, repo: Path = REPO_ROOT) -> tuple[str, dict[str, dict]]:
    """(full commit id, {claim_id: record}) for every accepted claim at rev. Strict: a bad file stops the load."""
    commit = resolve_revision(rev, repo)
    records: dict[str, dict] = {}
    with subprocess.Popen(["git", "archive", commit, "claims/accepted"], cwd=repo, stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            for item in archive:
                if not item.name.endswith(".json"):
                    continue
                if not item.isfile():
                    raise ValueError(f"not a regular claim: {item.name}")
                stream = archive.extractfile(item)
                if stream is None:
                    raise ValueError(item.name)
                record = json.load(stream)
                key = record["claim_id"]
                if key in records or item.name != f"claims/accepted/{key}.json" or record.get("status") != "accepted":
                    raise ValueError(f"invalid accepted claim: {item.name}")
                records[key] = record
        if git.wait():
            raise ValueError("incomplete git archive")
    return commit, records


def claim_number(claim_id: str) -> int:
    return int(re.sub(r"\D", "", claim_id))


def source_keys(record: dict) -> set[str]:
    return {v.strip().casefold() for f in ("source_pmid", "source_doi") if (v := record.get(f)) and v.strip()}


def entity_ids(record: dict) -> list[str]:
    """Ordered unique entity identifiers: the triple's subject and object first, then related_nodes."""
    out: list[str] = []
    t = record.get("semantic_triple") or {}
    for key in ("subject_id", "object_id"):
        if t.get(key):
            out.append(t[key])
    for n in record.get("related_nodes") or []:
        if isinstance(n, dict) and n.get("identifier"):
            out.append(n["identifier"])
    return list(dict.fromkeys(out))


def trial_ids(record: dict) -> set[str]:
    text = " ".join(str(record.get(f) or "") for f in ("claim_text", "source_quote", "notes", "construct"))
    text += " " + " ".join(str(x) for x in record.get("independence_flags") or [])
    return {m.group(0).upper() for m in TRIAL_ID.finditer(text)}


def tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOPWORDS]


class Corpus:
    """Indexes over a {claim_id: record} mapping. Built once; every lookup is deterministic."""

    def __init__(self, revision: str, records: dict[str, dict]):
        self.revision = revision
        self.records = records
        self.n = len(records)
        self.by_source: dict[str, set[str]] = defaultdict(set)
        self.by_trial: dict[str, set[str]] = defaultdict(set)
        self.by_entity: dict[str, set[str]] = defaultdict(set)
        self.entities: dict[str, list[str]] = {}
        self.edges: dict[tuple[str, str], list[str]] = defaultdict(list)   # unordered entity pair -> triple-bearing claims
        self.neighbors: dict[str, set[str]] = defaultdict(set)
        self.has_triple = 0
        for cid in sorted(records, key=claim_number):
            r = records[cid]
            for k in source_keys(r):
                self.by_source[k].add(cid)
            for t in trial_ids(r):
                self.by_trial[t].add(cid)
            ents = entity_ids(r)
            self.entities[cid] = ents
            for e in ents:
                self.by_entity[e].add(cid)
            t = r.get("semantic_triple") or {}
            if t.get("subject_id") and t.get("object_id") and t["subject_id"] != t["object_id"]:
                self.has_triple += 1
                a, b = sorted((t["subject_id"], t["object_id"]))
                self.edges[(a, b)].append(cid)
                self.neighbors[a].add(b)
                self.neighbors[b].add(a)
        self._bm25 = None

    # -- helpers --------------------------------------------------------------------------------------------
    def df(self, entity: str) -> int:
        return len(self.by_entity.get(entity, ()))

    def idf(self, entity: str) -> float:
        return round(math.log((self.n + 1) / (self.df(entity) + 1)), 6)

    def record(self, claim_id: str) -> dict:
        return self.records[claim_id]

    # -- lexical index (BM25, built on first use) ---------------------------------------------------------------
    def bm25(self):
        if self._bm25 is None:
            postings: dict[str, list[tuple[str, int]]] = defaultdict(list)
            lengths: dict[str, int] = {}
            for cid in sorted(self.records, key=claim_number):
                r = self.records[cid]
                toks = tokens(f"{r.get('claim_text', '')} {r.get('source_title', '')}")
                lengths[cid] = len(toks)
                tf: dict[str, int] = defaultdict(int)
                for t in toks:
                    tf[t] += 1
                for t, c in tf.items():
                    postings[t].append((cid, c))
            avg = sum(lengths.values()) / max(1, len(lengths))
            self._bm25 = (postings, lengths, avg)
        return self._bm25
