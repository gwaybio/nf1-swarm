"""Local NF1 Oracle review editions. No network except requested narration."""
import json
from graph_cache import snapshot
from pathlib import Path
import re
import subprocess as sp

import textwrap

import project

ROOT=Path(__file__).resolve().parent/'Playlists'
EDGES={
    'C0009':('Selumetinib','can shrink','Plexiform neurofibroma'),
    'C0541':('NF1 gene','linked to','NF1'),
    'C18182':('NF1 change','found in','Mosaic NF1'),
    'C8056':('NF1 gene','linked to','Mosaic NF1'),
    'C22348':('NF1 gene','linked to','NF1'),
    'C15643':('NF1','can include','Scoliosis'),
    'C29177':('NF1 gene','linked to','NF1'),
    'C0020':('NF1 gene','linked to','NF1'),
    'C15613':('NF1','can include','Café-au-lait spots'),
    'C15124':('NF1','can include','Neurofibromas'),
    'C10329':('NF1 gene','linked to','Skin neurofibroma'),
    'C14199':('NF1 gene','linked to','Skin neurofibroma'),
    'C9246':('NF1 gene','linked to','Plexiform tumor'),
    'C0001':('NF1 gene','encodes','Neurofibromin'),
    'C5711':('Neurofibromin','slows','Ras signaling'),
    **{i:('NF1 gene','linked to','Café-au-lait spot') for i in ['C33538','C33539','C2834']},
}


def prepare(code,version):
    if not re.fullmatch('[GC](0[1-9]|10)',code) or not re.fullmatch('v[1-9][0-9]*',version):
        raise ValueError('Use an episode ID and version, e.g. G01 v1')
    job=ROOT/code/version
    spec=json.loads((job/'script.json').read_text())
    if (job/'out/short'/f'Episode-{code}.mp4').exists():
        raise ValueError('Keep earlier cuts. Copy script.json into a new version directory.')
    nodes={};links={};shots=[]
    for item in spec['scenes']:
        cid=item['diagram'];label,verb,obj=EDGES[cid]
        text=' '.join(item['text'].split())
        copy=next(textwrap.fill(text,w,break_long_words=False,break_on_hyphens=False) for w in range(25,39) if len(textwrap.wrap(text,w,break_long_words=False,break_on_hyphens=False))<=3)
        refs=item['claims'];assert refs and all(re.fullmatch('C[0-9]+',i) for i in refs)
        shots.append(dict(title=item['heading'],icon=item['icon'],copy=copy,voice=text,link=cid,support=refs,extra=[i for i in refs if i!=cid]))
        if 'structure' in item:
            shots[-1].update(structure=item['structure'],show_site=item.get('show_site',False))
        if 'reference' in item:
            shots[-1]['reference']=item['reference']
            if item.get('history_only'):
                shots[-1]['support']=[]
    cut=dict(name=code,question=spec['question'],question_seconds=spec['lead'],theme=spec['theme'],citation_style='graph-key-pilot',scenes=shots)
    if 'cover_lines' in spec:cut['cover_lines']=spec['cover_lines']
    codes=sorted({s['structure'] for s in shots if 'structure' in s})
    if codes:
        cut['summary']=' '.join(s['voice'] for s in shots)+'\n\nRotating views of resolved protein backbones, not a recording of molecular motion. Colors distinguish chains. Gold marks the position of R1276 in one chain.\n'+'\n'.join('https://www.rcsb.org/structure/'+code for code in codes)
        if codes==['6V65']:
            cut['summary']=' '.join(s['voice'] for s in shots)+'\n\nMembrane scenes are schematic. Rotating crystal structure: SPRED1 (EVH1 domain), neurofibromin (GAP-related domain) and KRAS with a GTP analog.\nhttps://www.rcsb.org/structure/6V65'
    if 'history_sources' in spec:
        summary=spec.get('summary') or ' '.join(s['voice'] for s in shots)
        cut['summary']=summary+'\n\nHistorical sources (separate from graph claims):\n'+'\n'.join(spec['history_sources'])
    cfg=dict(nodes=nodes,links=links,cuts={'short':cut})
    # Reuse the reviewed snapshot across text-only revisions; refresh for new evidence.
    source=job/'graph.json'
    if not source.exists():source=ROOT/code/'v1/graph.json'
    g=json.loads(source.read_text()) if source.exists() else {}
    ids={i for s in shots for i in [s['link'],*s['support']]}
    fresh=not (ids<=g.get('evidence',{}).keys() and all(s['link'] in g['featured'] for s in shots))
    def head():return sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    revision=head() if fresh else g['revision']
    for cid in dict.fromkeys(s['link'] for s in shots):
        t=json.loads(sp.check_output(['git','show',revision+':claims/accepted/'+cid+'.json']))['semantic_triple']
        label,verb,obj=EDGES[cid];left,right=t['subject_id'],t['object_id']
        nodes[left]=[left,label];nodes[right]=[right,obj];links[cid]=[left,right,t['predicate'],verb,cid]
    (job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
    if fresh:
        project.export(snapshot(revision),revision,job)
        g=json.loads((job/'graph.json').read_text())
    else:
        g['evidence']={i:g['evidence'][i] for i in sorted(ids)}
        (job/'graph.json').write_text(json.dumps(g,ensure_ascii=False))
    return job,cfg,g
