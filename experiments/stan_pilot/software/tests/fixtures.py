"""A small synthetic corpus and helpers shared by the tests of this directory only."""
import json
import subprocess
from pathlib import Path

from corpus import Corpus


def claim(n, text, pmid="PMID:1", entities=(), triple=None, notes="", quote="", doi=None, flags=()):
    cid = f"C{n}"
    rec = {
        "claim_id": cid, "claim_text": text, "status": "accepted", "source_pmid": pmid, "source_doi": doi,
        "source_title": f"title of {pmid}", "source_quote": quote, "notes": notes, "independence_flags": list(flags),
        "related_nodes": [{"label": "Gene", "identifier": e, "edge_type": "HAS_OBJECT"} for e in entities],
        "semantic_triple": ({"subject": "s", "subject_id": triple[0], "predicate": "TREATS", "object": "o", "object_id": triple[1]}
                            if triple else None),
        "evidence_strength": 3, "curation_history": [],
    }
    return rec


def build_records():
    recs = [
        claim(1, "Selumetinib shrank plexiform neurofibromas in children", "PMID:10", ["D:drug", "D:pn"], ("D:drug", "D:pn"),
              notes="registered as NCT00000001"),
        claim(2, "Selumetinib responses lasted beyond one year", "PMID:10", ["D:drug", "D:pn"], ("D:drug", "D:pn"),
              notes="same registry entry NCT00000001"),
        claim(3, "Pain decreased on selumetinib", "PMID:10", ["D:drug", "HP:pain"], ("D:drug", "HP:pain")),
        claim(4, "A second report of the same registered trial", "PMID:11", ["D:drug"], None, notes="trial NCT00000001 extension"),
        claim(5, "Mirdametinib response in adults", "PMID:12", ["D:drug2", "D:pn"], ("D:drug2", "D:pn")),
        claim(6, "Pain was measured by a numeric scale in plexiform neurofibroma", "PMID:13", ["HP:pain", "D:pn"], None),
        claim(7, "Unrelated mouse retina result", "PMID:14", ["G:retina"], None),
        claim(8, "Hub-linked statement one", "PMID:15", ["HUB:nf1", "G:retina"], None),
        claim(9, "Hub-linked statement two", "PMID:16", ["HUB:nf1"], None),
        claim(10, "Hub-linked statement three", "PMID:17", ["HUB:nf1", "D:drug"], None),
        claim(11, "Paired claim-only note on drug and pain", "PMID:18", ["D:drug", "HP:pain"], None),
    ]
    return {r["claim_id"]: r for r in recs}


def make_corpus(records=None, revision="a" * 40):
    return Corpus(revision, records or build_records())


def git_repo(path: Path, records: dict) -> str:
    """A temporary repository whose HEAD holds the records as claims/accepted/*.json; returns the commit id."""
    path.mkdir(parents=True, exist_ok=True)
    d = path / "claims" / "accepted"
    d.mkdir(parents=True)
    for cid, rec in records.items():
        (d / f"{cid}.json").write_text(json.dumps(rec))
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "PATH": __import__("os").environ["PATH"], "HOME": str(path)}
    for cmd in (["git", "init", "-q"], ["git", "add", "."], ["git", "commit", "-q", "-m", "claims"]):
        subprocess.run(cmd, cwd=path, check=True, env=env, capture_output=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()
