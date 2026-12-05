"""knowledge_graph/seeds/03_treatments.cypher: the two FDA approvals are keyed so that a bootstrap
(seeds, then migrations) never creates a second node or edge. Offline: reads the Cypher files only.
The replay against Neo4j is done by hand in a rolled-back transaction.

Run:  uv run --extra dev pytest tests/code/test_seeds.py -q
"""
import re
from pathlib import Path

KG = Path(__file__).parent.parent.parent / "knowledge_graph"
SEED = (KG / "seeds" / "03_treatments.cypher")
MIG_003 = next((KG / "migrations").glob("003_*.cypher"))
MIG_008 = next((KG / "migrations").glob("008_*.cypher"))


def code(path):
    return "\n".join(l for l in Path(path).read_text().splitlines() if not l.strip().startswith("//"))


def statements(path):
    return [s.strip() for s in code(path).split(";") if s.strip()]


def treats_edges():
    """{drug name: (target label, target name, edge key, SET clause)} for every TREATS statement in the seed."""
    out = {}
    for s in statements(SEED):
        m = re.search(r"MATCH \(a:Drug \{name: '([^']+)'\}\), \(d:(\w+) \{name: '([^']+)'\}\)\s*"
                      r"MERGE \(a\)-\[r:TREATS (\{[^}]*\})\]->\(d\)\s*SET (.*)", s, re.S)
        if m:
            out[m.group(1)] = (m.group(2), m.group(3), m.group(4), m.group(5).strip())
    return out


def test_every_treats_statement_in_the_seed_is_one_the_extractor_validated():
    """No TREATS relationship may exist outside treats_edges(): an unkeyed, unnamed or differently
    shaped one (e.g. MERGE (a)-[r:TREATS]->(d)) would otherwise pass unseen."""
    mentions = [s for s in statements(SEED) if re.search(r"\bTREATS\b", s)]
    assert len(mentions) == len(treats_edges()) == 2, mentions


def test_every_seed_treats_edge_goes_to_the_disease_not_the_phenotype():
    assert not re.search(r"Phenotype \{hpo_id: 'HP:0009732'\}", code(SEED))
    assert not re.search(r"\[:TREATS[\]\{ ]", code(SEED)), "a TREATS edge without a keyed variable"
    assert set(treats_edges()) == {"Selumetinib", "Mirdametinib"}
    assert all(label == "Disease" and name == "Plexiform neurofibroma" for label, name, _, _ in treats_edges().values())


def test_the_edge_key_is_the_one_migration_008_coalesces_on():
    assert "MERGE (x)-[:TREATS {result_polarity: 'positive'}]->(d)" in code(MIG_008)
    for drug, (_, _, key, _) in treats_edges().items():
        assert key == "{result_polarity: 'positive'}", f"{drug}: only result_polarity may be in the key; source is set outside it"


def test_the_disease_node_is_merged_by_name_then_given_its_mondo_id_exactly_as_migration_003_does():
    assert "MERGE (n:Disease {name: 'Plexiform neurofibroma'}) SET n.mondo_id = 'MONDO:0003304'" in code(MIG_003)
    seed = code(SEED)
    assert re.search(r"MERGE \(pn:Disease \{name: 'Plexiform neurofibroma'\}\)\s*SET pn\.mondo_id = 'MONDO:0003304'", seed)
    assert len(re.findall(r"MERGE \(\w+:Disease", seed)) == 1


def test_the_edge_sources_are_the_approvals():
    edges = treats_edges()
    assert edges["Selumetinib"][3].startswith("r.source = 'FDA approval 2020-04-10, NDA 213756'")
    assert edges["Mirdametinib"][3].startswith("r.source = 'FDA approval 2025-02-11, NDA 219379 and 219389'")


def test_each_edge_has_an_iso_approval_date_matching_its_source_and_outside_the_key():
    edges = treats_edges()
    for drug, date in (("Selumetinib", "2020-04-10"), ("Mirdametinib", "2025-02-11")):
        _, _, key, sets = edges[drug]
        assert f"r.approval_date = '{date}'" in sets and f"FDA approval {date}" in sets
        assert "approval_date" not in key


def test_mirdametinib_is_a_drug_node_with_its_approval():
    seed = code(SEED)
    m = re.search(r"MERGE \(mir:Drug \{name: 'Mirdametinib'\}\)\s*SET (.*?);", seed, re.S)
    assert m
    sets = m.group(1)
    assert "mir.mechanism = 'MEK1/2 inhibitor'" in sets and "mir.brand_name = 'Gomekli'" in sets
    # Kim's guide: every new drug is stamped with its chebi_id when the node is created (ChEBI 88249 = PD 0325901 = mirdametinib)
    assert "mir.chebi_id = 'CHEBI:88249'" in sets
    assert ("mir.approval_status = 'FDA approved 2025-02-11: adults and children 2 years and older with NF1 and "
            "symptomatic plexiform neurofibromas not amenable to complete resection'") in sets


def test_the_drug_exists_before_its_edge_and_the_disease_before_both_edges():
    stmts = statements(SEED)
    pos = lambda needle: next(i for i, s in enumerate(stmts) if needle in s)
    assert pos("MERGE (mir:Drug") < pos("MATCH (a:Drug {name: 'Mirdametinib'})")
    assert pos("MERGE (pn:Disease") < pos("MATCH (a:Drug {name: 'Selumetinib'}), (d:Disease")
    assert pos("MERGE (sel:Drug") < pos("MATCH (a:Drug {name: 'Selumetinib'}), (d:Disease")


def test_the_sprint_trial_has_no_unsourced_outcome_figure_and_keeps_its_other_properties():
    seed = code(SEED)
    assert "71%" not in seed
    # the only mention of outcome_summary is the REMOVE that clears a value stored by an earlier bootstrap
    assert re.findall(r"[^\n]*outcome_summary[^\n]*", seed) == ["REMOVE sprint.outcome_summary;"]
    assert re.search(r"MATCH \(sprint:ClinicalTrial \{nct_id: 'NCT01362803'\}\)\s*REMOVE sprint\.outcome_summary", seed)
    assert re.search(r"MERGE \(sprint:ClinicalTrial \{nct_id: 'NCT01362803'\}\)\s*SET sprint\.phase = '2/3',\s*"
                     r"sprint\.year_start = 2015, sprint\.status = 'Completed'", seed)


def test_the_other_seed_statements_are_unchanged():
    seed = code(SEED)
    for needle in ("MERGE (sel:Drug {name: 'Selumetinib'})", "sel.brand_name = 'Koselugo'", "MERGE (bin:Drug {name: 'Binimetinib'})",
                   "MATCH (a:Drug {name: 'Selumetinib'}), (b:Protein {name: 'MEK'})\nMERGE (a)-[:INHIBITS]->(b)",
                   "MATCH (a:Drug {name: 'Binimetinib'}), (b:Protein {name: 'MEK'})\nMERGE (a)-[:INHIBITS]->(b)"):
        assert needle in seed, needle


def test_no_seed_comment_contains_a_semicolon_because_bootstrap_splits_on_every_one():
    for p in sorted((KG / "seeds").glob("*.cypher")):
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if line.strip().startswith("//"):
                assert ";" not in line, f"{p.name}:{n} a semicolon in a comment splits the statement"
