"""Group accepted claims so Stan can read them together. Read-only and deterministic: no model, network or database.

A group is a lead. Shared papers, entities, paths or words do not show that claims are comparable or independent.
The same method, arguments and Git revision always return the same group.

    study    --claim C19683        same paper, then other papers naming the same trial (NCT number)
    entities --claim C19683        claims sharing specific entities; or --entity CHEBI:40303 (repeatable: claims with all)
    paths    --claim C5766         claims one or two relationships away in the graph of triples
    text     --query "..."         keyword search (BM25) over claim text and paper title
    similar  --claim C19683        claims with the most similar wording and entities
    cluster                        split the whole corpus into groups of similar claims; --claim for the one holding it
    search   --query "..."         fused lexical + semantic + graph retrieval (RRF); bridges synonym gaps

Usage: uv run python scripts/group_claims.py <method> [--rev HEAD] [--limit 25] ...
Then read the full records with scripts/evidence_packet.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import pickle
import re
import subprocess
import sys
import tarfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2"
HUB_CLAIMS = 2000     # an entity on more claims than this (NF1 itself) says nothing about relatedness
HUB_NEIGHBORS = 60    # an entity with more triple neighbours than this is not walked through
COMMON_TERM = 200     # similarity ignores words and entities found in more claims than this
NEIGHBORS = 10        # nearest claims kept per claim when clustering
RRF_K = 60            # standard Reciprocal Rank Fusion constant
SVD_COMPONENTS = 150  # TruncatedSVD latent dimensions for semantic index
SVD_RANDOM_STATE = 42 # fixed seed for TruncatedSVD — determinism
PPR_ALPHA = 0.85      # PageRank damping factor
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
    "(commit, {claim_id: record}) for the accepted claims at a revision."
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
        # Rank by total IDF weight of the shared wanted entities, then by claim number for determinism.
        # Previously sorted by claim number only, which returned the 25 lowest-numbered claims regardless
        # of informativeness and silently dropped high-numbered claims like C17457-C17465.
        rank = lambda x: (-round(sum(c.weight(e) for e in wanted if x in c.by_entity.get(e, set())), 6), number(x))
        return [(x, "names " + ", ".join(wanted)) for x in sorted(found, key=rank)]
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
    "Cosine similarity over uncommon words and entities. Paper titles are left out so papers do not define groups."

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
    "Join the most similar claims first, only when each is among the other's nearest, up to max_size per group."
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


# ---------------------------------------------------------------------------
# Search index — cached per (commit, VERSION) under XDG_CACHE_HOME
# ---------------------------------------------------------------------------

def _cache_dir():
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    d = base / "nf1-swarm" / "group_claims"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_search_index(commit):
    """Load cached search index or return None if absent/stale."""
    path = _cache_dir() / f"search_index_{commit}_{VERSION}.pkl"
    if path.exists():
        try:
            with open(path, "rb") as f:
                return pickle.load(f)
        except Exception:
            path.unlink(missing_ok=True)
    return None


def _save_search_index(commit, idx):
    path = _cache_dir() / f"search_index_{commit}_{VERSION}.pkl"
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        pickle.dump(idx, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(path)


def _build_search_index(c, commit):
    """Build and cache a SearchIndex for the corpus. Deterministic: same commit -> same index."""
    cached = _load_search_index(commit)
    if cached is not None:
        return cached
    idx = SearchIndex(c)
    _save_search_index(commit, idx)
    return idx


class SearchIndex:
    """TF-IDF + TruncatedSVD semantic index and claim-entity graph for PersonalizedPageRank.

    Hub-entity handling in PPR
    --------------------------
    The original HUB_CLAIMS=2000 cutoff would discard MONDO:0018975 (NF1 disease, ~17k claims)
    entirely from the entity graph. That means the seed cannot propagate through the most
    fundamental node in the corpus. Instead we keep every entity in the graph but weight each
    edge by the specificity (IDF-like) of the entity:

        edge_weight(claim, entity) = log((N+1) / (count(entity)+1))

    A hub entity like NF1 (count=17k) gets weight ~0.69 while a rare drug entity (count=5) gets
    weight ~8.5. After normalisation inside networkx PPR, hubs still spread signal but far less
    than specific entities. This matches the intuition that "this claim is about NF1" is weak
    signal while "this claim is about CHEBI:40303 AND MONDO:0018975" is strong signal.
    """

    def __init__(self, c):
        try:
            import numpy as np
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.decomposition import TruncatedSVD
            from sklearn.preprocessing import normalize
            import networkx as nx
        except ImportError as e:
            raise ImportError(
                f"search needs scikit-learn and networkx: {e}. "
                "Run: uv sync --extra docs"
            ) from e

        self._ids = sorted(c.records, key=number)   # stable order
        self._id_index = {cid: i for i, cid in enumerate(self._ids)}
        n = len(self._ids)

        # --- Semantic index: TF-IDF + TruncatedSVD ---
        texts = [
            " ".join(tokens(
                (c.records[cid].get("claim_text") or "") + " " +
                (c.records[cid].get("source_title") or "")
            ))
            for cid in self._ids
        ]
        # max_features keeps runtime sane on 33k docs; min_df=2 drops hapax tokens
        tfidf = TfidfVectorizer(max_features=50_000, min_df=2, sublinear_tf=True)
        X = tfidf.fit_transform(texts)
        n_comp = min(SVD_COMPONENTS, X.shape[1] - 1)
        svd = TruncatedSVD(n_components=n_comp, random_state=SVD_RANDOM_STATE)
        X_svd = svd.fit_transform(X)
        self._svd_matrix = normalize(X_svd, norm="l2")  # shape (n, n_comp)
        self._tfidf = tfidf
        self._svd = svd

        # --- Graph index: bipartite claim-entity graph with specificity weights ---
        # Build a dict: claim_idx -> [(entity, weight), ...]
        # and entity -> [claim_idx, ...]
        entity_to_claims = defaultdict(list)
        for i, cid in enumerate(self._ids):
            for ent in c.entities[cid]:
                entity_to_claims[ent].append(i)
        # Build adjacency: claim node i <-> entity node. Use specificity weight.
        # We store the graph as: for each claim idx, list of (entity, w) pairs
        # and reverse mapping entity -> [(claim_idx, w), ...]
        self._entity_to_claims = {}  # entity -> [(claim_idx, weight)]
        self._claim_entities = [[] for _ in range(n)]  # claim_idx -> [(entity, weight)]
        total_claims = len(self._ids)
        for ent, cidxs in entity_to_claims.items():
            w = math.log((total_claims + 1) / (len(cidxs) + 1))  # IDF specificity
            self._entity_to_claims[ent] = [(ci, w) for ci in cidxs]
            for ci in cidxs:
                self._claim_entities[ci].append((ent, w))

        # Keep a reference for PPR entity seed extraction
        self._c = c

    def semantic_scores(self, query_text):
        """Return list of (claim_id, cosine_score) sorted by score desc, then claim number asc."""
        import numpy as np
        q_tfidf = self._tfidf.transform([" ".join(tokens(query_text))])
        q_svd = self._svd.transform(q_tfidf)
        # normalize
        norm = (q_svd ** 2).sum() ** 0.5
        if norm == 0:
            return []
        q_norm = q_svd[0] / norm
        cosines = self._svd_matrix @ q_norm
        pairs = sorted(
            ((float(cosines[i]), self._ids[i]) for i in range(len(self._ids)) if cosines[i] > 0),
            key=lambda p: (-round(p[0], 9), number(p[1]))
        )
        return [(cid, score) for score, cid in pairs]

    def ppr_scores(self, seed_entities, seed_claims, top_n=500):
        """Personalized PageRank seeded from entities and lexical top claims.

        Returns list of (claim_id, ppr_score) sorted desc, claim number asc as tiebreak.

        We build the PPR lazily as a matrix-vector walk rather than constructing a full
        networkx graph over 33k claims (which would be ~1GB). Instead we use a two-level
        bipartite walk:
            claim node -> entity nodes -> claim nodes -> ...
        with specificity weights. This is equivalent to PPR on the bipartite graph projected
        onto claims.

        seed_entities: collection of entity CURIEs from the query
        seed_claims: collection of claim_ids from lexical top hits
        """
        import numpy as np

        n = len(self._ids)
        if n == 0:
            return []

        # Build seed vector: uniform over seed set
        seed_set = set()
        for cid in seed_claims:
            if cid in self._id_index:
                seed_set.add(self._id_index[cid])
        # Also add all claims that mention any seed entity
        for ent in seed_entities:
            for ci, _w in self._entity_to_claims.get(ent, []):
                seed_set.add(ci)

        if not seed_set:
            return []

        v = np.zeros(n, dtype=float)
        for ci in seed_set:
            v[ci] = 1.0
        v /= v.sum()

        # Power iteration for PPR on bipartite claim-entity graph
        # r_t+1 = alpha * T @ r_t + (1-alpha) * v
        # where T is the row-normalised claim->entity->claim transition matrix.
        # We do this implicitly:
        #   1. entity_signal[ent] = sum over claims of r[claim_idx] * edge_weight(claim, ent)
        #   2. claim_signal[i] = sum over entities of entity_signal[ent] * edge_weight(i, ent)
        #   3. row-normalise claim_signal
        alpha = PPR_ALPHA
        r = v.copy()
        for _ in range(20):   # 20 iterations is well past convergence for PPR
            # Step 1: propagate claim signal to entities
            entity_signal = {}
            for ci in range(n):
                if r[ci] == 0:
                    continue
                for ent, w in self._claim_entities[ci]:
                    entity_signal[ent] = entity_signal.get(ent, 0.0) + r[ci] * w
            # Normalise entity signals
            total_ent = sum(entity_signal.values())
            if total_ent > 0:
                for ent in entity_signal:
                    entity_signal[ent] /= total_ent

            # Step 2: propagate entity signal back to claims
            new_r = np.zeros(n, dtype=float)
            for ent, esig in entity_signal.items():
                for ci, w in self._entity_to_claims.get(ent, []):
                    new_r[ci] += esig * w
            total_r = new_r.sum()
            if total_r > 0:
                new_r /= total_r

            r = alpha * new_r + (1 - alpha) * v

        pairs = sorted(
            ((float(r[i]), self._ids[i]) for i in range(n) if r[i] > 0),
            key=lambda p: (-round(p[0], 9), number(p[1]))
        )
        return [(cid, score) for score, cid in pairs]


def _rrf_fuse(ranked_lists, k=RRF_K):
    """Reciprocal Rank Fusion. ranked_lists: list of [(claim_id, ...), ...] ordered best-first."""
    scores = defaultdict(float)
    for ranked in ranked_lists:
        for rank, (cid, *_) in enumerate(ranked, 1):
            scores[cid] += 1.0 / (k + rank)
    # Sort by score desc, then claim number asc for determinism on ties
    return sorted(scores, key=lambda cid: (-round(scores[cid], 12), number(cid)))


_ENTITY_NAME_CACHE: dict[Path, list[tuple[str, str]]] = {}


def _load_entity_names(root: Path = ROOT) -> list[tuple[str, str]]:
    """Load (lowercase_name, curie) pairs from knowledge-graph/seeds/entity_names.csv."""
    csv_path = root / "knowledge-graph" / "seeds" / "entity_names.csv"
    if csv_path in _ENTITY_NAME_CACHE:
        return _ENTITY_NAME_CACHE[csv_path]
    pairs: list[tuple[str, str]] = []
    if csv_path.is_file():
        with open(csv_path, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                cid = (row.get("id") or "").strip()
                name = (row.get("name") or "").strip().lower()
                if cid and len(name) >= 4:
                    pairs.append((name, cid))
        # Prefer longer (more specific) names first
        pairs.sort(key=lambda p: (-len(p[0]), p[1]))
    _ENTITY_NAME_CACHE[csv_path] = pairs
    return pairs


def _extract_query_entities(c, query, explicit_entities=(), root=ROOT):
    """Return non-hub entity CURIEs from explicit --entity flags, verbatim CURIEs, and entity_names.csv."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(curie: str) -> None:
        if curie in c.by_entity and curie not in seen and len(c.by_entity[curie]) <= HUB_CLAIMS:
            seen.add(curie)
            found.append(curie)

    for e in explicit_entities or ():
        _add(e)

    curie_pat = re.compile(r"\b([A-Za-z][A-Za-z0-9_]+:[A-Za-z0-9_./-]+)\b")
    for e in curie_pat.findall(query or ""):
        _add(e)

    q_lower = (query or "").lower()
    if q_lower:
        consumed = [False] * len(q_lower)
        for name, curie in _load_entity_names(root):
            if curie in seen or curie not in c.by_entity:
                continue
            if len(c.by_entity[curie]) > HUB_CLAIMS:
                continue
            if name not in q_lower:
                continue
            pat = re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])")
            matched_span = None
            for m in pat.finditer(q_lower):
                if not any(consumed[m.start():m.end()]):
                    matched_span = (m.start(), m.end())
                    break
            if matched_span is not None:
                for pos in range(matched_span[0], matched_span[1]):
                    consumed[pos] = True
                _add(curie)

    return found


