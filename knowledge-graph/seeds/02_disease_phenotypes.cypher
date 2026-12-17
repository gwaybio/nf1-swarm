// Seed: NF1 disease and core phenotypes
// Source: OMIM #162200, HPO, GeneReviews
// Entity nodes are keyed by CURIE in `id` (DESIGN.md G3a). The disease keeps the capitalised name that migrations 003 to 008 merge and match on. A phenotype node is named by the label of its HPO id,
// and keeps the bare-form hpo_id as a cross-reference property.

MERGE (nf1d:Disease {id: 'MONDO:0018975'})
SET nf1d.name = 'Neurofibromatosis type 1', nf1d.mondo_id = 'MONDO:0018975', nf1d.omim_id = '162200', nf1d.orpha_id = '636',
    nf1d.icd10 = 'Q85.0', nf1d.prevalence = '1 in 3000 births';

MERGE (calm:Phenotype {id: 'HP:0000957'})
SET calm.name = 'Cafe-au-lait spot', calm.hpo_id = 'HP:0000957', calm.frequency_in_nf1 = '>95%';

MERGE (cnf:Phenotype {id: 'HP:0001067'})
SET cnf.name = 'Neurofibroma', cnf.hpo_id = 'HP:0001067', cnf.frequency_in_nf1 = '>95% in adults';

MERGE (pnf:Phenotype {id: 'HP:0009732'})
SET pnf.name = 'Plexiform neurofibroma', pnf.hpo_id = 'HP:0009732', pnf.frequency_in_nf1 = '30-50%';

MERGE (opg:Phenotype {id: 'HP:0009734'})
SET opg.name = 'Optic nerve glioma', opg.hpo_id = 'HP:0009734', opg.frequency_in_nf1 = '15%';

MERGE (mpnst:Phenotype {id: 'HP:0100697'})
SET mpnst.name = 'Malignant peripheral nerve sheath tumor', mpnst.hpo_id = 'HP:0100697', mpnst.frequency_in_nf1 = '8-15% lifetime';

MATCH (a:Gene {id: 'NCBIGene:4763'}), (b:Disease {id: 'MONDO:0018975'})
MERGE (a)-[:ASSOCIATED_WITH]->(b);

MATCH (a:Disease {id: 'MONDO:0018975'}), (b:Phenotype {id: 'HP:0000957'})
MERGE (a)-[:ASSOCIATED_WITH]->(b);

MATCH (a:Disease {id: 'MONDO:0018975'}), (b:Phenotype {id: 'HP:0009732'})
MERGE (a)-[:ASSOCIATED_WITH]->(b);

MATCH (a:Disease {id: 'MONDO:0018975'}), (b:Phenotype {id: 'HP:0009734'})
MERGE (a)-[:ASSOCIATED_WITH]->(b);

MATCH (a:Disease {id: 'MONDO:0018975'}), (b:Phenotype {id: 'HP:0100697'})
MERGE (a)-[:ASSOCIATED_WITH]->(b);
