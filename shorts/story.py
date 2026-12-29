"""Use existing scripts when possible. New scripts require graph evidence and a separate model review."""
import json,os,re,textwrap
from pathlib import Path
import project

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent
LEGACY_HOME=Path.home()/'NF1-Oracle'
DATA_HOME=Path(os.environ.get('NF1_SHORTS_HOME') or os.environ.get('NF1_ORACLE_HOME') or (ROOT/'workspace')).expanduser()


def resolve_local(rel):
    """Look in DATA_HOME first, falling back to LEGACY_HOME (~/NF1-Oracle) for shared local assets."""
    primary = DATA_HOME / rel
    if primary.exists():
        return primary
    legacy = LEGACY_HOME / rel
    if legacy.exists():
        return legacy
    return primary

EDITORIAL = '''Address advanced high-school or early college biology students. Assume intelligence, not specialist vocabulary. Keep the biology precise. Briefly define each unfamiliar term at first use in both narration and visible text, including any technical graph labels. For example: neurofibromin, a protein that helps regulate cell growth. If the opening question itself introduces a term, explain it in the answer immediately. Use everyday words if a definition will not fit. End both the spoken and visual story with a concrete, evidence-supported implication for biology or lived experience, not a recap, advice, or a literal “so what?” heading.'''


def sync_opening(cut):
    # The question is a heading; narrate the explanation, not the heading.
    first = cut['scenes'][0]
    first['voice'] = ' '.join(first['copy'].split())
    if not first['voice']:
        raise ValueError('Opening scene needs an explanation')


def check_language(cut):
    """Catch common omissions, undefined jargon, grammar slips, and number overload before rendering."""
    shots = cut['scenes']
    num_re = re.compile(r'(?<![\w.])-?\d+(?:[.,]\d+)*(?:%|‰)?(?!\w)')
    terms = {'neurofibromin': r'protein', 'neurofibromas?': r'growths?|tumors?',
             'scoliosis': r'curv\w*', 'ras': r'signal\w*|switch|protein',
             'mpnst': r'nerve[\s-]*sheath|nerve\s+(?:cancer|tumor)|malignant\s+nerve|sarcoma'}
    for field in ('voice', 'copy'):
        raw_texts = [' '.join(s[field].split()) for s in shots]
        for idx, raw in enumerate(raw_texts, start=1):
            m = re.search(r'\b(PV-Only|PV|SMR|HR)\b', raw)
            if m:
                raise ValueError(f'Scene {idx}: avoid raw acronym {m.group(1)} in {field}; use plain language')
            if re.search(r'\b(?:had|has|have|with|developed)\s+MPNST\b', raw):
                raise ValueError(f'Scene {idx}: use natural article "an MPNST" in {field}')
            if len(num_re.findall(raw)) > 3:
                raise ValueError(f'Scene {idx}: too many numbers in one scene ({field}); keep focus on 1–2 takeaways')
        texts = [t.lower() for t in raw_texts]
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


def check_spoken_budget(cut, max_units=17):
    """Fast pre-render spoken-length check for 6-second scenes (4-digit numbers & acronyms count extra)."""
    for idx, s in enumerate(cut['scenes'], start=1):
        words = s['voice'].split()
        units = 0
        for w in words:
            clean = re.sub(r'[^A-Za-z0-9]', '', w)
            if clean.isdigit() and len(clean) >= 4:
                units += 4
            elif clean.isupper() and len(clean) >= 4:
                units += 3
            elif clean.isdigit() and len(clean) == 3:
                units += 2
            else:
                units += 1
        if units > max_units:
            raise ValueError(f'Scene {idx}: spoken length too dense ({units} units > {max_units}); shorten for 6s pacing')


def check_quote_numbers(cfg, revision, repo=REPO):
    """Pre-render check: every numeric token in a scene's title/copy must appear in cited source_quotes."""
    import subprocess
    num_re = re.compile(r'(?<![\w.])-?\d+(?:[.,]\d+)*(?:%|‰)?(?!\w)')
    quote_cache = {}

    def quote_for(cid):
        if cid not in quote_cache:
            raw = json.loads(subprocess.check_output(['git', '--no-replace-objects', '-C', str(repo), 'show', f'{revision}:claims/accepted/{cid}.json'], text=True))
            quote_cache[cid] = raw.get('source_quote') or ''
        return quote_cache[cid]

    cut = cfg['cuts']['short']
    for idx, shot in enumerate(cut['scenes'], start=1):
        refs = shot.get('support') or [cfg['links'][shot['link']][4], *shot.get('extra', [])]
        pool = set()
        for cid in refs:
            pool.update(num_re.findall(quote_for(cid)))
        for label, text in (('heading', shot['title']), ('caption', shot['copy'])):
            used = num_re.findall(text)
            missing = [n for n in used if n not in pool]
            if missing:
                raise ValueError(f'Scene {idx} {label}: unmatched quote numbers {sorted(set(missing))} (check exact formatting in source_quote)')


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