def _text_bm25f(c, query, title_boost=3.0):
    """BM25F over claim_text (1x) + source_title (title_boost x) for scientific precision."""
    wanted = set(tokens(query))
    if not wanted:
        return []
    scores = defaultdict(float)
    docs = {}
    for x, r in c.records.items():
        ct = Counter(tokens(r.get("claim_text")))
        tt = Counter(tokens(r.get("source_title")))
        combined = Counter(ct)
        for term, cnt in tt.items():
            combined[term] += int(round(cnt * title_boost))
        docs[x] = combined
    mean = sum(d.total() for d in docs.values()) / max(1, len(docs))
    df = Counter(t for d in docs.values() for t in d if t in wanted)
    for term, n in df.items():
        idf = math.log((len(docs) - n + 0.5) / (n + 0.5) + 1)
        for x, d in docs.items():
            if tf := d[term]:
                scores[x] += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * d.total() / mean))
    return [(x, f"score {s:.2f}") for x, s in sorted(scores.items(), key=lambda kv: (-round(kv[1], 6), number(kv[0])))]


def _entity_and_sibling_signal(c, query_entities, lex_rank=None):
    """Rank claims matching grounded query entities + same-paper sibling propagation + grounding gaps."""
    if not query_entities:
        return [], []
    scores = defaultdict(float)
    gaps: list[dict[str, str]] = []
    seen_gaps: set[tuple[str, str]] = set()
    lex_rank = lex_rank or {}

    for ent in query_entities:
        w = c.weight(ent)
        carriers = c.by_entity.get(ent, set())
        carrier_sources = set()
        for cid in carriers:
            scores[cid] += w
            carrier_sources |= c.sources(cid)
        # Propagate to sibling claims in the same paper (recovers ungrounded siblings like C17457-C17460)
        for src in carrier_sources:
            for sib in c.by_source.get(src, set()):
                if sib not in carriers:
                    scores[sib] += 0.85 * w
                    gkey = (sib, ent)
                    if gkey not in seen_gaps:
                        seen_gaps.add(gkey)
                        gaps.append({"claim_id": sib, "paper": c.paper(sib), "missing_entity": ent})

    # Tie-break equal entity weights by lexical relevance rather than raw claim number
    ranked = sorted(
        scores.items(),
        key=lambda kv: (-round(kv[1], 9), lex_rank.get(kv[0], 10**9), number(kv[0])),
    )
    gaps.sort(key=lambda g: (number(g["claim_id"]), g["missing_entity"]))
    return ranked, gaps


