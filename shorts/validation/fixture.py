"""SYNTHETIC one-scene test, silent stills, not for distribution."""
import json
from pathlib import Path
import subprocess
import sys
import validate as v

PIN = '7b7fd5de06f30fad898aa0032f914ba0bc9a6d79'


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2))


def movie(root, mutation=None):
    cfg, graph = [json.loads((root/f).read_text()) for f in ('episode.json','graph.json')]
    shot = cfg['cuts']['short']['scenes'][0]
    # Deliberate pixel-only mutations: leave the actual inputs alone.
    if mutation == 'caption':
        shot['copy'] = shot['copy'].replace('2485','2486')
    if mutation == 'citation':
        shot['support'] = ['C0002']
    out = root/'out/short/short.mp4'
    with subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pixel_format','bgr24',
                           '-video_size','1080x1920','-framerate','1','-i','-', '-vf','fps=30',
                           '-c:v','libx264','-threads','3','-preset','ultrafast','-crf','14',
                           '-pix_fmt','yuv420p',out], stdin=subprocess.PIPE) as proc:
        for (_, im), seconds in zip(v.expected(cfg,graph), (3,6), strict=True):
            for _ in range(seconds):
                proc.stdin.write(im.tobytes())
        proc.stdin.close()
        v.require(proc.wait() == 0, 'test encoding')


def build(root, falsehood=False):
    root.mkdir(exist_ok=False)
    out = root/'out/short'
    out.mkdir(parents=True)
    claims = {cid:v.record(PIN,cid) for cid in ('C0001','C0002')}
    a,p,b,cid = v.edge(claims['C0002'])
    graph = dict(revision=PIN, featured={'d':[a,p,b,cid]}, degree={a:1,b:1}, links=[[a,b,p,1]],
                 evidence={k:dict(v.exported(c),source_quote=c['source_quote']) for k,c in claims.items()})
    q = 'What did this early NF1 sequence predict?'
    copy = 'An incomplete NF1 sequence\npredicted 2485 amino acids.'
    shot = dict(title='An early prediction', copy=copy, voice=v.norm(copy), link='d', icon='dna',
                support=['C0001'], extra=['C0001'],speech_start=0.3)
    cut = dict(name='Synthetic test',question=q,question_seconds=3,theme='solar',smooth_intro=True,
               scenes=[shot], summary='The reported NF1 sequence was incomplete. It predicted 2485 amino acids.')
    if falsehood:  # Deliberate semantic mutation with no new digits.
        cut['summary'] = cut['summary'].replace('incomplete','complete')
    # C0002's quote names a peptide region, not the identity of that peptide.
    cfg = dict(nodes={'a':[a,'Peptide region'],'b':[b,'GAP domain']},
               links={'d':['a','b',p,'similar to',cid]},cuts={'short':cut})
    save(root/'episode.json',cfg)
    save(root/'graph.json',graph)
    desc = v.description.compose(cfg,graph,cut)
    (out/'description.txt').write_text(desc)
    save(out/'metadata.json',{'snippet':{'title':q,'description':desc}})
    (out/'transcript.txt').write_text(q+'\n\n'+shot['voice']+'\n')
    (out/'captions.srt').write_text('1\n00:00:00,300 --> 00:00:02,970\n'+q+
                                    '\n\n2\n00:00:03,300 --> 00:00:08,810\n'+shot['voice']+'\n')
    movie(root)


if __name__ == '__main__':
    build(Path(sys.argv[1]), '--deliberate-falsehood' in sys.argv)
