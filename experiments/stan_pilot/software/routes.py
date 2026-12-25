"""The four deterministic retrieval routes of the pilot.

Each route returns the ranked claim IDs it nominates for one seed (the seed itself is never in the list; the packet
builder adds it). A route only nominates: shared identifiers do not establish comparability, independence or support.
Nothing is filtered by direction or result, so null and opposing observations are eligible. Ties always break on
ascending claim number. No randomness, no model, no network.

  source_study  1. same publication (PMID or DOI), then other publications sharing a trial registry id
  entities      2. claims sharing specific (non-hub) entity identifiers with the seed
  paths         3. claims on short entity paths from the seed's entities, resolved back to claims
  text          4. question-directed lexical retrieval (BM25 over claim text and source title)
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

from corpus import Corpus, claim_number, source_keys, tokens, trial_ids

ROUTE_VERSION = "1"
DEFAULTS = {
    "hub_max": 2000,        # route 2: an entity linked to more claims than this is a hub and does not nominate
    "hub_max_degree": 60,   # route 3: an entity with more distinct triple neighbours than this is a hub and is not traversed
    "max_hops": 2,          # route 3
    "bm25_k1": 1.2,
    "bm25_b": 0.75,
    "min_score": 0.0,   # route 4: nominate only claims scoring above this
}


@dataclass
class RouteResult:
    name: str
    parameters: dict
    ranked: list[tuple[str, dict]]                       # (claim_id, basis), best first
    notes: dict = field(default_factory=dict)            # hubs ignored, empty-seed reasons, counts
    version: str = ROUTE_VERSION

    def ids(self) -> list[str]:
        return [c for c, _ in self.ranked]


def _params(overrides: dict | None) -> dict:
    p = dict(DEFAULTS)
    p.update(overrides or {})
    return p


def route_source_study(corpus: Corpus, seed: str, exclude: set[str], question: str = "", overrides: dict | None = None) -> RouteResult:
    """Same source first, then same study. The two are different relations and stay labelled apart.

    same_source: another claim from the same publication. same_study: a claim from another publication that names one of
    the seed's trial registry ids (NCT numbers found in its text, quote, notes, construct or independence flags).
    Within a basis, more entities shared with the seed ranks first.
    """
    p = _params(overrides)
    rec = corpus.record(seed)
    seed_entities = set(corpus.entities[seed])
    same_source: set[str] = set()
    for k in source_keys(rec):
        same_source |= corpus.by_source.get(k, set())
    studies = trial_ids(rec)
    same_study: set[str] = set()
    for t in studies:
        same_study |= corpus.by_trial.get(t, set())
    same_study -= same_source
    rows = []
    for basis_rank, label, pool in ((0, "same_source", same_source), (1, "same_study", same_study)):
        for cid in pool - exclude - {seed}:
            shared = len(seed_entities & set(corpus.entities[cid]))
            rows.append(((basis_rank, -shared, claim_number(cid)), cid, {"basis": label, "shared_entities": shared}))
    rows.sort(key=lambda x: x[0])
    notes = {"seed_trial_ids": sorted(studies), "same_source_count": len(same_source - exclude - {seed}),
             "same_study_count": len(same_study - exclude - {seed})}
    return RouteResult("source_study", p, [(c, b) for _, c, b in rows], notes)


def route_entities(corpus: Corpus, seed: str, exclude: set[str], question: str = "", overrides: dict | None = None) -> RouteResult:
    """Claims sharing specific entities with the seed. Hubs (more than hub_max claims) are ignored and listed.

    Rank: more specific shared entities first, then larger summed inverse document frequency, then claim number.
    """
    p = _params(overrides)
    ents = corpus.entities[seed]
    hubs = [e for e in ents if corpus.df(e) > p["hub_max"]]
    specific = [e for e in ents if e not in hubs]
    shared: dict[str, list[str]] = defaultdict(list)
    for e in specific:
        for cid in corpus.by_entity.get(e, ()):
            if cid != seed and cid not in exclude:
                shared[cid].append(e)
    rows = []
    for cid, es in shared.items():
        score = round(sum(corpus.idf(e) for e in es), 6)
        rows.append(((-len(es), -score, claim_number(cid)), cid, {"shared_entities": sorted(es), "idf_sum": score}))
    rows.sort(key=lambda x: x[0])
    notes = {"seed_entities": ents, "ignored_hubs": {e: corpus.df(e) for e in hubs}}
    if not specific:
        notes["empty_reason"] = "seed has no specific entity" if ents else "seed has no entity identifiers"
    return RouteResult("entities", p, [(c, b) for _, c, b in rows], notes)


def route_paths(corpus: Corpus, seed: str, exclude: set[str], question: str = "", overrides: dict | None = None) -> RouteResult:
    """Short paths over the entity graph of semantic triples, resolved back to claims.

    Start: the seed's non-hub entities (distance 0). Expand up to max_hops over triple edges, never through a hub (an
    entity with more than hub_max_degree distinct neighbours). An
    edge reached from a node at distance d has hop d+1; an edge joining two seed entities has hop 0. Each edge resolves to
    the triple-bearing claims that carry it and to claim-only claims that name both endpoints, so claim-only evidence can
    be nominated. Rank: claims on the seed's own relation (hop 0) last; otherwise hop, then the claim's position within its
    edge (so slots spread over many edges), then the rarer endpoint, then claim number.
    """
    p = _params(overrides)
    ents = corpus.entities[seed]
    hubs = {e for e, nb in corpus.neighbors.items() if len(nb) > p["hub_max_degree"]}
    start = [e for e in ents if e not in hubs]
    notes: dict = {"seed_entities": ents, "ignored_hubs": {e: len(corpus.neighbors[e]) for e in ents if e in hubs}}
    if not start:
        notes["empty_reason"] = "seed has no non-hub entity" if ents else "seed has no entity identifiers"
        return RouteResult("paths", p, [], notes)
    dist = {e: 0 for e in start}
    edge_hop: dict[tuple[str, str], int] = {}
    frontier = sorted(start)
    for d in range(p["max_hops"]):
        nxt = []
        for u in frontier:
            for v in sorted(corpus.neighbors.get(u, ())):
                if v in hubs:
                    continue
                edge = (u, v) if u < v else (v, u)
                hop = 0 if (u in start and v in start) else d + 1
                if edge not in edge_hop or hop < edge_hop[edge]:
                    edge_hop[edge] = hop
                if v not in dist:
                    dist[v] = d + 1
                    nxt.append(v)
        frontier = sorted(nxt)
    best: dict[str, tuple] = {}
    for (a, b), hop in sorted(edge_hop.items()):
        rarer = min(corpus.df(a), corpus.df(b))
        carriers = [(c, "triple") for c in corpus.edges.get((a, b), ())]
        both = corpus.by_entity.get(a, set()) & corpus.by_entity.get(b, set())
        carriers += [(c, "claim_only") for c in both if not (corpus.record(c).get("semantic_triple") or {}).get("subject_id")]
        carriers = [x for x in carriers if x[0] != seed and x[0] not in exclude]
        carriers.sort(key=lambda x: (0 if x[1] == "triple" else 1, claim_number(x[0])))
        for within, (cid, kind) in enumerate(carriers):
            # The seed's own relation (hop 0) is nominated last so the arm adds neighbouring relations instead of
            # restating one; within a hop the first claim of every edge comes before the second of any edge.
            key = (1 if hop == 0 else 0, hop, within, rarer, claim_number(cid))
            if cid not in best or key < best[cid][0]:
                best[cid] = (key, {"edge": [a, b], "hop": hop, "kind": kind, "rank_within_edge": within})
    rows = sorted(best.items(), key=lambda kv: kv[1][0])
    notes["edges_considered"] = len(edge_hop)
    return RouteResult("paths", p, [(c, b) for c, (_, b) in rows], notes)


def route_text(corpus: Corpus, seed: str, exclude: set[str], question: str = "", overrides: dict | None = None) -> RouteResult:
    """BM25 over claim text and source title for the question. The seed is excluded here and added by the packet builder."""
    p = _params(overrides)
    postings, lengths, avg = corpus.bm25()
    q = list(dict.fromkeys(tokens(question)))
    notes: dict = {"query_terms": q}
    if not q:
        notes["empty_reason"] = "question has no searchable term"
        return RouteResult("text", p, [], notes)
    scores: dict[str, float] = defaultdict(float)
    n = corpus.n
    for term in q:
        plist = postings.get(term)
        if not plist:
            continue
        idf = math.log(1 + (n - len(plist) + 0.5) / (len(plist) + 0.5))
        for cid, tf in plist:
            denom = tf + p["bm25_k1"] * (1 - p["bm25_b"] + p["bm25_b"] * lengths[cid] / avg)
            scores[cid] += idf * tf * (p["bm25_k1"] + 1) / denom
    rows = [(round(s, 9), cid) for cid, s in scores.items() if cid != seed and cid not in exclude and s > p["min_score"]]
    rows.sort(key=lambda x: (-x[0], claim_number(x[1])))
    return RouteResult("text", p, [(c, {"bm25": s}) for s, c in rows], notes)


ROUTES = {"source_study": route_source_study, "entities": route_entities, "paths": route_paths, "text": route_text}