def _interleave_by_paper(c, ranked_ids, per_round=2):
    """Interleave ranked claims by paper so one large paper cannot monopolize top-K results.

    Preserves relative order within each paper and orders papers by their best-scoring claim.
    """
    by_paper: dict[str, list[str]] = {}
    paper_order: list[str] = []
    for cid in ranked_ids:
        p = c.paper(cid)
        if p not in by_paper:
            by_paper[p] = []
            paper_order.append(p)
        by_paper[p].append(cid)

    out: list[str] = []
    offset = 0
    while True:
        added = False
        for p in paper_order:
            chunk = by_paper[p][offset:offset + per_round]
            if chunk:
                out.extend(chunk)
                added = True
        if not added:
            break
        offset += per_round
    return out


def search(c, query, commit, explicit_entities=(), lexical_top=200, root=ROOT):
    """Fused retrieval: Lexical (BM25) + Semantic (TF-IDF/SVD) + Graph (PPR) + Grounded Entity/Sibling.

    Fused with Reciprocal Rank Fusion (score = sum(1/(60+rank))). Grounded query entities
    (via --entity or entity_names.csv) seed PPR, boost matching claims and same-paper siblings,
    and surface ungrounded siblings as `grounding_gaps`.
    """
    # Signal 1: Title-weighted Lexical (BM25F, 3x title boost)
    lex = _text_bm25f(c, query, title_boost=3.0)   # [(claim_id, "score N.NN"), ...]

    # Signal 2 & 3: Semantic + Graph (needs index)
    idx = _build_search_index(c, commit)

    # Signal 2: Semantic (TF-IDF + SVD)
    sem = [(cid, score) for cid, score in idx.semantic_scores(query)]

    # Grounded query entities (Step 2 / H8)
    lex_rank_pre = {cid: i + 1 for i, (cid, _) in enumerate(lex)}
    query_entities = _extract_query_entities(c, query, explicit_entities=explicit_entities, root=root)
    ent_ranked, grounding_gaps = _entity_and_sibling_signal(c, query_entities, lex_rank=lex_rank_pre)

    # Signal 3: Graph PPR seeded from grounded entities + lexical top hits
    seed_claims = [cid for cid, _ in lex[:lexical_top]]
    ppr = [(cid, score) for cid, score in idx.ppr_scores(query_entities, seed_claims)]

    ranked_lists = [lex, sem, ppr]
    if ent_ranked:
        # Weight grounded entity + sibling signal strongly so exact drugs/phenotypes beat generic NF1 noise
        ranked_lists.extend([ent_ranked, ent_ranked])

    fused_raw = _rrf_fuse(ranked_lists)
    fused = _interleave_by_paper(c, fused_raw, per_round=1)
    fused_pos = {cid: i for i, cid in enumerate(fused)}
    grounding_gaps.sort(key=lambda g: (fused_pos.get(g["claim_id"], 10**9), number(g["claim_id"])))
    lex_rank = {cid: i + 1 for i, (cid, _) in enumerate(lex)}
    sem_rank = {cid: i + 1 for i, (cid, _) in enumerate(sem)}
    ppr_rank = {cid: i + 1 for i, (cid, _) in enumerate(ppr)}
    ent_rank = {cid: i + 1 for i, (cid, _) in enumerate(ent_ranked)}
    result = []
    for cid in fused:
        parts = []
        if cid in ent_rank:
            parts.append(f"ent#{ent_rank[cid]}")
        if cid in lex_rank:
            parts.append(f"lex#{lex_rank[cid]}")
        if cid in sem_rank:
            parts.append(f"sem#{sem_rank[cid]}")
        if cid in ppr_rank:
            parts.append(f"ppr#{ppr_rank[cid]}")
        result.append((cid, "search " + " ".join(parts)))
    return result, {
        "lexical": lex,
        "semantic": sem,
        "graph_ppr": ppr,
        "entity_sibling": ent_ranked,
        "grounded_entities": query_entities,
        "grounding_gaps": grounding_gaps,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("method", choices=["study", "entities", "paths", "text", "similar", "cluster", "search"])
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
    needs = {"study": a.claim, "paths": a.claim, "similar": a.claim,
             "text": a.query and tokens(a.query),
             "search": a.query and tokens(a.query),
             "entities": bool(a.claim) != bool(a.entity), "cluster": True}
    if not needs[a.method]:
        p.error({
            "text": "text needs --query with a searchable word",
            "search": "search needs --query with a searchable word",
            "entities": "entities needs either --claim or --entity",
        }.get(a.method, f"{a.method} needs --claim"))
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
    elif a.method == "search":
        t0 = time.monotonic()
        found, signals = search(c, a.query, commit, explicit_entities=a.entity)
        elapsed = time.monotonic() - t0
        out["total"] = len(found)
        out["wall_seconds"] = round(elapsed, 2)
        if signals.get("grounded_entities"):
            out["grounded_entities"] = signals["grounded_entities"]
        if signals.get("grounding_gaps"):
            out["grounding_gaps"] = signals["grounding_gaps"][:50]
        if len(found) > a.offset + a.limit:
            out["truncated"] = (
                f"returned {a.limit} of {len(found)} (offset {a.offset}); "
                f"raise --limit or narrow the query"
            )
        out["claims"] = [{"claim_id": x, "paper": c.paper(x), "why": why,
                          "claim_text": c.records[x]["claim_text"]}
                         for x, why in found[a.offset:a.offset + a.limit]]
    else:
        if a.method == "similar":
            found = [(x, f"similarity {score:.2f}") for score, x in Similarity(c).nearest(a.claim)]
        else:
            found = {"study": lambda: study(c, a.claim), "paths": lambda: paths(c, a.claim),
                     "entities": lambda: entities(c, a.claim, a.entity), "text": lambda: text(c, a.query)}[a.method]()
        out["total"] = len(found)
        page = found[a.offset:a.offset + a.limit]
        if len(found) > a.offset + a.limit:
            out["truncated"] = (
                f"returned {len(page)} of {len(found)} (offset {a.offset}); "
                f"raise --limit or narrow the query"
            )
        out["claims"] = [{"claim_id": x, "paper": c.paper(x), "why": why,
                          "claim_text": c.records[x]["claim_text"]}
                         for x, why in page]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == "__main__":
    main()
