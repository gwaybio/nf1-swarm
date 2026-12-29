"""Offline consistency checks and optional independent, evidence-bound review."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

import cv2
import numpy as np

STUDIO = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO))
import description
import narration
import script_agent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(['git', '--no-replace-objects', '-C', REPO, *args], text=True)


def record(rev, cid):
    require(re.fullmatch('C[0-9]+', cid), 'invalid ID')
    c = json.loads(git('show', f'{rev}:claims/accepted/{cid}.json'))
    require(c['claim_id'] == cid and c['status'] == 'accepted' and c['source_quote'].strip()
            and re.fullmatch('PMID:[1-9][0-9]*', c['source_pmid']), f'{cid}: incomplete accepted record')
    return c


def exported(c):
    return dict(pmid=c['source_pmid'][5:], year=c['source_year'], title=c['source_title'],
                claim=c['claim_text'], links=[[r['edge_type'], r['identifier']] for r in c['related_nodes']])


def edge(c):
    t = c['semantic_triple']
    require(t.get('result_polarity', 'positive') == 'positive', 'nonpositive diagram')
    return [t['subject_id'], t['predicate'], t['object_id'], c['claim_id']]


def norm(text):
    return ' '.join(text.split())


def numbers(text):
    return set(re.findall(r'(?<![\w.])-?\d+(?:[.,]\d+)*(?:%|‰)?(?!\w)', text))


def check_srt(text, lines, lead, shots):
    cues = text.strip().split('\n\n')
    for i, (cue, line) in enumerate(zip(cues, lines, strict=True)):
        index, timing, words = cue.split('\n', 2)
        start = (lead + (i-1)*6)*1000 if i else 0
        tail = 400 if (not i and lead >= 5) else 0
        end = start + (5810 if i else lead*1000 - tail - 30)
        a, b = timing.split(' --> ')
        m = re.fullmatch(r'00:(\d\d):([0-5]\d),(\d{3})', a)
        require(m and index == str(i+1) and norm(words) == line and b == narration.clock(end), f'cue {i+1}')
        mm, ss, ms = map(int, m.groups())
        onset = mm*60000+ss*1000+ms-start
        require(200 <= onset < end-start and onset % 10 == 0, 'cue outside scene')
        if i:
            shot = shots[i-1]
            require(shot.get('speech_start', onset/1000) == onset/1000, 'speech onset')
            shot['speech_start'] = onset/1000


def expected(cfg, graph):
    # render.py loads its siblings at import. Relocate only the code, never load studio defaults.
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        shutil.copyfile(STUDIO/'render.py', tmp/'render.py')
        for f, obj in [('episode', cfg), ('graph', graph)]:
            (tmp/(f+'.json')).write_text(json.dumps(obj))
        r = runpy.run_path(str(tmp/'render.py'))
        r['prepare']('short')
        cut = cfg['cuts']['short']
        lead = cut['question_seconds']
        times = [lead/2]+[lead+6*i+3.5 for i in range(len(cut['scenes']))]
        for t in times:
            frame = round(t*30)
            yield frame, cv2.cvtColor(r['scene'](frame), cv2.COLOR_RGB2BGR)


def check_video(path, cfg, graph):
    cap = cv2.VideoCapture(str(path))
    try:
        cut = cfg['cuts']['short']
        count = 30*(cut['question_seconds']+6*len(cut['scenes']))
        require(cap.isOpened() and cap.get(cv2.CAP_PROP_FPS) == 30 and
                cap.get(cv2.CAP_PROP_FRAME_COUNT) == count, 'video timing')
        for i, (frame, ref) in enumerate(expected(cfg, graph)):
            require(cap.set(cv2.CAP_PROP_POS_FRAMES, frame), 'seek')
            ok, actual = cap.read()
            require(ok and actual.shape == ref.shape, 'frame decode')
            regions = [('question', 155, 230)]
            if i:
                regions += [('heading', 235, 395), ('diagram', 1020, 1210), ('edge ID', 1128, 1166),
                            ('caption', 1240, 1470), ('citation', 1475, 1560)]
            for label, y, z in regions:
                # Local errors catch even one changed digit; ignore small codec noise.
                diff = cv2.absdiff(cv2.cvtColor(actual[y:z], cv2.COLOR_BGR2GRAY),
                                   cv2.cvtColor(ref[y:z], cv2.COLOR_BGR2GRAY))
                require(cv2.blur(diff, (12, 12)).max() < 36, f'frame {frame}: {label} mismatch')
    finally:
        cap.release()


def inspect(root):
    cfg, graph = [json.loads((root/f).read_text()) for f in ('episode.json','graph.json')]
    rev = graph['revision']
    require(re.fullmatch('[0-9a-f]{40}', rev) and git('rev-parse', '--verify', rev+'^{commit}').strip() == rev, 'pin')
    cut = cfg['cuts']['short']
    shots = cut['scenes']
    lead = cut['question_seconds']
    q = cut['question']
    require(shots and q.endswith('?') and type(lead) is int and lead > 0 and cut.get('question_header',True)
            and cut.get('citation_style','graph-key-pilot') == 'graph-key-pilot' and not cfg.get('assertions'),
            'requires direct claims and standard question/graph-key layout')
    claims = {}
    for cid, data in graph['evidence'].items():
        c = claims[cid] = record(rev, cid)
        require(all(data[k] == v for k,v in exported(c).items()), f'{cid}: export mismatch')
        for key in ('quote','source_quote'):
            require(data.get(key,c['source_quote']) == c['source_quote'], f'{cid}: quote mismatch')
    units = {}
    def add(key, text, refs):
        require(norm(text) and refs, key+' empty')
        missing = numbers(text) - numbers(' '.join(claims[x]['source_quote'] for x in refs))
        require(not missing, f'{key}: unmatched numbers {sorted(missing)}')
        units[key] = dict(text=text, allowed_support=refs)
    narrative = sorted({x for shot in shots for x in shot['support']})
    add('question', q, narrative)
    lines = [q]
    for i, shot in enumerate(shots,1):
        require(not any(shot.get(k) for k in ('assertions','source','review_pmid','reference','source_label'))
                and shot.get('per_hundred') is None and shot['icon'] != 'half', 'unsupported custom evidence/visual')
        link = shot['link']
        a,b,p,verb,cid = cfg['links'][link]
        left, right = cfg['nodes'][a], cfg['nodes'][b]
        require([left[0],p,right[0],cid] == graph['featured'][link] == edge(claims[cid]), 'diagram edge')
        refs = shot['support']
        require(isinstance(refs,list) and len(set(refs)) == len(refs) and
                sorted(shot.get('extra',[])) == sorted(set(refs)-{cid}), 'support vs extra')
        require(norm(shot['copy']) == shot['voice'] and len(shot['copy'].splitlines()) <= 3, 'caption vs voice')
        lines.append(shot['voice'])
        heading = shot['title']
        if i == 1 and ''.join(heading.split()).casefold() == ''.join(q.split()).casefold():
            heading = cut.get('opening_heading','NF1 in focus')
        add(f'{i}.heading', heading, refs)
        add(f'{i}.caption', shot['copy'], refs)
        add(f'{i}.diagram', f'{left[1]} → {verb} → {right[1]}', [cid])
    out = root/'out/short'
    require((out/'transcript.txt').read_text() == '\n\n'.join(lines)+'\n', 'transcript')
    check_srt((out/'captions.srt').read_text(), lines, lead, shots)
    desc = (out/'description.txt').read_text()
    require(desc == description.compose(cfg,graph,cut), 'description, timestamps or links')
    snippet = json.loads((out/'metadata.json').read_text())['snippet']
    require(snippet['description'] == desc and snippet['title'] == q, 'metadata')
    summary = cut.get('summary') or ' '.join(lines[1:])
    require(desc.startswith(summary+'\n\n'+description.ABOUT) and not re.search(r'https?://|\b(?:PMID|C\d+)',summary), 'custom summary references')
    for i, sentence in enumerate(re.split(r'(?<=[.!?])\s+|\n+', summary.strip()),1):
        add(f'description.{i}', sentence, narrative)
    check_video(out/'short.mp4',cfg,graph)
    return rev, units, {x:claims[x] for x in sorted({cid for u in units.values() for cid in u['allowed_support']})}
