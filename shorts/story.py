"""Use existing scripts when possible. New scripts require graph evidence and a separate model review."""
import json,os,re,textwrap
from pathlib import Path
import project

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent
DATA_HOME=Path(os.environ.get('NF1_SHORTS_HOME') or os.environ.get('NF1_ORACLE_HOME') or (Path.home()/'NF1-Oracle')).expanduser()

EDITORIAL = '''Address advanced high-school or early college biology students. Assume intelligence, not specialist vocabulary. Keep the biology precise. Briefly define each unfamiliar term at first use in both narration and visible text, including any technical graph labels. For example: neurofibromin, a protein that helps regulate cell growth. If the opening question itself introduces a term, explain it in the answer immediately. Use everyday words if a definition will not fit. End both the spoken and visual story with a concrete, evidence-supported implication for biology or lived experience, not a recap, advice, or a literal “so what?” heading.'''


def sync_opening(cut):
    # The question is a heading; narrate the explanation, not the heading.
    first = cut['scenes'][0]
    first['voice'] = ' '.join(first['copy'].split())
    if not first['voice']:
        raise ValueError('Opening scene needs an explanation')


def check_language(cut):
    """Catch common omissions even for prepared or cached stories without a model call."""
    shots = cut['scenes']
    terms = {'neurofibromin': r'protein', 'neurofibromas?': r'growths?|tumors?',
             'scoliosis': r'curv\w*', 'ras': r'signal\w*|switch|protein'}
    for field in ('voice', 'copy'):
        texts = [' '.join(s[field].lower().split()) for s in shots]
        for term, gloss in terms.items():
            for i, text in enumerate(texts):
                if not re.search(rf'\b{term}\b', text):
                    continue
                if i == 0 and text.endswith('?'):
                    text += ' ' + texts[1]
                if not re.search(rf'\b(?:{gloss})\b', text):
                    raise ValueError(f'Define {term} on first use in {field}')
                break
        if not texts[-1] or texts[-1] in texts[:-1] or texts[-1].endswith('?'):
            raise ValueError('Close with a concrete implication in '+field)
    if re.search(r'\bso what\b', ' '.join(shots[-1][k] for k in ('title','copy','voice')), re.I):
        raise ValueError('Show the implication without labeling it')


def norm(q):return ' '.join(q.lower().strip(' ?.!').split())


def existing(q):
    cfg=json.loads((ROOT/'episode.json').read_text())
    k={'what is nf1':'A','what is neurofibromatosis type 1':'A','what are some signs of nf1':'B','what does neurofibromin do':'C','what is nf1 haploinsufficiency':'D'}.get(norm(q))
    if k:
        cut=cfg['cuts'][k]
    else:
        for path in sorted((ROOT/'stories').glob('*.json')):
            cut=json.loads(path.read_text())
            if norm(cut['question']) == norm(q):
                break
        else:
            return None
        if not 5 <= len(cut['scenes']) <= 12:
            raise ValueError('Prepared stories need 5–12 scenes: '+path.name)
    if k in ('B','C'):
        cut['question']=q;cut['scenes'][0].update(title=textwrap.fill(q,21))
    used={s['link'] for s in cut['scenes']}
    return dict(nodes=cfg['nodes'],links={key:cfg['links'][key] for key in used},cuts={'short':cut})


def build(q,dest,*,fresh=False,examples=False):
    from graph_cache import current_revision,snapshot
    original=current_revision();plan=snapshot(original)
    from evidence import derive,lookup
    assertions=lookup(q,examples)
    cfg=None if assertions or fresh else existing(q)
    if not cfg:cfg=derive(q,plan,original,dest,assertions)
    finish(cfg,plan,original,dest)


def finish(cfg,plan,original,dest):
    sync_opening(cfg['cuts']['short'])
    check_language(cfg['cuts']['short'])
    for s in cfg['cuts']['short']['scenes']:
        if len(s['title'].splitlines())>2 or len(s['copy'].splitlines())>3 or not s['voice'].strip():raise ValueError('Scene text does not fit')
    ids={v[4] for v in cfg['links'].values()}|{cid for s in cfg['cuts']['short']['scenes'] for cid in s.get('extra',[])}
    if any(c['props'].get('contradicted_by') for c in plan['claims'] if c['claim_id'] in ids):raise ValueError('Contradicted evidence; review needed.')
    (dest/'episode.json').write_text(json.dumps(cfg,indent=2,ensure_ascii=False));project.export(plan,original,dest)
