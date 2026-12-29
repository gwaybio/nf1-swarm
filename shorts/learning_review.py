"""Local Episode 07: learning profiles and the limits of brain imaging."""
from pathlib import Path
import sys,json,subprocess
import project


def prepare(job):
    repo=Path.cwd();sys.path.insert(0,str(repo))
    from scripts.build_graph import load_inputs,make_plan
    job.mkdir(parents=True,exist_ok=True)
    def rev():return subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    revision=rev()
    nodes={'nf':['MONDO:0018975','NF1']};links={};shots=[]
    rows=[
        ('family','Learning difficulties','How common?','About half of children\nwith NF1 experience\nlearning difficulties.','C16057','C16057','GeneReviews'),
        ('focus','Attention','Staying focused','Some children with NF1\nfind it hard to stay focused.','C18131','C18131 C18132',None),
        ('memory','Short-term memory','Working memory','Working memory means\nholding information in mind\nwhile using it.','C30304','C30304','Definition: APA'),
        ('brain','Short-term memory','A memory task','In one study, teens with NF1\nwere less accurate on a working\nmemory task than their peers.','C30304','C30304',None),
        ('nerve','Short-term memory','A clue from brain scans','During that task, some brain\nregions were less active\nin the teens with NF1.','C30304','C30305',None),
        ('person','Learning difficulties','What scans can’t tell us','That finding alone can’t\nexplain why one child finds\nreading harder than math.','C16057','C30305 C13566',None),
        ('bookmath','Learning difficulties','Different skills','In one study, some children\nwith NF1 struggled with reading\nbut not with calculations.','C16057','C13566 C1055',None)]
    for icon,label,title,copy,cid,refs,ref in rows:
        t=json.loads((repo/f'claims/accepted/{cid}.json').read_text())['semantic_triple']
        assert t['subject_id']==nodes['nf'][0] and t['predicate']=='HAS_PHENOTYPE'
        nodes[cid]=[t['object_id'],label];links[cid]=['nf',cid,t['predicate'],'can include',cid]
        s=dict(title=title,copy=copy,voice=' '.join(copy.split()),icon=icon,link=cid,extra=refs.split(),support=refs.split(),reference=ref)
        shots.append(s)
    summary=('Learning difficulties in NF1 vary. Difficulty with a particular skill does not measure a child’s overall intelligence.\n\n'
             '0:00 GeneReviews Table 2 estimates 50–60% experience learning difficulties. This broad category is not a diagnosis of intellectual disability. C16057 describes a separate clinical group, not the source of this estimate. https://www.ncbi.nlm.nih.gov/books/NBK1109/\n'
             '0:12 Working memory: https://dictionary.apa.org/working-memory\n'
             '0:18 Researchers compared 43 adolescents with NF1 and 26 peers on a verbal working memory task. The scans measured changes in blood oxygenation associated with brain activity, not intelligence. Differences in average activation do not establish the cause of any individual’s learning difficulties.\n'
             '0:36 In a separate study of 32 children with NF1, 11 showed reading difficulties without difficulties in number processing or calculation, and one showed the reverse pattern. These are examples, not population estimates.')
    cut=dict(question='How can NF1 affect learning?',name='Learning',summary=summary,theme='iris',scenes=shots,citation_style='graph-key-pilot')
    cfg=dict(nodes=nodes,links=links,cuts={'short':cut})
    (job/'episode.json').write_text(json.dumps(cfg,indent=2,ensure_ascii=False))
    plan=make_plan(load_inputs(repo));assert rev()==revision
    project.export(plan,revision,job)
    return cfg,json.loads((job/'graph.json').read_text())
