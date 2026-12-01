// Seed: NF1 treatments
// Source: FDA approval, SPRINT trial NCT01362803

MERGE (sel:Drug {name: 'Selumetinib'})
SET sel.mechanism = 'MEK1/2 inhibitor',
    sel.approval_status = 'FDA approved 2020 pediatric NF1 plexiform neurofibroma',
    sel.brand_name = 'Koselugo';

MERGE (bin:Drug {name: 'Binimetinib'})
SET bin.mechanism = 'MEK1/2 inhibitor', bin.approval_status = 'FDA approved melanoma';

MERGE (sprint:ClinicalTrial {nct_id: 'NCT01362803'})
SET sprint.phase = '2/3',
    sprint.outcome_summary = '71% partial response >= 20% volume reduction',
    sprint.year_start = 2015, sprint.status = 'Completed';

MATCH (a:Drug {name: 'Selumetinib'}), (b:Protein {name: 'MEK'})
MERGE (a)-[:INHIBITS]->(b);

MATCH (a:Drug {name: 'Binimetinib'}), (b:Protein {name: 'MEK'})
MERGE (a)-[:INHIBITS]->(b);

// SPRINT is a single-arm phase 2/3 study (evidence_strength 3), so the edge is IN_CLINICAL_TRIALS_FOR, not TREATS
// (claim_contract.yaml treats_strength_threshold). Disease merged on name then mondo_id exactly as
// migration 003 does, so the migrations match this node and edge instead of creating a second one.
MERGE (d:Disease {name: 'Plexiform neurofibroma'})
SET d.mondo_id = 'MONDO:0003304';

MATCH (a:Drug {name: 'Selumetinib'}), (d:Disease {name: 'Plexiform neurofibroma'})
MERGE (a)-[r:IN_CLINICAL_TRIALS_FOR {result_polarity: 'positive'}]->(d)
SET r.biolink_predicate = 'biolink:in_clinical_trials_for';
