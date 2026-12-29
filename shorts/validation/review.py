"""Independent scientific review of a named local fixture. Never publishes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from validate import REPO, inspect, record, require, script_agent

PROMPT = '''You are an independent skeptical scientific reviewer, not the writer. Evaluate EVERY unit, including question premises, headings, complete captions, diagram labels and direction, and each public description sentence. Interpret pronouns in order. Check every clause against source_quote in allowed_support only. Quote evidence outranks claim text. Do not transfer diagram-only or context evidence to narrative. Check each scene citation for relevance; question and description have a candidate pool, not a requirement to cite every candidate. Check population, comparator, endpoint, scope, species, uncertainty, timing, denominators, numbers, causal leaps, individual predictions and advice. Examine context for qualifications and contrary results; newer knowledge does not negate a carefully attributed historical report. Flag missing synthesis. Do not rewrite or assume exhaustive retrieval.
Return only {"reviews":[{"id":"exact unit key","verdict":"SUPPORTED","claims":["C..."],"reason":"specific quote-based rationale, including relevant conflicts"}]}. One row per unit. claims lists the relevant allowed_support IDs evaluated, including failed citations; for a scene evaluate and list all its IDs. Include contrary IDs in reason, not claims. SUPPORTED only if fully justified, NEEDS REVIEW for unresolved ambiguity or conflict, UNSUPPORTED if evidence is missing, CONTRADICTED if opposed by evidence.'''
VERDICTS = ('SUPPORTED','NEEDS REVIEW','UNSUPPORTED','CONTRADICTED')


def context(rev, claims):
    """Pinned accepted records, including those with no projected edge."""
    papers = {c['source_pmid'] for c in claims.values()}
    def opponents(c):
        return {e['pmid'] for e in c.get('literature_history', []) if e['event']=='contradicted_by'}
    def key(c):
        t = c.get('semantic_triple') or {}
        return tuple(t.get(k) for k in ('subject_id','predicate','object_id'))
    def words(c):
        return set(re.findall('[a-z]{5,}', c['claim_text'].lower()))
    contrary = set.union(*(opponents(c) for c in claims.values()))
    triples = {key(c) for c in claims.values() if c.get('semantic_triple')}
    terms = set.union(*(words(c) for c in claims.values()))
    ranked = []
    found = set()
    with subprocess.Popen(['git','--no-replace-objects','-C',REPO,'archive',rev,'claims/accepted'],
                          stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode='r|') as archive:
            for item in archive:
                if not item.name.endswith('.json'):
                    continue
                c = json.load(archive.extractfile(item))
                cid = c['claim_id']
                if cid in claims or c['status'] != 'accepted':
                    continue
                pm = c.get('source_pmid')
                triple = key(c) in triples
                negative = (c.get('semantic_triple') or {}).get('result_polarity','positive') != 'positive'
                conflict = pm in contrary or (negative and triple) or bool(opponents(c) & papers)
                overlap = len(terms & words(c))
                if conflict or triple or pm in papers or overlap >= 3:
                    ranked.append((not conflict,-(6*triple+4*(pm in papers)+2*negative+overlap),cid))
                    found.add(pm)
        proc.stdout.read()
        require(proc.wait() == 0, 'context scan failed')
    require(contrary <= found | papers, 'missing contrary publication')
    ids = [cid for i,(ordinary,score,cid) in enumerate(sorted(ranked)) if not ordinary or i<10]
    require(0 < len(ids) <= 30, 'context missing or too broad for one review')
    return {cid:record(rev,cid) for cid in ids}


def judge(units, result):
    require(set(result)=={'reviews'} and isinstance(result['reviews'],list), 'review format')
    seen = set()
    for row in result['reviews']:
        key = row['id']
        require(set(row)=={'id','verdict','claims','reason'} and key in units and key not in seen and
                row['verdict'] in VERDICTS and isinstance(row['reason'],str) and row['reason'].strip()
                and isinstance(row['claims'],list) and row['claims'], f'invalid review: {key}')
        refs = set(row['claims'])
        allowed = set(units[key]['allowed_support'])
        require(len(refs)==len(row['claims']) and refs <= allowed and
                (key=='question' or key.startswith('description.') or refs==allowed), f'citation coverage: {key}')
        seen.add(key)
    require(seen == units.keys(), 'incomplete review')
    return all(r['verdict']=='SUPPORTED' for r in result['reviews'])


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()


def fingerprint(root):
    paths = [root/'episode.json',root/'graph.json']+[root/'out/short'/f for f in
             ('transcript.txt','captions.srt','description.txt','metadata.json','short.mp4')]
    hashes = {}
    for path in paths:
        with path.open('rb') as stream:
            hashes[str(path.relative_to(root))] = hashlib.file_digest(stream,'sha256').hexdigest()
    return digest(hashes)


def prepare(root):
    initial = fingerprint(root)
    rev, units, claims = inspect(root)
    candidates = context(rev,claims)
    fields = ('claim_text','source_quote','source_pmid','source_year','semantic_triple','evidence_strength',
              'literature_history','independence_flags','study_design','context','knowledge_level')
    def brief(records):
        return {cid:{k:c[k] for k in fields if k in c} for cid,c in records.items()}
    packet = dict(revision=rev,units=units,citations=brief(claims),context=brief(candidates))
    require(initial == fingerprint(root), 'inputs changed during preparation')
    return dict(inputs=initial,review_basis=digest([PROMPT,packet])), packet


def evaluate(root, binding, packet, saved=None):
    if saved is None:
        require(os.getenv('ORACLE_SCRIPT_PROVIDER','hermes')=='hermes', 'only Hermes Codex is allowed')
        result = script_agent.ask(PROMPT,packet)
        saved = dict(binding=binding,result=result,checksum=digest([binding,result]))
    require(set(saved)=={'binding','result','checksum'} and saved['binding']==binding and
            saved['checksum']==digest([binding,saved['result']]), 'stale or damaged review')
    supported = judge(packet['units'],saved['result'])
    require(fingerprint(root)==binding['inputs'], 'inputs changed during review')
    return saved, supported


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--review',type=Path,help='fresh Plus/Codex review to NEW report file')
    mode.add_argument('--check',type=Path,help='offline verification of a saved report')
    args = parser.parse_args()
    binding, packet = prepare(args.root)
    if not (args.review or args.check):
        print(json.dumps(dict(scientific_review='NOT RUN',binding=binding,packet=packet),indent=2))
        return 0
    if args.review:
        require(not args.review.exists(), 'use a new report path')
        saved = None
    else:
        saved = json.loads(args.check.read_text())
        require(isinstance(saved,dict),'invalid saved report')
    report, supported = evaluate(args.root,binding,packet,saved)
    if args.review:
        with args.review.open('x') as out:
            json.dump(report,out,indent=2)
    print(json.dumps(report,indent=2))
    return 0 if supported else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('BLOCKED:',type(exc).__name__,str(exc),file=sys.stderr)
        sys.exit(2)
