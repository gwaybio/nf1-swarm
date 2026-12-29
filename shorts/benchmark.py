"""Matched local script runs. No speech, rendering or upload. Uses Codex quota."""
import json
import os
from pathlib import Path
from tempfile import mkdtemp
import evidence
import graph_cache
import performance
import story


def load(path):
    return json.loads(path.read_text())


def main():
    os.environ['ORACLE_SCRIPT_PROVIDER']='hermes'
    root=story.ROOT/'benchmarks'
    root.mkdir(exist_ok=True)
    out=Path(mkdtemp(dir=root,prefix='scripts-'))
    rev=graph_cache.current_revision()
    print(out,rev,flush=True)
    with performance.run(out):
        plan=graph_cache.snapshot(rev)
    rows=[]
    for i in range(1,6):
        code=f'G{i:02}'
        q=load(story.ROOT/'Playlists'/code/'v1/script.json')['question']
        assertions=evidence.lookup(q)
        terms=None
        for arm in (['full','compact'] if i%2 else ['compact','full']):
            dest=out/code/arm
            dest.mkdir(parents=True)
            status='pass'
            try:
                with performance.run(dest):
                    cfg=evidence.derive(q,plan,rev,dest,assertions,full=arm=='full',search_terms=terms)
                    story.finish(cfg,plan,rev,dest)
            except ValueError as exc:
                if 'Hermes' in str(exc) or not (dest/'packet.json').exists():raise
                status=str(exc)[:220]
            packet=load(dest/'packet.json')
            if terms is None:
                terms=packet['terms']
                initial=packet
            assert packet==initial
            logs=[json.loads(line) for line in (dest/'performance.jsonl').read_text().splitlines()]
            calls=[r for r in logs if r.get('model_call') and r['stage']!='search']
            row=dict(code=code,arm=arm,status=status,calls=len(calls),revision=rev,
                     seconds=round(logs[-1]['seconds']-sum(r['seconds'] for r in logs if r['stage']=='search'),3))
            for key in ('payload_chars','input_tokens','output_tokens','cache_read'):
                row[key]=sum(r[key] for r in calls) if calls and all(r.get(key) is not None for r in calls) else None
            print(row,flush=True)
            rows.append(row)
            (out/'summary.json').write_text(json.dumps(rows,indent=2))


if __name__=='__main__':main()
