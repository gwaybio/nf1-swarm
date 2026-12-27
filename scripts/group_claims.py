"""Group accepted claims so Stan can read them together. Read-only and deterministic: no model, network or database.

A group is a lead. Shared papers, entities, paths or words do not show that claims are comparable or independent.
The same method, arguments and Git revision always return the same group.

    study    --claim C19683        same paper, then other papers naming the same trial (NCT number)
    entities --claim C19683        claims sharing specific entities; or --entity CHEBI:40303 (repeatable: claims with all)
    paths    --claim C5766         claims one or two relationships away in the graph of triples
    text     --query "..."         keyword search (BM25) over claim text and paper title
    similar  --claim C19683        claims with the most similar wording and entities
    cluster                        split the whole corpus into groups of similar claims; --claim for the one holding it

Usage: uv run python scripts/group_claims.py <method> [--rev HEAD] [--limit 25] ...
Then read the full records with scripts/evidence_packet.py.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tarfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1"
HUB_CLAIMS = 2000     # an entity on more claims than this (NF1 itself) says nothing about relatedness
HUB_NEIGHBORS = 60    # an entity with more triple neighbours than this is not walked through
COMMON_TERM = 200     # similarity ignores words and entities found in more claims than this
NEIGHBORS = 10        # nearest claims kept per claim when clustering
TRIAL = re.compile(r"\bNCT\d{8}\b", re.I)
TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")
STOP = frozenset(
    "a an and are as at be by for from has have in into is it its of on or that the their these this to was were "
    "what which with about does do how why whether can could should would not no than then there them they we you".split()
)


def number(claim_id):
    return int(re.sub(r"\D", "", claim_id))


def tokens(text):
    return [t for t in TOKEN.findall((text or "").lower()) if t not in STOP]


def load(rev, root=ROOT):
    """(commit, {claim_id: record}) for the accepted claims at a revision."""
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"], cwd=root, text=True).strip()
    records = {}
    with subprocess.Popen(["git", "archive", commit, "claims/accepted"], cwd=root, stdout=subprocess.PIPE) as git:
        with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
            for item in archive:
                if item.name.endswith(".json"):
                    record = json.load(archive.extractfile(item))
                    records[record["claim_id"]] = record
        if git.wait():
            raise ValueError("incomplete git archive")
    return commit, records


class Corpus:
    def __init__(self, records):
        self.records = {c: records[c] for c in sorted(records, key=number)}
        self.entities, self.trials = {}, {}
        self.by_source, self.by_trial, self.by_entity = defaultdict(set), defaultdict(set), defaultdict(set)
        self.edges, self.linked = defaultdict(list), defaultdict(set)
        for cid, r in self.records.items():
            triple = r.get("semantic_triple") or {}
            ends = [triple.get("subject_id"), triple.get("object_id")]
            nodes = [n.get("identifier") for n in r.get("related_nodes") or [] if isinstance(n, dict)]
            self.entities[cid] = set(filter(None, ends + nodes))
            words = " ".join(str(r.get(f) or "") for f in ("claim_text", "source_quote", "notes", "construct"))
            self.trials[cid] = {t.upper() for t in TRIAL.findall(words)}
            for index, keys in ((self.by_source, self.sources(cid)), (self.by_trial, self.trials[cid]),
                                (self.by_entity, self.entities[cid])):
                for key in keys:
                    index[key].add(cid)
            if all(ends) and ends[0] != ends[1]:
                a, b = sorted(ends)
                self.edges[a, b].append(cid)
                self.linked[a].add(b)
                self.linked[b].add(a)

    def sources(self, cid):
        r = self.records[cid]
        return {v.strip().casefold() for f in ("source_pmid", "source_doi") if (v := r.get(f)) and v.strip()}

    def paper(self, cid):
        r = self.records[cid]
        return r.get("source_pmid") or r.get("source_doi") or cid

    def weight(self, entity):
        return math.log((len(self.records) + 1) / (len(self.by_entity[entity]) + 1))


def study(c, seed):
    same = set().union(*(c.by_source[k] for k in c.sources(seed))) - {seed}
    trial = set().union(*(c.by_trial[t] for t in c.trials[seed])) - same - {seed}
    rank = lambda x: (-len(c.entities[seed] & c.entities[x]), number(x))
    return [(x, "same paper") for x in sorted(same, key=rank)] + [(x, "same trial") for x in sorted(trial, key=rank)]


def entities(c, seed=None, wanted=()):
    if wanted:
        found = set.intersection(*(c.by_entity.get(e, set()) for e in wanted))
        return [(x, "names " + ", ".join(wanted)) for x in sorted(found, key=number)]
    shared = defaultdict(list)
    for e in sorted(c.entities[seed]):
        if len(c.by_entity[e]) <= HUB_CLAIMS:
            for x in c.by_entity[e] - {seed}:
                shared[x].append(e)
    rank = lambda x: (-len(shared[x]), -round(sum(map(c.weight, shared[x])), 6), number(x))
    return [(x, "shares " + ", ".join(shared[x])) for x in sorted(shared, key=rank)]


def paths(c, seed, hops=2):
    walkable = lambda e: len(c.linked.get(e, ())) <= HUB_NEIGHBORS
    start = {e for e in c.entities[seed] if walkable(e)}
    seen, frontier, edge_hop = set(start), sorted(start), {}
    for hop in range(1, hops + 1):
        reached = []
        for a in frontier:
            for b in sorted(filter(walkable, c.linked.get(a, ()))):
                edge_hop.setdefault(tuple(sorted((a, b))), 0 if a in start and b in start else hop)
                if b not in seen:
                    seen.add(b)
                    reached.append(b)
        frontier = sorted(reached)
    best = {}
    for (a, b), hop in sorted(edge_hop.items()):
        carriers = set(c.edges[a, b]) | (c.by_entity[a] & c.by_entity[b])
        for place, x in enumerate(sorted(carriers - {seed}, key=number)):
            # The seed's own relationship goes last, and slots spread over many relationships.
            key = (hop == 0, hop, place, min(len(c.by_entity[a]), len(c.by_entity[b])), number(x))
            if x not in best or key < best[x][0]:
                best[x] = (key, f"{a} - {b}, {hop} step{'' if hop == 1 else 's'} away")
    return [(x, why) for x, (_, why) in sorted(best.items(), key=lambda kv: kv[1][0])]


def text(c, query):
    wanted, scores = set(tokens(query)), defaultdict(float)
    docs = {x: Counter(tokens(f"{r.get('claim_text')} {r.get('source_title')}")) for x, r in c.records.items()}
    mean = sum(d.total() for d in docs.values()) / max(1, len(docs))
    for term in sorted(wanted):
        hits = [x for x, d in docs.items() if term in d]
        idf = math.log(1 + (len(docs) - len(hits) + 0.5) / (len(hits) + 0.5))
        for x in hits:
            tf = docs[x][term]
            scores[x] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * docs[x].total() / mean))
    return [(x, f"score {scores[x]:.2f}") for x in sorted(scores, key=lambda x: (-round(scores[x], 9), number(x)))]


class Similarity:
    """Cosine similarity over uncommon words and entities. Paper titles are left out so papers do not define groups."""

    def __init__(self, c):
        raw = {x: set(tokens(r.get("claim_text"))) | c.entities[x] for x, r in c.records.items()}
        count = Counter(t for terms in raw.values() for t in terms)
        self.vectors, self.index = {}, defaultdict(list)
        for x, terms in raw.items():
            v = {t: math.log(len(raw) / count[t]) for t in sorted(terms) if 1 < count[t] <= COMMON_TERM}
            size = math.sqrt(sum(w * w for w in v.values())) or 1.0
            self.vectors[x] = {t: w / size for t, w in v.items()}
            for t, w in self.vectors[x].items():
                self.index[t].append((x, w))

    def nearest(self, seed, limit=None):
        scores = defaultdict(float)
        for t, w in self.vectors[seed].items():
            for x, other in self.index[t]:
                scores[x] += w * other
        scores.pop(seed, None)
        return sorted(((round(s, 6), x) for x, s in scores.items()), key=lambda p: (-p[0], number(p[1])))[:limit]


def clusters(c, max_size, min_similarity):
    """Join the most similar claims first, only when each is among the other's nearest, up to max_size per group."""
    s = Similarity(c)
    near = {x: dict((y, score) for score, y in s.nearest(x, NEIGHBORS)) for x in c.records}
    pairs = [(-score, number(x), number(y), x, y) for x, ys in near.items() for y, score in ys.items()
             if number(x) < number(y) and x in near[y] and score >= min_similarity]
    group = {x: [x] for x in c.records}
    for *_, x, y in sorted(pairs):
        a, b = group[x], group[y]
        if a is not b and len(a) + len(b) <= max_size:
            a.extend(b)
            for member in b:
                group[member] = a
    unique = {id(g): sorted(g, key=number) for g in group.values() if len(g) > 1}
    return sorted(unique.values(), key=lambda g: number(g[0]))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("method", choices=["study", "entities", "paths", "text", "similar", "cluster"])
    p.add_argument("--claim")
    p.add_argument("--entity", action="append", default=[])
    p.add_argument("--query")
    p.add_argument("--rev", default="HEAD")
    p.add_argument("--limit", type=int, default=25, help="most claims (or clusters) to return")
    p.add_argument("--offset", type=int, default=0, help="skip this many, to page through results")
    p.add_argument("--max-size", type=int, default=25, help="cluster: most claims in one group")
    p.add_argument("--min-papers", type=int, default=1, help="cluster: only groups drawing on this many papers")
    p.add_argument("--min-similarity", type=float, default=0.2, help="cluster: weakest link allowed, 0 to 1")
    a = p.parse_args(argv)
    if a.limit < 1 or a.offset < 0:
        p.error("--limit must be at least 1 and --offset at least 0")
    needs = {"study": a.claim, "paths": a.claim, "similar": a.claim, "text": a.query and tokens(a.query),
             "entities": bool(a.claim) != bool(a.entity), "cluster": True}
    if not needs[a.method]:
        p.error({"text": "text needs --query with a searchable word",
                 "entities": "entities needs either --claim or --entity"}.get(a.method, f"{a.method} needs --claim"))
    try:
        commit, records = load(a.rev)
    except (ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        p.error(str(exc))
    c = Corpus(records)
    if a.claim and a.claim not in c.records:
        p.error(f"not an accepted claim at {commit[:9]}: {a.claim}")

    used = {"claim": a.claim, "entity": a.entity, "query": a.query, "limit": a.limit, "offset": a.offset}
    if a.method == "cluster":
        used |= {"max_size": a.max_size, "min_papers": a.min_papers, "min_similarity": a.min_similarity}
    out = {"method": a.method, "version": VERSION, "revision": commit, "arguments": {k: v for k, v in used.items() if v}}
    if a.method == "cluster":
        found = [g for g in clusters(c, a.max_size, a.min_similarity)
                 if len({c.paper(x) for x in g}) >= a.min_papers and (not a.claim or a.claim in g)]
        out["total"] = len(found)
        out["clusters"] = [{"claims": g, "papers": len({c.paper(x) for x in g}),
                            "first_claim": c.records[g[0]]["claim_text"]} for g in found[a.offset:a.offset + a.limit]]
    else:
        if a.method == "similar":
            found = [(x, f"similarity {score:.2f}") for score, x in Similarity(c).nearest(a.claim)]
        else:
            found = {"study": lambda: study(c, a.claim), "paths": lambda: paths(c, a.claim),
                     "entities": lambda: entities(c, a.claim, a.entity), "text": lambda: text(c, a.query)}[a.method]()
        out["total"] = len(found)
        out["claims"] = [{"claim_id": x, "paper": c.paper(x), "why": why, "claim_text": c.records[x]["claim_text"]}
                         for x, why in found[a.offset:a.offset + a.limit]]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
