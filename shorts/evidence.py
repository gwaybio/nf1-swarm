"""Turn supplied interpretations or directly reported findings into an Oracle script."""
import os
from pathlib import Path
import json
import re
import subprocess
import textwrap
from collections import Counter

import script_agent
from performance import measure
from story import norm, REPO, ROOT


def _load_native_assertions(q):
    """Read accepted non-insufficient Assertions directly from REPO/assertions/accepted/."""
    accepted_dir = REPO / 'assertions' / 'accepted'
    if not accepted_dir.is_dir():
        return {}
    q_norm = norm(q)
    q_id = q.strip().upper()
    matches = {}
    for verdict_dir in ('established', 'supported', 'conflicting', 'refuted'):
        folder = accepted_dir / verdict_dir
        if not folder.is_dir():
            continue
        for fp in sorted(folder.glob('A*.json')):
            raw = json.loads(fp.read_text())
            if raw.get('status') != 'accepted' or raw.get('superseded_by'):
                continue
            aid = raw.get('assertion_id', '')
            question = raw.get('question', '')
            if q_norm != norm(question) and q_id != aid.upper():
                continue
            claims = [a['claim_id'] for a in raw.get('argument', []) if a.get('claim_id')]
            rev = (raw.get('derivation') or {}).get('corpus_commit', '')
            item = {
                'id': aid,
                'questions': [question],
                'conclusion': raw.get('statement', ''),
                'scope': raw.get('scope', ''),
                'verdict': raw.get('verdict', verdict_dir),
                'still_open': raw.get('still_open', ''),
                'claims': list(dict.fromkeys(claims)),
                'context': [],
                'status': 'accepted',
                'revision': rev,
            }
            if (aid in matches or not re.fullmatch('[A-Za-z0-9_-]+', aid)
                    or not re.fullmatch('[0-9a-f]{40}', item['revision'])
                    or not item['scope'].strip() or not item['conclusion'].strip()
                    or len(set(item['claims'])) < 2):
                raise ValueError('Invalid or unreviewed Assertion: ' + aid)
            matches[aid] = item
    return matches


def lookup(q, examples=False):
    if examples:
        path = ROOT / 'examples/assertions.json'
    else:
        path = os.getenv('ORACLE_ASSERTIONS')
        if not path:
            return _load_native_assertions(q)
    matches={}
    for item in json.loads(Path(path).read_text()):
        if norm(q) not in {norm(x) for x in item['questions']}:continue
        key=item['id']
        if (key in matches or not re.fullmatch('[A-Za-z0-9_-]+',key)
                or item['status']!=('provisional' if examples else 'accepted')
                or not re.fullmatch('[0-9a-f]{40}',item['revision'])
                or not item['scope'].strip() or not item['conclusion'].strip()
                or len(set(item['claims']))<2):raise ValueError('Invalid or unreviewed Assertion: '+key)
        matches[key]=item
    if examples and not matches:raise ValueError('No matching provisional example.')
    return matches


def show(rev, path):
    return subprocess.check_output(['git','-C',REPO,'show',rev+':'+path],text=True)


def retrieve(plan, rev, terms, assertions):
    # Choose diverse publications before adding more observations from each one.
    edges = {}
    conflicts = {(e['subject'],e['predicate'],e['object']) for e in plan['edges'] if e['polarity']!='positive'}
    for e in plan['edges']:
        a,p,b = e['subject'],e['predicate'],e['object']
        if (a,p,b) not in conflicts:
            for cid in e['claim_ids']:
                edges[cid] = [a,p,b]
    required=set()
    for item in assertions.values():
        for cid in item['claims']+item.get('context',[]):
            if not re.fullmatch('C[0-9]+',cid):raise ValueError('Invalid evidence ID')
            path='claims/accepted/'+cid+'.json'
            if item['revision']!=rev and show(item['revision'],path)!=show(rev,path):
                raise ValueError('Assertion evidence changed: '+cid)
            required.add(cid)
    ranked=[]
    for c in plan['claims']:
        cid, pm = c['claim_id'], c['pmid']
        if not str(pm).isdigit():continue
        text = c['props']['claim_text'].lower()
        edge = ' '.join(plan['names'].get(k,k) for k in edges.get(cid,[])).lower()
        score = sum(t in text or t in edge for t in terms)
        if required:score=int(cid in required)
        if score:ranked.append((-score,cid,pm))
    counts=Counter(); records={}; diagrams={}
    for _,cid,pm in sorted(ranked):
        if not required and counts[pm]>=4:continue
        if not required and len(records)>=48 and (len(diagrams)>=8 or cid not in edges):continue
        raw=json.loads(show(rev,'claims/accepted/'+cid+'.json'))
        records[cid]={k:raw.get(k) for k in ('claim_text','source_pmid','source_quote','source_year','notes','evidence_strength','contradicted_by')}
        if cid in edges:
            diagrams[cid]=[plan['names'].get(k,k) for k in edges[cid]]
        counts[pm]+=1
        if not required and len(records)>=56:break
    if required-records.keys():raise ValueError('Missing accepted evidence for Assertion')
    # A finding without a triple can use the gene–condition link as context,
    # rather than illustrating it with an unrelated phenotype from the search.
    if records and not required and edges.get('C0020')==['NCBIGene:4763','GENE_ASSOCIATED_WITH_CONDITION','MONDO:0018975']:
        raw=json.loads(show(rev,'claims/accepted/C0020.json'))
        if raw.get('status')=='accepted' and not raw.get('contradicted_by'):
            records['C0020']={k:raw.get(k) for k in ('claim_text','source_pmid','source_quote','source_year','notes','evidence_strength','contradicted_by')}
            diagrams['C0020']=['NF1 gene','GENE_ASSOCIATED_WITH_CONDITION','NF1']
    return records,diagrams,edges



