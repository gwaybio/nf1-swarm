"""Revision-keyed, read-only Oracle projection; no live database and no pickle."""
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zlib

from performance import measure
from story import DATA_HOME, REPO, ROOT

CACHE = DATA_HOME/'cache'/'projections-v1'


def current_revision():
    return subprocess.check_output(['git','-C',REPO,'rev-parse','HEAD'],text=True).strip()


def build(rev):
    sys.path.insert(0,str(REPO))
    from scripts.build_graph import load_inputs, make_plan
    def check():
        dirty = subprocess.check_output(['git','-C',REPO,'status','--porcelain','--','claims','assertions','knowledge-graph','scripts','scientific-governance'])
        if dirty or current_revision()!=rev:
            raise ValueError('Graph inputs are dirty or the revision changed. Retry from a clean snapshot.')
    check()
    plan = make_plan(load_inputs(REPO))
    check()
    # Keep only what project.export, evidence.retrieve and story.build consume.
    result = {k:plan[k] for k in ('names','edges','publications')}
    result['claims'] = [dict(claim_id=c['claim_id'],pmid=c['pmid'],links=c['links'],
                             props={k:c['props'].get(k) for k in ('claim_text','contradicted_by')})
                        for c in plan['claims']]
    return result


def snapshot(rev):
    if len(rev)!=40 or any(ch not in '0123456789abcdef' for ch in rev):
        raise ValueError('Expected full Git revision')
    CACHE.mkdir(parents=True,exist_ok=True)
    path = CACHE/(rev+'.z')
    with measure('projection',revision=rev,cache_hit=False) as stats, (CACHE/'build.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if path.is_file():
            try:
                blob = path.read_bytes()
                if hashlib.sha256(blob[32:]).digest()==blob[:32]:
                    data = json.loads(zlib.decompress(blob[32:]))
                    if data['revision']==rev:
                        result=data['plan']
                        stats.update(cache_hit=True,records=len(result['claims']))
                        return result
            except (ValueError, KeyError, TypeError, zlib.error):
                pass
        result = build(rev)
        stats['records']=len(result['claims'])
        body=json.dumps(dict(revision=rev,plan=result),separators=(',',':')).encode()
        compressed=zlib.compress(body,1)
        with tempfile.NamedTemporaryFile(dir=CACHE,delete=False) as stream:
            stream.write(hashlib.sha256(compressed).digest()+compressed)
        Path(stream.name).replace(path)
        for old in sorted(CACHE.glob('*.z'),key=lambda p:p.stat().st_mtime,reverse=True)[3:]:
            old.unlink(missing_ok=True)
        return result
