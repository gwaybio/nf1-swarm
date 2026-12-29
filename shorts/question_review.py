"""Local question-first editions, based on the exact reviewed answers."""
import json,sys,subprocess as sp
from pathlib import Path
from types import SimpleNamespace
import cv2 as cv
import numpy as np
import oracle,render,narration,description,private_upload,intro_mix,intro_series
root=Path(__file__).resolve().parent
base=root/'Copy-Review'
k=sys.argv[1];old=base/'Whole-sentence'/k;job=base/'Flight'/k
playlist=k.startswith(('G','C'))
if playlist:
    from playlist_review import prepare
    job,cfg,g=prepare(k,sys.argv[2])
else:
    cfg=json.loads((old/'episode.json').read_text());g=json.loads((old/'graph.json').read_text())
cut=cfg['cuts']['short'];shots=cut['scenes']
if k=='10' and '--definition' in sys.argv:
    old=base/'Second-hit'/k;job=base/'Definition'/k
    cfg=json.loads((old/'episode.json').read_text());g=json.loads((old/'graph.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    copy='Haploinsufficiency means\none working copy can’t make\nenough of that protein.'
    shots[2].update(title='When one copy isn’t enough',copy=copy,voice=' '.join(copy.split()))
    shots[4]['title']='Growth signals'
elif k=='12' and '--trial' in sys.argv:
    old=base/'Flight'/k;job=base/'Trial'/k
    cfg=json.loads((old/'episode.json').read_text());g=json.loads((old/'graph.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    import project
    sys.path.insert(0,str(Path.cwd()))
    from scripts.build_graph import load_inputs,make_plan
    cfg['nodes']['pn'][1]='Plexiform neurofibroma'
    rows=[('A medicine for NF1','nerve','Researchers tested selumetinib\nfor growths along nerves called\nplexiform neurofibromas.','C0009 C17668'),
          ('Who took part?','person','Fifty children with NF1 had\nsymptoms from these growths.','C0009'),
          ('Why study a medicine?','nerve','Surgeons couldn’t safely\nremove the entire growth\nin these children.','C0009 C32841'),
          ('What scans showed','cell','In thirty-four children, tumor\nvolume shrank by at least\ntwenty percent.','C0009'),
          ('Side effects','pulse',shots[3]['copy'],'C0018'),
          ('Beyond the scans','person','Among twenty-nine children\nwho reported on pain, average\ntumor pain fell over a year.','C0013')]
    shots=cut['scenes']=[dict(title=t,icon=i,link='trial',copy=s,voice=' '.join(s.split()),support=ids.split(),extra=[a for a in ids.split() if a!='C0009']) for t,i,s,ids in rows]
    cut['summary']='In a trial of selumetinib, 50 children with NF1 had symptomatic plexiform neurofibromas that could not be completely removed safely. Inoperable does not mean that no surgery was possible.\n\n0:18 Repeat MRI scans confirmed a decrease of at least 20% in the volume of the measured tumor in 34 of 50 children.\n0:24 Fourteen children needed lower doses because of side effects.\n0:30 Among 29 children with evaluable pain scores, average tumor pain fell by 2.14 points on a 0-to-10 scale after 12 months. These are group results, not a prediction for any individual.'
    job.mkdir(parents=True,exist_ok=True)
    (job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
    revision=sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    plan=make_plan(load_inputs(Path.cwd()))
    assert revision==sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    project.export(plan,revision,job)
    g=json.loads((job/'graph.json').read_text())
elif k=='03B' and '--individual' in sys.argv:
    old=base/'Vascular'/k;job=base/'Individual'/k
    cfg=json.loads((old/'episode.json').read_text());g=json.loads((old/'graph.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    copy='Everyone experiences NF1\ndifferently. It can affect\nmany parts of the body.'
    shots[2].update(title='From person to person',copy=copy,voice=' '.join(copy.split()))
    for field in ('support','extra'):shots[2][field].append('C29180')
    cut['summary']='Everyone experiences NF1 differently. '+cut['summary']
    shots[-1]['title']='Even in identical twins'
    job.mkdir(parents=True,exist_ok=True)
elif k=='11' and '--surgery' in sys.argv:
    old=base/'Flight'/k;job=base/'Surgery'/k
    cfg=json.loads((old/'episode.json').read_text());g=json.loads((old/'graph.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    copy='All twenty had surgery for\ngrowths that were causing\nsymptoms.'
    shots.insert(3,dict(title='Who was in the study?',icon='family',link='pn',copy=copy,voice=' '.join(copy.split()),extra=['C24557']))
    for shot in shots:shot['support']=shot['extra'][:]
    cut['summary']='Surgery can sometimes remove a plexiform neurofibroma completely. A Brazilian study reviewed detailed surgical records for 20 people with NF1 who had surgery for symptomatic, operable plexiform neurofibromas. Surgeons removed the entire growth in 13 of those cases. This result describes that group, not the chance of complete removal for any one person.'
elif k=='10' and '--second-hit' in sys.argv:
    import project
    sys.path.insert(0,str(Path.cwd()))
    from scripts.build_graph import load_inputs,make_plan
    old=base/'Copies'/k;job=base/'Second-hit'/k
    job.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((old/'episode.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    cfg['nodes']['skin_growth']=['UMLS:C0346057','Skin neurofibroma']
    cfg['links']['skin_growth']=['gene','skin_growth','GENE_ASSOCIATED_WITH_CONDITION','linked to','C10329']
    for title,icon,copy in [
        ('A second change','dna','Sometimes the remaining NF1\ncopy stops working in a cell\nthat supports a nerve.'),
        ('When both copies stop working','nerve','That can lead to a benign\ngrowth in the skin called\na neurofibroma.')]:
        shots.append(dict(title=title,icon=icon,copy=copy,voice=' '.join(copy.split()),link='skin_growth',support=['C10329','C14212'],extra=['C14212']))
    cut['summary']+='\n\n0:30 A second change can disable the remaining working NF1 copy in a Schwann cell, a cell that supports a nerve. Losing both copies can contribute to a cutaneous neurofibroma, a noncancerous growth in the skin. This is different from haploinsufficiency, where one copy still works.'
    (job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
    revision=sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    plan=make_plan(load_inputs(Path.cwd()))
    assert revision==sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    project.export(plan,revision,job)
    g=json.loads((job/'graph.json').read_text())
elif k=='10' and '--copies' in sys.argv:
    job=base/'Copies'/k
    shots[0]['title']='Two copies of the gene'
    shots[1]['title']='Making a protein'
elif k=='03B' and '--vascular' in sys.argv:
    import project
    sys.path.insert(0,str(Path.cwd()))
    from scripts.build_graph import load_inputs,make_plan
    job=base/'Vascular'/k
    job.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((base/'Flight'/k/'episode.json').read_text())
    cut=cfg['cuts']['short'];shots=cut['scenes']
    cut['question']=cut['name']='How can NF1 affect the body?'
    for s in shots[:2]:s.pop('reference',None)
    for field in ('extra','support'):shots[1][field].append('C14212')
    cfg['nodes']['renal']=['HP:0001920','Kidney artery narrowing']
    cfg['links']['vascular']=['nf','renal','HAS_PHENOTYPE','can involve','C29468']
    shots[3:5]=[]
    for i,(title,icon,link,copy,ids) in enumerate([
        ('Bones and the spine','spine','bone','Bone changes can include\nscoliosis, a sideways curve\nof the spine.','C15643 C15135'),
        ('Blood vessels','artery','vascular','In some children with NF1,\nan artery carrying blood\nto a kidney can narrow.','C29468 C32624'),
        ('Learning','brain','learn','NF1 can also affect learning\nin different ways from\none child to another.','C13566 C16057')],3):
        shots.insert(i,dict(title=title,icon=icon,link=link,copy=copy,voice=' '.join(copy.split()),support=ids.split(),extra=ids.split()))
    cut['summary']=('NF1 can affect many parts of the body. Skin neurofibromas are noncancerous.\n'
                    '0:18 Bone changes can include scoliosis or a bowed shinbone.\n'
                    '0:24 Some children with NF1 develop narrowing of an artery supplying a kidney. This can raise blood pressure. The study of children with narrowed arteries does not tell us how often this happens across everyone with NF1.\n'
                    '0:30 The effects on learning can vary from child to child.\n'
                    '0:36 The Finnish study estimated cancer risk by age 85, not an individual prognosis or the risk of a skin growth becoming cancer.')
    (job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
    revision=sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    plan=make_plan(load_inputs(Path.cwd()))
    assert revision==sp.check_output(['git','rev-parse','HEAD'],text=True).strip()
    project.export(plan,revision,job)
    g=json.loads((job/'graph.json').read_text())
elif k=='07' and '--gaba' in sys.argv:
    from why_learning import prepare
    job=base/'GABA'/k
    cfg,g=prepare(job,human=True)
    cut=cfg['cuts']['short'];shots=cut['scenes']
elif k=='07' and '--why' in sys.argv:
    from why_learning import prepare
    job=base/'Why-learning'/k
    cfg,g=prepare(job)
    cut=cfg['cuts']['short'];shots=cut['scenes']
elif k=='07' and '--learning' in sys.argv:
    from learning_review import prepare
    job=base/'Learning'/k
    cfg,g=prepare(job)
    cut=cfg['cuts']['short'];shots=cut['scenes']
elif k=='06' and '--bones' in sys.argv:
    from bones import prepare
    job=base/'Bones'/k
    cfg,g=prepare(job)
    cut=cfg['cuts']['short'];shots=cut['scenes']
elif k in ('05','06'):
    for cid in (['C0019','C0021'] if k=='05' else ['C27029','C30001']):
        c=json.loads(sp.check_output(['git','show',g['revision']+':claims/accepted/'+cid+'.json']))
        assert c['claim_id']==cid and c['status']=='accepted'
        g['evidence'][cid]=dict(pmid=c['source_pmid'].split(':')[-1],year=c['source_year'],title=c['source_title'],claim=c['claim_text'],links=[[n['edge_type'],n['identifier']] for n in c['related_nodes']])
if k=='05':
    cut['summary']='Lisch nodules are harmless bumps on the iris. The nodules themselves do not impair vision. Other eye conditions associated with NF1 can affect vision. Two or more Lisch nodules seen by slit lamp count as one diagnostic criterion, not a diagnosis on their own.\n\n0:00 Appearance and vision: https://pmc.ncbi.nlm.nih.gov/articles/PMC8979375/\n0:06 Clinical significance and age: https://www.ncbi.nlm.nih.gov/books/NBK1109/\n0:18 Examination and diagnosis: https://pmc.ncbi.nlm.nih.gov/articles/PMC8354850/#Tab1'
    rows=[('Inside the eye','Lisch nodules are tiny bumps\non the iris, the colored part\nof the eye.','C1073','GeneReviews'),
          ('Do they affect vision?','The nodules themselves\nare harmless. They don’t\naffect vision.','C1073','Bumps on the iris!'),
          ('Changes with age','In children with NF1,\nLisch nodules become more\ncommon with age.','C15615 C1073','GeneReviews'),
          ('A closer look','Eye doctors can see them\nwith a special microscope\ncalled a slit lamp.','C0019',None),
          ('Why they matter','Finding two or more nodules\ncounts as one of the criteria\nfor diagnosing NF1.','C0019 C0021',None)]
    for s,(title,copy,ids,ref) in zip(shots,rows,strict=True):
        s.update(title=title,copy=copy,voice=' '.join(copy.split()),icon='eye',support=ids.split(),extra=ids.split(),reference=ref)
if k=='06' and '--bones' not in sys.argv:
    job=base/'Spine-v2'/k
    cut['summary']='Scoliosis is a sideways curve of the spine. Some curves stay mild. In NF1, changes in the shape of the spinal bones can sometimes lead to a rapidly worsening curve. Some people report pain related to scoliosis.\n\n0:00 Definition: https://www.srs.org/Patients/Conditions/Scoliosis\n0:06 General population: Wang et al. (2025) estimated 1.65% worldwide (95% CI 1.38–1.94%) in children and adolescents, rounded to about 2 in 100. https://pubmed.ncbi.nlm.nih.gov/41152848/\n0:12 NF1: 33 of 279 children (11.8%) in a retrospective study at Ste-Justine Hospital in Montreal. These studies differ in age mix, setting and assessment. They are not a direct comparison or an estimate of relative risk.\n0:18 GeneReviews describes rapid progression in some children with changes in the spinal bones. C30001 is a separate study of children with early-onset curves treated with braces. https://www.ncbi.nlm.nih.gov/books/NBK1109/\n0:24 Pain was reported in a separate NF1 survey.\n0:30 Surgery was needed by 10 of the 33 children with scoliosis in the Montreal study, not 10 of every 33 children with NF1.'
    rows=[('A sideways curve','In children with NF1, the spine\ncan curve sideways. That’s\ncalled scoliosis.','spine','C15643','Scoliosis Research Society'),
          ('General population','Worldwide, about 2 in 100\nchildren and teens\nhave scoliosis.','family','C15643','Wang et al. (2025)'),
          ('Children with NF1','At one Canadian hospital,\nabout 12 in 100 children\nwith NF1 had scoliosis.','family','C15643',None),
          ('How fast can it change?','Some curves stay mild.\nOthers can get sharper\nin just a few months.','spine','C30001','GeneReviews'),
          ('What it can feel like','Some people with NF1\nreport pain related\nto scoliosis.','person','C27029',None),
          ('Canadian NF1 study','Of 33 children with scoliosis,\n10 needed surgery.\nMost did not.','spine','C15643',None)]
    shots=cut['scenes']=[dict(title=title,copy=copy,voice=' '.join(copy.split()),icon=icon,link='bone',extra=ids.split(),support=ids.split(),reference=ref) for title,copy,icon,ids,ref in rows]
    shots[1]['per_hundred']=2
    shots[2]['per_hundred']=12
if k in ('04','11'):cut['question_seconds']=4
lines=narration.question_first(cut);lead=cut['question_seconds']
assert lines[1:]==[s['voice'] for s in shots]
render.HERE=job;render.cfg=cfg;render.graph=g;cv.setNumThreads(1);render.prepare('short');out=render.dest
seconds=render.total
original='' if playlist else (old/'out/short/description.txt').read_text()
desc=description.compose(cfg,g,cut) if playlist or k in ('05','06') or '--learning' in sys.argv or '--why' in sys.argv or '--gaba' in sys.argv or job.parent.name in ('Vascular','Individual','Second-hit','Surgery','Definition','Trial') else description.shift_times(original,lead)
if playlist:
    (out/'sources.txt').write_text(desc)
    (job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
meta=private_upload.metadata(cut['question'],desc)
(out/'description.txt').write_text(desc);(out/'metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2));(out/'transcript.txt').write_text('\n\n'.join(lines))
frames=[cv.imdecode(np.frombuffer(render.draw(t),np.uint8),1) for t in [90]+[lead*30+i*180+110 for i in range(len(shots))]]
assert cv.imwrite(str(out/'preview.jpg'),np.hstack([cv.resize(f,(270,480),interpolation=cv.INTER_AREA) for f in frames]))
if '--storyboard-only' in sys.argv:sys.exit()
clips=narration.speak(lines,cache_only='--cache-only' in sys.argv);pcm=narration.prepare_voice(out,lines,clips,shots,lead)
(job/'episode.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2));(job/'graph.json').write_text(json.dumps(g,ensure_ascii=False))
assert (out/'captions.srt').read_text().splitlines()[2::4]==lines
print(k,seconds,lines[0],flush=True)
if '--video' not in sys.argv:sys.exit()
render.encode(out/'silent.mp4',SimpleNamespace(jobs=6));final=out/f'Episode-{k}.mp4'
narration.mix(out,lines,clips,pcm)
if playlist:track,offset=intro_mix.choose(k).stem,8
else:_,track,offset=intro_series.SERIES[{'03B':'07','03A':'03'}.get(k,k)]
if k=='04':
    src=base/'Question-first'/k/'out/short'/final.name
    sp.run(['ffmpeg','-y','-v','error','-i',out/'silent.mp4','-i',src,'-map','0:v','-map','1:a','-c','copy','-movflags','+faststart',final],check=True)
    oracle.verify(final,True,seconds)
    def digest(p):return sp.check_output(['ffmpeg','-v','error','-i',p,'-map','0:a','-c','copy','-f','hash','-'])
    assert digest(src)==digest(final) and (src.parent/'captions.srt').read_bytes()==(out/'captions.srt').read_bytes()
else:
    intro_mix.mix_track(out,out,intro_mix.choose(k,track+'.mp3'),offset,oracle.verify,str(job.relative_to(root)),seconds).replace(final)
v=np.frombuffer(sp.check_output(['ffmpeg','-v','error','-i',final,'-ac','1','-ar','48000','-f','s16le','-']),'<i2');p=np.frombuffer(pcm,'<i2')
bounds=[0]+[48000*(lead+i*6) for i in range(len(shots)+1)]
cc=[np.corrcoef(v[a:b],p[a:b])[0,1] for a,b in zip(bounds,bounds[1:])];assert min(cc)>.8
cap=cv.VideoCapture(str(final))
for i,s in enumerate(shots):
    rows=s['copy'].splitlines();vals=[]
    for dt in (-.13,.10):
        cap.set(1,round((lead+6*i+s['speech_start']+dt)*30));ok,img=cap.read();assert ok
        centers=[round(1358+(j-(len(rows)-1)/2)*67) for j in range(len(rows))]
        vals.append([int((img[y-24:y+24,90:920].min(2)>170).sum()) for y in centers])
    assert all(b>a+100 for a,b in zip(*vals)),(i,vals)
import cover
cover.extract(final)
print(k,'verified',len(lines),'cues, opening audio correlation',cc[0])