def packet_for(stage, packet, plan, *, full=False):
    if full:
        return packet
    # Discovery needs breadth. Later roles need verbatim evidence for selected IDs.
    records=packet['claims']
    ids=set(re.findall(r'\bC[0-9]+\b',json.dumps({k:v for k,v in packet.items() if k not in ('claims','diagrams')})))
    if stage=='review':
        ids.update(i for i,r in records.items() if r.get('contradicted_by'))
        # Follow explicit literature conflicts, including papers outside the search.
        pubs={c['claim_id']:c['pmid'] for c in plan['claims']}
        links={c['claim_id']:{str(p).removeprefix('PMID:') for p in c['props'].get('contradicted_by') or []}
               for c in plan['claims'] if c['props'].get('contradicted_by')}
        cited={pubs[i] for i in ids if i in pubs}
        related={p for i in ids for p in links.get(i,())}
        conflicts={i for i,pm in pubs.items() if pm in related or (i in links and links[i]&cited)}
        ids.update(conflicts)
        records=dict(records)
        for i in sorted(conflicts-records.keys()):
            raw=json.loads(show(packet['revision'],'claims/accepted/'+i+'.json'))
            records[i]={k:raw.get(k) for k in ('claim_text','source_pmid','source_quote','source_year','notes','evidence_strength','literature_history')}
        for i in ids&links.keys()&records.keys():
            records[i]=dict(records[i],contradicted_by=sorted(links[i]))
    if stage in ('review','editor_search'):
        return dict(packet,claims={i:r for i,r in records.items() if i in ids},
                    diagrams={i:d for i,d in packet['diagrams'].items() if i in ids})
    compact={i:r if i in ids or r.get('contradicted_by') else
             {k:v for k,v in r.items() if k not in ('notes','source_quote') and v is not None}
             for i,r in records.items()}
    return dict(packet,claims=compact)


def editorial_pass(plan, packet, instructions, save, gap, ask):
    """One independent critique, before the writer revises and the fact check runs."""
    first=ask('writer',instructions+FORMAT,packet)
    save('original.json',first)
    if first.get('stop'):gap(first['stop'])
    brief=dict(packet,draft=first)
    # A scoped Assertion must not silently acquire new supporting records.
    if not packet['assertions']:
        search=ask('editor_search','As a science editor, identify missing angles and competing evidence. Return only {"terms":[...]} with up to six short literal search substrings for accepted claims. Avoid generic NF1.',brief)
        terms=sorted({t.strip().lower() for t in search['terms'][:6] if 3<=len(t.strip())<=60})
        save('editor-search.json',terms)
        if terms:
            with measure('editor_retrieval') as stats:
                records,diagrams,_=retrieve(plan,packet['revision'],terms,{})
                stats.update(retrieved=len(records),new=len(records.keys()-packet['claims'].keys()))
            packet['claims'].update(records)
            packet['diagrams'].update(diagrams)
            save('editor-evidence.json',dict(claims=records,diagrams=diagrams))
    feedback=ask('editor',instructions+EDIT,brief)
    save('editor-feedback.json',feedback)
    if feedback.get('decision')=='stop':gap(feedback.get('reason','Unresolved editorial evidence gap'))
    if feedback.get('decision') not in ('keep','revise'):
        raise ValueError('Editor returned no decision; no render.')
    if feedback['decision']=='keep' and not has_takeaway(feedback,[s['sentence'] for s in first['scenes']]):
        feedback.update(decision='revise',reason='Make the evidence-backed consequence explicit in the ending. '+str(feedback.get('reason','')))
        save('editor-feedback.json',feedback)
    packet.update(previous_draft=first,editor_feedback=feedback)
    return first if feedback['decision']=='keep' else None


