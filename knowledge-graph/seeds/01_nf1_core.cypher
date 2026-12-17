// Seed: NF1 core biology — gene, protein, pathways
// Source: OMIM #162200, UniProt P21359, HGNC 7765
// Every entity node is keyed by its CURIE in `id` (DESIGN.md G3a), with its name or symbol as a plain property.
// The bare accessions stay as cross-reference properties (uniprot_id, hgnc_id, ncbi_gene_id, reactome_id).

MERGE (nf1:Gene {id: 'NCBIGene:4763'})
SET nf1.symbol = 'NF1', nf1.hgnc_id = '7765', nf1.chromosome = '17q11.2', nf1.ncbi_gene_id = '4763';

MERGE (nfm:Protein {id: 'UniProtKB:P21359'})
SET nfm.name = 'Neurofibromin', nfm.uniprot_id = 'P21359',
    nfm.function_summary = 'RAS-GTPase activating protein converts RAS-GTP to RAS-GDP',
    nfm.molecular_weight_kda = 320;

// The RAS, MEK, ERK, AKT and mTOR family names are the specific human protein, named by its gene symbol.
MERGE (ras:Protein {id: 'UniProtKB:P01112'})
SET ras.name = 'HRAS', ras.uniprot_id = 'P01112', ras.function_summary = 'Small GTPase active in GTP-bound form';
MERGE (mek:Protein {id: 'UniProtKB:Q02750'}) SET mek.name = 'MAP2K1', mek.uniprot_id = 'Q02750';
MERGE (erk:Protein {id: 'UniProtKB:P28482'}) SET erk.name = 'MAPK1', erk.uniprot_id = 'P28482';
MERGE (akt:Protein {id: 'UniProtKB:P31749'})
SET akt.name = 'AKT1', akt.uniprot_id = 'P31749', akt.function_summary = 'PI3K/AKT/mTOR signaling kinase';
MERGE (mtor:Protein {id: 'UniProtKB:P42345'})
SET mtor.name = 'MTOR', mtor.uniprot_id = 'P42345', mtor.function_summary = 'mTORC1/2 nutrient sensing kinase';

// Pathways are Reactome stable ids. The single PI3K/AKT/mTOR node is split into the two Reactome pathways.
MERGE (ras_mapk:Pathway {id: 'REACT:R-HSA-5673001'})
SET ras_mapk.name = 'RAF/MAP kinase cascade', ras_mapk.reactome_id = 'R-HSA-5673001', ras_mapk.kegg_id = 'hsa04010';

MERGE (pip3:Pathway {id: 'REACT:R-HSA-1257604'})
SET pip3.name = 'PIP3 activates AKT signaling', pip3.reactome_id = 'R-HSA-1257604';

MERGE (mtor_sig:Pathway {id: 'REACT:R-HSA-165159'})
SET mtor_sig.name = 'MTOR signalling', mtor_sig.reactome_id = 'R-HSA-165159';

MATCH (a:Gene {id: 'NCBIGene:4763'}), (b:Protein {id: 'UniProtKB:P21359'})
MERGE (a)-[:ENCODES]->(b);

MATCH (a:Protein {id: 'UniProtKB:P21359'}), (b:Pathway {id: 'REACT:R-HSA-5673001'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:P01112'}), (b:Pathway {id: 'REACT:R-HSA-5673001'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:Q02750'}), (b:Pathway {id: 'REACT:R-HSA-5673001'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:P28482'}), (b:Pathway {id: 'REACT:R-HSA-5673001'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:P31749'}), (b:Pathway {id: 'REACT:R-HSA-1257604'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:P42345'}), (b:Pathway {id: 'REACT:R-HSA-165159'})
MERGE (a)-[:PART_OF]->(b);

MATCH (a:Protein {id: 'UniProtKB:P01112'}), (b:Protein {id: 'UniProtKB:Q02750'})
MERGE (a)-[:ACTIVATES]->(b);

MATCH (a:Protein {id: 'UniProtKB:Q02750'}), (b:Protein {id: 'UniProtKB:P28482'})
MERGE (a)-[:ACTIVATES]->(b);

MATCH (a:Protein {id: 'UniProtKB:P21359'}), (b:Protein {id: 'UniProtKB:P01112'})
MERGE (a)-[:INHIBITS]->(b);
