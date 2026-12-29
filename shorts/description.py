"""Viewer-facing provenance from the same scene records as the animation."""
import re

REPO = 'https://github.com/gwaybio/nf1-swarm'
SITE = 'https://gwaybio.github.io/nf1-swarm/'
ABOUT = (
    'NF Oracle makes short visual explanations of neurofibromatosis type 1 (NF1) '
    'for people living with NF1, their families and friends.\n\n'
    'The animations draw on NF1-swarm, a research project that connects findings '
    'from published studies in a knowledge graph. Each claim records what a study '
    'found, a quote from the paper and the strength of the evidence.'
)


def shift_times(content,seconds):
    def shifted(m):
        minutes,secs=divmod(int(m[1])*60+int(m[2])+seconds,60)
        return f'{minutes}:{secs:02}'
    return re.sub(r'(?<![\w/:])(\d+):([0-5]\d)(?![\d:])',shifted,content)


def compose(cfg, graph, cut, beat=6):
    rev = graph['revision']
    if not re.fullmatch('[0-9a-f]{40}', rev):
        raise ValueError('Missing graph revision for permanent claim links')
    shots = cut['scenes']
    start = 1 if shots[0]['voice'].strip().endswith('?') else 0
    summary = cut.get('summary') or ' '.join(s['voice'].strip() for s in shots[start:])
    parts = [summary, ABOUT, f'Project website: {SITE}\nRepository: {REPO}',
             'Evidence by study • Times refer to the animation.']
    for key,item in cfg.get('assertions',{}).items():
        times=', '.join(f'{i*beat//60}:{i*beat%60:02}' for i,s in enumerate(shots) if key in s.get('assertions',[]))
        parts.append(f"Assertion {key} ({item['status']}) • {times} • {', '.join(item['claims'])}")
    papers = {}
    for i, shot in enumerate(shots):
        link = shot['link']
        main = cfg['links'][link][4]
        if graph['featured'][link][3] != main:
            raise ValueError('Source mismatch for ' + link)
        for cid in [main, *shot.get('extra', [])]:
            data = graph['evidence'][cid]
            pmid = str(data['pmid'])
            if not re.fullmatch('C[0-9]+', cid) or not re.fullmatch('[1-9][0-9]*', pmid):
                raise ValueError('Invalid source ID: ' + cid)
            claims = papers.setdefault((pmid, data['year']), {})
            start = i * beat
            stamp=f'{start//60}:{start%60:02}'
            if 'support' in shot and cid not in shot['support']:
                stamp += ' (diagram only)'
            claims.setdefault(cid, {})[stamp] = None
    for (pmid, year), claims in papers.items():
        rows = [f'{year} • PMID {pmid}\nhttps://pubmed.ncbi.nlm.nih.gov/{pmid}/']
        for cid, times in claims.items():
            rows.append(f"{cid} • {', '.join(times)}\n{REPO}/blob/{rev}/claims/accepted/{cid}.json")
        parts.append('\n'.join(rows))
    parts.append('#NF1 #Neurofibromatosis')
    return shift_times('\n\n'.join(parts),cut.get('question_seconds',0))
