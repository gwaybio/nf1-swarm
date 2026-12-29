"""Read-only retrospective diagnostic, never a validation pass. Run with -B."""
import os,sys,json,hashlib,re,concurrent.futures as cf,traceback
from pathlib import Path
import validate as v,review as w
from validate import require
base=v.STUDIO/'audits/retro-01'
keys='02 03A 03B 04 05 06 07 10 11 12'.split()
prompt=w.PROMPT+'''\nRetrospective diagnostic. External sources (URLs, clinical works, review PMIDs and paper contents beyond quotes) are NOT supplied or verified. Related IDs near external labels are candidate comparisons, NOT credit for an external estimate. Explicitly mark external gaps in reasons. Missing detail, narrower scope, a different study or an unverified source is NOT contradiction: reserve CONTRADICTED for direct opposing evidence on the same proposition. Interpret description timestamps and list indices as formatting. Judge provenance statements against packet roles, not as medical facts. Use concise specific reasons (about 25 words). For question and each description include at least one relevant candidate ID even when support fails. Never use context IDs in claims. Return exactly one review for every key of units, including repeated diagrams.'''
def get(p):return json.loads(p.read_text())
def save(p,obj):
 with p.open('x') as f:json.dump(obj,f,indent=2,ensure_ascii=False)
def inputs(k):
 assert k in keys
 r=v.STUDIO/'Copy-Review'/{'06':'Bones','07':'Learning'}.get(k,'Flight')/k
 o=r/'out/short'; paths=[r/'episode.json',r/'graph.json']+[o/f for f in ['transcript.txt','captions.srt','description.txt','metadata.json',f'Episode-{k}.mp4']]
 hashes={}
 for p in paths:
  with p.open('rb') as f: hashes[str(p.relative_to(r))]=hashlib.file_digest(f,'sha256').hexdigest()
 c,g=map(get,paths[:2]);t=c['cuts']['short'];d=paths[4].read_text()
 return r,o,c,g,t,d,hashes
def prep(k):
 r,o,c,g,t,d,h=inputs(k); rev=g['revision'];require(re.fullmatch('[0-9a-f]{40}',rev) and v.git('rev-parse','--verify',rev+'^{commit}').strip()==rev,'pin')
 shots=t['scenes'];units={}; roles={};pool=set()
 for i,s in enumerate(shots,1):
  a,b,p,verb,cid=c['links'][s['link']];refs=s.get('support') or s.get('extra') or [cid];pool.update(refs)
  roles[str(i)]=dict(basis='support' if s.get('support') else 'extra' if s.get('extra') else 'edge fallback',external=s.get('reference') or s.get('review_pmid') or s.get('source'),extra=s.get('extra',[]),edge=cid)
  for name,text,ids in [('heading',s['title'],refs),('caption',s['copy'],refs),('diagram',f"{c['nodes'][a][1]} → {verb} → {c['nodes'][b][1]}",[cid])]:units[f'{i}.{name}']=dict(text=text,allowed_support=ids)
 pool=sorted(pool);units={'question':dict(text=t['question'],allowed_support=pool),**units}
 pre,sep,tail=d.partition(v.description.ABOUT);require(sep,'channel text');n=0
 for line in pre.splitlines():
  line=re.sub(r'^([1-7])\. ',r'\1) ',line.strip())
  if not line or re.fullmatch(r'(?:(?:\d+:\d+ )?[^.!?]*: )?https?://\S+',line) or re.fullmatch(r'\d+:\d+ https?://\S+',line):continue
  for text in re.split(r'(?<!et al\.)(?<!\b[A-Z]\.)(?<=[.!?])\s+',line):
   if text.startswith('https://'):continue
   n+=1;units[f'description.{n}']=dict(text=re.sub(r'^([1-7])\) ',r'\1. ',text),allowed_support=pool)
 ids=sorted({cid for u in units.values() for cid in u['allowed_support']});claims={x:v.record(rev,x) for x in ids};ctx=w.context(rev,claims)
 fields='claim_text source_quote source_pmid source_year semantic_triple evidence_strength literature_history independence_flags study_design context knowledge_level'.split()
 def brief(cs):return {x:{a:b[a] for a in fields if a in b} for x,b in cs.items()}
 packet=dict(revision=rev,units=units,citations=brief(claims),context=brief(ctx),scene_roles=roles,description_before_boilerplate=pre)
 return dict(inputs=h,review_basis=w.digest([prompt,packet])),packet
def live(k):
 dest=base/k;dest.mkdir(parents=True,exist_ok=True);b,p=prep(k);print(k,len(p['units']),'prepared',flush=True)
 require(os.getenv('ORACLE_SCRIPT_PROVIDER','hermes')=='hermes','provider');os.environ['ORACLE_CODEX_MODEL']='gpt-6.3-astra';os.environ['ORACLE_PROFILE']='graude'
 if (dest/'review.json').exists():return replay(k,b,p)
 for i in range(1,4):
  try:
   result=v.script_agent.ask(prompt,p);w.judge(p['units'],result);require(inputs(k)[-1]==b['inputs'],'changed');save(dest/'review.json',dict(binding=b,packet=p,prompt=prompt,result=result,checksum=w.digest([b,result]),provider='hermes/openai-codex/gpt-6.3-astra'));print(k,'reviewed',flush=True);return
  except Exception as e:
   print(k,i,type(e).__name__,str(e)[:180],flush=True)
   if 'failed' in str(e):raise
 raise ValueError(k)
def replay(k,b,p):
 s=get(base/k/'review.json');require(s['binding']==b and s['packet']==p and s['prompt']==prompt and s['checksum']==w.digest([b,s['result']]),'stale/damaged '+k);w.judge(p['units'],s['result']);return s['result']['reviews']
def run(fn,workers):
 with cf.ThreadPoolExecutor(workers) as ex:
  jobs=[ex.submit(fn,k) for k in keys];bad=[]
  for j in cf.as_completed(jobs):
   try:j.result()
   except Exception:traceback.print_exc();bad.append(keys[jobs.index(j)])
  require(not bad,str(bad))
if __name__=='__main__' and sys.argv[1:]==['live']:run(live,3)