def has_takeaway(review,lines):
    quote=review.get('takeaway_quote')
    return (isinstance(quote,str) and bool(quote.strip()) and
            ' '.join(quote.split()) in [' '.join(line.split()) for line in lines[-2:]] and
            review.get('explains_why') is True)


def derive(q,plan,rev,dest,assertions,*,full=False,search_terms=None):
    def save(name,obj):
        (dest/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
    def ask(stage,prompt,data):
        payload=packet_for(stage,data,plan,full=full)
        name={'writer':'initial-input','editor_search':'editor-search-input',
              'editor':'editor-input','revision':'writer-input'}.get(stage,stage+'-input')
        if (dest/(name+'.json')).exists():name+='-retry'
        save(name+'.json',payload)
        return script_agent.ask(prompt,payload,stage=stage)
    instructions=(ROOT/'EDITORIAL_BRIEF.md').read_text()
    terms=[]
    if search_terms is not None and not assertions:
        terms=search_terms
    elif not assertions:
        search=script_agent.ask(instructions+' Return only JSON {"terms":[...]} with up to 12 short search substrings for directly reported findings. Avoid generic NF1.',{'question':q},stage='search')
        terms=sorted({t.strip().lower() for t in search['terms'][:12] if 3<=len(t.strip())<=60})
    with measure('retrieval',revision=rev) as stats:
        records,diagrams,edges=retrieve(plan,rev,terms,assertions)
        stats.update(retrieved=len(records),diagrams=len(diagrams))
    packet=dict(question=q,revision=rev,terms=terms,claims=records,diagrams=diagrams,assertions=assertions)
    save('packet.json',packet)
    print('Oracle:',len(assertions),'Assertions,',len(records),'Claims',flush=True)
    def gap(reason):
        save('request.json',dict(question=q,revision=rev,candidate_claims=sorted(records),assertions=list(assertions),gap=reason,status='local request, not sent'))
        raise ValueError('Evidence gap: '+str(reason)+' See '+str(dest/'request.json'))
    if not records:gap('No matching Claims in this search.')
    if not diagrams:raise ValueError('No suitable diagram for these Claims; no render.')
    kept=editorial_pass(plan,packet,instructions,save,gap,ask)
    for attempt in range(2):
        draft=kept if kept is not None and not attempt else ask('revision',instructions+FORMAT+' Revise the previous draft using the editor feedback. Prefer the newest factual corrections if supplied. Feedback is not evidence.',packet)
        if draft.get('stop'):gap(draft['stop'])
        save('draft.json',draft)
        try:
            cfg=compile_scenes(q,draft,packet,edges)
        except ValueError as exc:
            if attempt:raise
            review=dict(approved=False,reason=str(exc))
            save('review-first.json',review)
            (dest/'draft.json').rename(dest/'draft-first.json')
            packet.update(revision_request=review,previous_draft=draft)
            continue
        review=ask('review',instructions+REVIEW,dict(question=q,revision=rev,script=cfg,claims=records,assertions=assertions,diagrams=diagrams))
        if review.get('approved') is True and not has_takeaway(review,[s['voice'] for s in cfg['cuts']['short']['scenes']]):
            review.update(approved=False,reason='Missing verified takeaway. End with a concrete supported consequence, not a recap. '+str(review.get('reason','')))
        if any(len(s['title'].splitlines())>2 or len(s['copy'].splitlines())>3 for s in cfg['cuts']['short']['scenes']):
            review.update(approved=False,reason='Shorten long titles to 24 characters and sentences to 68 characters. '+str(review.get('reason','')))
        save('review.json',review)
        if review.get('needs_synthesis') is True:gap(review['reason'])
        if review.get('approved') is True and review.get('needs_synthesis') is False:return cfg
        if attempt:raise ValueError('Review stopped: '+str(review.get('reason')))
        for name in ('draft','review'):(dest/(name+'.json')).rename(dest/(name+'-first.json'))
        packet.update(revision_request=review,previous_draft=draft)


EDIT = """
Independently edit this short for people with NF1, families and friends. Do not rewrite it.
Include explains_why (boolean) and takeaway_quote (one full sentence copied exactly from the last two scenes, or empty if missing). In reason, state what the viewer learns from that consequence. Never keep a technically correct story that leaves the significance unstated.
Does it answer the exact question? What would a curious viewer still not understand? Consider mechanism, concrete examples, why the finding matters, individual variation, accessible definitions, pacing and sensitivity. Cut tangents as readily as adding missing context. Don't infer prognosis from one case. Respect the time budget and support each factual suggestion with supplied IDs or identify the gap. Only stop if the question cannot be answered responsibly. Return JSON {"decision":"keep|revise|stop","reason":"...","priorities":[...],"visual_idea":"..."}. Give at most three prioritized edits and one feasible visual idea.
"""
FORMAT = """
If no diagram represents the finding, use the NF1 gene–condition link when available as context only, never as proof. Visual ideas are optional suggestions, not evidence requirements. Use the deletion icon only to illustrate a deletion spanning NF1 and neighboring genes and part of another gene, when the cited case documents that pattern.
Return {"stop":"specific missing synthesis or evidence"} if the question cannot be answered directly. Without Assertions, only paraphrase individual reported findings; never combine them into a new interpretation. Otherwise return {"theme":"iris","scenes":[{"title":"...","sentence":"...","support":["C..."],"assertions":[],"diagram":"C...","left":"...","verb":"...","right":"...","icon":"brain"}]}.
Use 5–12 scenes, each <=75 characters and about 12 words. Give each scene a title <=24 characters; the question is spoken separately so the first heading must not repeat it. When changing studies explicitly identify the new population and sample size; use a separate setup scene if needed, or drop the study. Do not calculate missing counts. Distinguish carriers with a documented diagnosis from everyone diagnosed. Retain the tested group and the word recorded where appropriate. Each support list names direct claim keys, or use assertions for the exact IDs of supplied interpretations. When Assertions are supplied, at least one scene must explicitly express a supplied conclusion within scope and name its key in the assertions array. Cite all direct details, including study location and sample size, in support. Never add a citation merely to pass a check. A diagram key must come from diagrams; it can repeat as relevant background. Left, verb, right faithfully label that directed triple in <=17 characters each. Icons: cell dna nerve person eye spots pulse brain orbit spine deletion. Themes: iris clinical, solar molecular, dawn genetics, aurora general. If revising, address the review; previous drafts are not evidence.
"""
REVIEW = """
Include two additional JSON fields: explains_why (boolean), takeaway_quote (an entire verbatim voice sentence from the final two scenes, or empty if missing). In reason explain why that sentence matters and identify its supporting IDs. Even if accurate, reject an ending that is only a recap, caveat or unsupported extrapolation. Check the actual script, not the writer's intent.
Check each sentence and title against its support IDs and scoped Assertions. Verify every count in the specific cited record, not a related record. Reject calculated or inferred counts and new inferences even if plausible. Verify population, denominators, language, diagram direction and relevance. Diagrams are context only. Check the final implication is supported. Return {"approved":true,"needs_synthesis":false,"reason":"..."} with real boolean verdicts. If an absent synthesis is essential set needs_synthesis true; if wording alone needs revision, reject with actionable feedback.
"""


def compile_scenes(q,draft,packet,edges):
    records,diagrams,assertions=packet['claims'],packet['diagrams'],packet['assertions']
    used=set()
    if not 5<=len(draft['scenes'])<=12 or draft['theme'] not in ('iris','solar','aurora','dawn'):raise ValueError('Invalid storyboard')
    nodes={};links={};scenes=[]
    for i,s in enumerate(draft['scenes']):
        k=str(i); cid=s['diagram']; support=list(s['support'])
        refs=s['assertions']
        if not set(refs)<=assertions.keys():raise ValueError('Unknown Assertion')
        for key in refs:support.extend(assertions[key]['claims'])
        used.update(refs)
        if cid not in diagrams or not support or not set(support)<=records.keys():raise ValueError('Check scene citations')
        if s['icon'] not in 'cell dna nerve person eye spots pulse brain orbit spine deletion'.split():raise ValueError('Invalid icon')
        a,p,b=edges[cid]; nodes[k+'a']=[a,s['left']];nodes[k+'b']=[b,s['right']]
        links[k]=[k+'a',k+'b',p,s['verb'],cid]
        voice=' '.join(s['sentence'].split())
        scenes.append(dict(assertions=refs,support=sorted(set(support)),title=textwrap.fill(s['title'],26),voice=voice,copy=textwrap.fill(voice,29,break_on_hyphens=False),link=k,extra=sorted(set(support)-{cid}),icon=s['icon']))
    if assertions and not scenes[-1]['assertions']:raise ValueError('Missing Assertion attribution: express a supplied conclusion within scope and cite its ID in that scene’s assertions list. Otherwise stop.')
    return dict(assertions={k:assertions[k] for k in sorted(used)},nodes=nodes,links=links,cuts={'short':dict(name='NF1 Oracle',question=q,theme=draft['theme'],scenes=scenes)})
