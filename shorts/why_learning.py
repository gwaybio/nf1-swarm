"""One question, with mouse findings kept distinct from human observations."""
import json
from pathlib import Path
import subprocess
import sys
import project


def prepare(job, *, human=False):
    repo=Path.cwd();sys.path.insert(0,str(repo))
    from scripts.build_graph import load_inputs,make_plan
    job.mkdir(parents=True,exist_ok=True)
    def rev():return subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    revision=rev()
    rows=[
        ('family','Different experiences','NF1 can affect memory\nand learning, but not everyone\nin the same way.','C30304','C30304 C13566 C1055'),
        ('nerve','A clue from mice','In mice, changes in the NF1\ngene can alter how brain cells\nsend signals.','C1329','C1329 C1332'),
        ('signal','A chemical messenger','One of those signals is GABA,\na chemical that quiets\nbrain cells.','C1329','C1329 C1347'),
        ('brain','A part of the brain','In one mouse study, cells\nreleased more GABA in a brain\narea involved in memory.','C1329','C1329 C1332'),
        ('watermaze','Remembering a place','Reducing that signal helped\nthe mice remember where\na platform had been.','C1325','C1347'),
        ('memory','What about people?','In teens with NF1, brain scans\nshowed different activity\nduring a memory task.','C30304','C30305 C30304'),
        ('bookmath','What this means','These studies offer clues,\nbut they can’t predict how\nany one child will learn.','C30304','C13566 C30305 C1347')]
    labels={'C30304':('nf','NF1','Memory differences','can involve'),
            'C1329':('mouse','Mouse Nf1 gene','More quieting signals','linked to'),
            'C1325':('mouse','Mouse Nf1 gene','Spatial learning','linked to')}
    if human:
        labels.update({'C0020':('gene','NF1 gene','NF1','linked to'),
                       'C15768':('nf','NF1','Lower GABA ratio','study found')})
        rows=[rows[0],
              ('signal','Signals between cells','One clue is GABA, a chemical\nthat helps quiet activity\nin brain cells.','C0020','C1332 C1347'),
              ('nerve','Human cells in the lab','In a lab study, human nerve\ncells with NF1 gene changes\nhad higher GABA levels.','C0020','C10128'),
              ('brain','A different measurement','In children with NF1, one study\nfound lower relative GABA levels\nin part of the brain.','C15768','C15768'),
              ('family','A study of 29 teens','Another team studied GABA\nand working memory in teens\nwith NF1.','C30304','C22670'),
              ('memory','Working memory','Working memory helps us\nkeep information in mind\nwhile we use it.','C30304','C22670 C30304'),
              ('brain','Response time','Teens with higher GABA levels\nin one brain region tended to\nrespond faster on memory tasks.','C30304','C22670 C22672'),
              ('memory','Speed and accuracy','The researchers found no clear\nlink between GABA levels and\nhow often teens got it right.','C30304','C22670'),
              ('bookmath','What this means',rows[-1][2],'C30304','C22670 C13566')]
    nodes={};links={};shots=[]
    for icon,title,copy,cid,refs in rows:
        t=json.loads((repo/f'claims/accepted/{cid}.json').read_text())['semantic_triple']
        left,name,obj,verb=labels[cid]
        nodes[left]=[t['subject_id'],name];nodes[cid]=[t['object_id'],obj]
        links[cid]=[left,cid,t['predicate'],verb,cid]
        s=dict(title=title,copy=copy,voice=' '.join(copy.split()),icon=icon,link=cid,extra=[x for x in refs.split() if x!=cid],support=refs.split())
        if not human and icon in ('signal','brain'):s['reference']='Cui et al. (2008)'
        shots.append(s)
    summary=('NF1 can affect memory and learning differently from person to person. Why? One clue comes from a mouse study of signals between brain cells.\n\n'
             '0:06 In a mouse model of NF1, researchers found increased release of GABA, a chemical messenger that quiets brain cell activity, in the hippocampus, a brain region involved in memory. Reducing the effect of this signal improved performance on a task involving the location of a hidden platform. These were experiments in mice, not a treatment study in children. https://pubmed.ncbi.nlm.nih.gov/18984165/\n'
             '0:30 A separate imaging study compared adolescents with and without NF1 during a working memory task. Differences in brain activity between groups do not establish that the same chemical mechanism explains learning in people.\n'
             '0:36 Individual experiences vary. In a study of children with NF1, reading and calculation skills did not always follow the same pattern.')
    if human:
        summary=('GABA is one clue to how brain cells communicate in NF1. Studies of working memory distinguish response speed from accuracy. They do not establish a cause of learning differences in any individual.\n\n'
                 '0:06 Mouse studies provide background on inhibitory signals.\n'
                 '0:12 Human nerve cells grown in the lab with seven different NF1 gene changes had higher GABA levels than genetically matched control cells.\n'
                 '0:18 A separate study compared 13 children and adolescents with NF1 and 13 matched controls. The NF1 group had a lower ratio of the GABA signal to a reference signal (GABA+/total creatine) in the medial frontal cortex. This brain scan measures something different from the cell study.\n'
                 '0:24 In 29 adolescents with NF1, higher baseline GABA+ in the left dorsolateral prefrontal cortex was associated with faster responses on verbal and visual-spatial working memory tasks. Researchers found no significant association with accuracy. They did not see the same association with response time in the occipital cortex.')
    cut=dict(question='Why can NF1 affect learning?',name='Memory and learning',summary=summary,theme='iris',scenes=shots,citation_style='graph-key-pilot')
    cfg=dict(nodes=nodes,links=links,cuts={'short':cut})
    (job/'episode.json').write_text(json.dumps(cfg,indent=2,ensure_ascii=False))
    plan=make_plan(load_inputs(repo));assert rev()==revision
    project.export(plan,revision,job)
    return cfg,json.loads((job/'graph.json').read_text())
