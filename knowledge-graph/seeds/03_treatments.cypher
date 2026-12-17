// Seed: NF1 treatments
// Source: FDA approval, SPRINT trial NCT01362803

MERGE (sel:Drug {id: 'CHEBI:90227'})
SET sel.name = 'Selumetinib', sel.chebi_id = 'CHEBI:90227', sel.mechanism = 'MEK1/2 inhibitor',
    sel.approval_status = 'FDA approved 2020 pediatric NF1 plexiform neurofibroma',
    sel.brand_name = 'Koselugo';

MERGE (bin:Drug {id: 'CHEBI:145371'})
SET bin.name = 'Binimetinib', bin.chebi_id = 'CHEBI:145371', bin.mechanism = 'MEK1/2 inhibitor', bin.approval_status = 'FDA approved melanoma';

MERGE (sprint:ClinicalTrial {id: 'CLINICALTRIALS:NCT01362803'})
SET sprint.nct_id = 'NCT01362803', sprint.phase = '2/3',
    sprint.year_start = 2015, sprint.status = 'Completed';

// An earlier version of this seed stored an unsourced '71% partial response' figure. MERGE and SET never drop a
// stored property, so a graph bootstrapped before keeps it unless it is removed here. (No semicolons in comments:
// bootstrap.py splits statements on every semicolon.)
MATCH (sprint:ClinicalTrial {id: 'CLINICALTRIALS:NCT01362803'})
REMOVE sprint.outcome_summary;

MATCH (a:Drug {id: 'CHEBI:90227'}), (b:Protein {id: 'UniProtKB:Q02750'})
MERGE (a)-[:INHIBITS]->(b);

MATCH (a:Drug {id: 'CHEBI:145371'}), (b:Protein {id: 'UniProtKB:Q02750'})
MERGE (a)-[:INHIBITS]->(b);

// FDA-approved indications. The edge goes to the Disease node, keyed by its MONDO id (DESIGN.md G3a), and the
// TREATS edge is merged with result_polarity in the key (008 coalesces claim edges onto it), so a bootstrap never
// creates a second edge.
// `source` and `approval_date` (ISO date, so the edge appears in a time slice) are set outside the key.
MERGE (pn:Disease {id: 'MONDO:0003304'})
SET pn.name = 'Plexiform neurofibroma', pn.mondo_id = 'MONDO:0003304';

// Selumetinib: pediatric patients 2 years and older with symptomatic, inoperable plexiform neurofibromas.
MATCH (a:Drug {id: 'CHEBI:90227'}), (d:Disease {id: 'MONDO:0003304'})
MERGE (a)-[r:TREATS {result_polarity: 'positive'}]->(d)
SET r.source = 'FDA approval 2020-04-10, NDA 213756', r.approval_date = '2020-04-10';

MERGE (mir:Drug {id: 'CHEBI:88249'})
SET mir.name = 'Mirdametinib', mir.mechanism = 'MEK1/2 inhibitor',
    mir.approval_status = 'FDA approved 2025-02-11: adults and children 2 years and older with NF1 and symptomatic plexiform neurofibromas not amenable to complete resection',
    mir.brand_name = 'Gomekli',
    mir.chebi_id = 'CHEBI:88249';

MATCH (a:Drug {id: 'CHEBI:88249'}), (d:Disease {id: 'MONDO:0003304'})
MERGE (a)-[r:TREATS {result_polarity: 'positive'}]->(d)
SET r.source = 'FDA approval 2025-02-11, NDA 219379 and 219389', r.approval_date = '2025-02-11';
