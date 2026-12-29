from retro01 import *

def layer1(k,p):
 r,o,c,g,t,d,h=inputs(k);shots=t['scenes'];rev=g['revision'];q=t['question'];lead=t['question_seconds'];blocks={};records={};checks={};order=[];diffs={};quotes=[]
 def flag(name,item):blocks.setdefault(name,[]).append(item)
 def check(name,b):
  checks[name]=bool(b)
  if not b:flag(name,'failed')
 try:v.inspect(r)
 except Exception as ex:first=f'{type(ex).__name__}: {ex}'
 else:raise ValueError('unexpected strict pass')
 check('pin',bool(re.fullmatch('[0-9a-f]{40}',rev)) and v.git('rev-parse','--verify',rev+'^{commit}').strip()==rev)
 check('layout',shots and q.endswith('?') and type(lead) is int and lead>0 and t.get('question_header',True) and t.get('citation_style','graph-key-pilot')=='graph-key-pilot' and not c.get('assertions'))
 for x,a in g['evidence'].items():
  b=records[x]=v.record(rev,x);e=v.exported(b)
  for f,z in e.items():
   if a.get(f)!=z:
    if f=='links' and sorted(a[f])==sorted(z):order.append(x)
    else:diffs.setdefault(x,[]).append(f)
  for f in ['quote','source_quote']:
   if f in a:
    quotes.append(x)
    if a[f]!=b['source_quote']:diffs.setdefault(x,[]).append(f)
 if order:blocks['export.links order only']=order
 if diffs:blocks['export content']=diffs
 checks['accepted records']=set(p['citations'])<=records.keys() and all(all(records[x][f]==z for f,z in obj.items()) for x,obj in p['citations'].items());require(checks['accepted records'],'pin/packet')
 lines=[q];edges=[]
 for i,s in enumerate(shots,1):
  link=s['link'];a,b,pred,verb,x=c['links'][link];refs=s.get('support');extra=s.get('extra',[])
  if refs is None:flag('no explicit support',i)
  elif not(isinstance(refs,list) and refs and len(set(refs))==len(refs) and sorted(extra)==sorted(set(refs)-{x})):flag('support vs extra',i)
  custom=[f for f in ['assertions','source','review_pmid','reference','source_label'] if s.get(f)]
  if s.get('per_hundred') is not None or s['icon']=='half':custom.append('visual')
  if custom:flag('custom evidence or visual',str(i)+':'+','.join(custom))
  if [c['nodes'][a][0],pred,c['nodes'][b][0],x]!=g['featured'][link] or g['featured'][link]!=v.edge(records[x]):flag('edge',i)
  else:edges.append(i)
  if v.norm(s['copy'])!=s['voice'] or len(s['copy'].splitlines())>3:flag('copy vs voice/lines',i)
  lines.append(s['voice'])
 check('transcript',(o/'transcript.txt').read_text()=='\n\n'.join(lines)+'\n');checks['transcript without terminal LF']=(o/'transcript.txt').read_text()=='\n\n'.join(lines)
 try:v.check_srt((o/'captions.srt').read_text(),lines,lead,shots);checks['SRT']=True
 except Exception as ex:flag('SRT',str(ex));checks['SRT']=False
 composed=v.description.compose(c,g,t);check('description exact',d==composed);checks['description suffix including evidence']=d.endswith(composed)
 snippet=get(o/'metadata.json')['snippet'];check('metadata title',snippet['title']==q);check('metadata description',snippet['description']==d)
 summary=t.get('summary') or ' '.join(lines[1:]);check('summary position',d.startswith(summary+'\n\n'+v.description.ABOUT));check('summary reference policy',not re.search(r'https?://|\b(?:PMID|C\d+)',summary))
 if not (o/'short.mp4').is_file():flag('missing short.mp4','used Episode-'+k+'.mp4 for sampling')
 nums={}
 for u,unit in p['units'].items():
  require(unit['text'].strip() and unit['allowed_support'],u)
  gap=v.numbers(unit['text'])-v.numbers(' '.join(records[x]['source_quote'] for x in unit['allowed_support']))
  if gap:nums[u]=sorted(gap)
 if nums:blocks['unmatched tokens (diagnostic units)']=nums
 strict_nums={};matches_summary=[]
 for i,text in enumerate(re.split(r'(?<=[.!?])\s+|\n+',summary.strip()),1):
  gap=v.numbers(text)-v.numbers(' '.join(records[x]['source_quote'] for x in p['units']['question']['allowed_support']))
  if gap:strict_nums[str(i)]=sorted(gap)
 if strict_nums:blocks['strict summary split tokens (fallback pool if support absent)']=strict_nums
 f=get(base/k/'frames.json');require(h==f['inputs'] and len(f['frames'])==len(shots)+1,'video binding');check('timing',f['timing'])
 for i,row in enumerate(f['frames']):
  require(row['scene']==i and row['frame']==round(30*(lead+6*(i-1)+3.5 if i else lead/2)) and set(row['scores'])==({'question','heading','diagram','edge ID','caption','citation'} if i else {'question'}) and row['failed']==[l for l,n in row['scores'].items() if n>=36],'frame coverage')
  if row['failed']:flag('video regions',str(i)+':'+','.join(row['failed']))
 return dict(first=first,blockers=blocks,checks=checks,matched_edges=edges,exported_quotes=quotes,accepted={x:dict(pmid=b['source_pmid'],year=b['source_year'],quote=b['source_quote']) for x,b in records.items()},external_urls=re.findall(r'https?://\S+',d.partition(v.description.ABOUT)[0]),video=w.digest(f),inputs=h)
if __name__=='__main__':
 for k in keys:
  s=get(base/k/'review.json');p=s['packet'];replay(k,s['binding'],p);a=layer1(k,p);print(k,a['checks'],list(a['blockers']))
