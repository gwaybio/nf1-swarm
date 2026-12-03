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
    sprint.year_start = 2015, sprint.status = 'Completed';

// An earlier version of this seed stored an unsourced '71% partial response' figure. MERGE and SET never drop a
// stored property, so a graph bootstrapped before keeps it unless it is removed here. (No semicolons in comments:
// bootstrap.py splits statements on every semicolon.)
MATCH (sprint:ClinicalTrial {nct_id: 'NCT01362803'})
REMOVE sprint.outcome_summary;

MATCH (a:Drug {name: 'Selumetinib'}), (b:Protein {name: 'MEK'})
MERGE (a)-[:INHIBITS]->(b);

MATCH (a:Drug {name: 'Binimetinib'}), (b:Protein {name: 'MEK'})
MERGE (a)-[:INHIBITS]->(b);

// FDA-approved indications. The edge goes to the Disease node, keyed exactly as migrations 003 and 008 key it:
// the Disease is merged by name and then given its mondo_id (003), and the TREATS edge is merged with
// result_polarity in the key (008 coalesces claim edges onto it), so a bootstrap never creates a second node or edge.
// `source` and `approval_date` (ISO date, so the edge appears in a time slice) are set outside the key.
MERGE (pn:Disease {name: 'Plexiform neurofibroma'})
SET pn.mondo_id = 'MONDO:0003304';

// Selumetinib: pediatric patients 2 years and older with symptomatic, inoperable plexiform neurofibromas.
MATCH (a:Drug {name: 'Selumetinib'}), (d:Disease {name: 'Plexiform neurofibroma'})
MERGE (a)-[r:TREATS {result_polarity: 'positive'}]->(d)
SET r.source = 'FDA approval 2020-04-10, NDA 213756', r.approval_date = '2020-04-10';

MERGE (mir:Drug {name: 'Mirdametinib'})
SET mir.mechanism = 'MEK1/2 inhibitor',
    mir.approval_status = 'FDA approved 2025-02-11: adults and children 2 years and older with NF1 and symptomatic plexiform neurofibromas not amenable to complete resection',
    mir.brand_name = 'Gomekli',
    mir.chebi_id = 'CHEBI:88249';

MATCH (a:Drug {name: 'Mirdametinib'}), (d:Disease {name: 'Plexiform neurofibroma'})
MERGE (a)-[r:TREATS {result_polarity: 'positive'}]->(d)
SET r.source = 'FDA approval 2025-02-11, NDA 219379 and 219389', r.approval_date = '2025-02-11';
