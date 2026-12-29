"""Bone health episode: verify diagram edges against the accepted graph projection."""
import json
from pathlib import Path
import subprocess
import sys
import project


def prepare(job):
    job.mkdir(parents=True,exist_ok=True)
    repo=Path.cwd()
    sys.path.insert(0,str(repo))
    from scripts.build_graph import load_inputs,make_plan
    rev=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    rows=[
        ('person','Bone changes','Growth and repair','NF1 can affect how bones\ngrow, how strong they are,\nand how they heal.','C16671','C16379 C27388 C0589'),
        ('spine','Scoliosis','The spine','Some children with NF1\ndevelop scoliosis, a sideways\ncurve in the spine.','C15643','C15643'),
        ('bowed','Bowed shinbone','The shinbone','In some babies with NF1,\nthe shinbone curves outward\ninstead of growing straight.','C15135','C15135 C19451'),
        ('nonunion','Incomplete healing','After a break','If that bone breaks,\nthe two ends may have\ntrouble healing together.','C0589','C0589 C17612'),
        ('orbits','Eye socket changes','Around the eye','NF1 can also change how\na bone that forms part of\nthe eye socket develops.','C15625','C15625 C17302'),
        ('density','Low bone density','Bone strength','Some people with NF1 have\nless dense bones, which\ncan make them weaker.','C27388','C27388 C2046'),
        ('break','Broken bones','Fractures in children','A Finnish study found that\nchildren with NF1 broke bones\nmore often than those without it.','C0576','C0578')]
    nodes={'nf':['MONDO:0018975','NF1']};links={};shots=[]
    for icon,label,title,copy,edge,support in rows:
        claim=json.loads((repo/'claims/accepted'/(edge+'.json')).read_text())
        triple=claim['semantic_triple']
        assert triple['subject_id']==nodes['nf'][0] and triple['predicate']=='HAS_PHENOTYPE'
        nodes[icon]=[triple['object_id'],label]
        links[icon]=['nf',icon,triple['predicate'],'can include',edge]
        shots.append(dict(title=title,voice=' '.join(copy.split()),copy=copy,link=icon,icon=icon,support=support.split(),extra=support.split()))
    summary='NF1 can affect bone growth, density and healing. Scoliosis is one example. Less commonly, a shinbone may bow in infancy. A break in that bone can be slow to heal or fail to join. A skull bone called the sphenoid helps form the eye socket and can also develop differently. The drawings are simplified illustrations.\n\nClinical context: https://www.ncbi.nlm.nih.gov/books/NBK1109/\n0:18 The connection between bowing and incomplete healing is described in the paper linked to C17612.\n0:36 The Finnish study compared children with NF1 with children without NF1 who had undergone an appendectomy. The difference varied by age; the study did not find an increase in adults aged 17 to 40. Bone density alone does not explain fracture risk.'
    shots[-1]['extra'].append('C0579')
    cut=dict(question='How does NF1 affect bones?',name='Bones',summary=summary,theme='iris',scenes=shots,citation_style='graph-key-pilot')
    cfg=dict(nodes=nodes,links=links,cuts={'short':cut})
    (job/'episode.json').write_text(json.dumps(cfg,indent=2,ensure_ascii=False))
    plan=make_plan(load_inputs(repo))
    assert rev==subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    project.export(plan,rev,job)
    return cfg,json.loads((job/'graph.json').read_text())
