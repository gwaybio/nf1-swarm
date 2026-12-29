"""Question to narrated Short with local background music. Private uploads only with --upload."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from description import compose
import narration
import private_upload
import story
import performance

ROOT=Path(__file__).resolve().parent
DATA_HOME=story.DATA_HOME


def verify(path,voice,seconds=30):
    import cv2
    import numpy as np
    import render
    tracks=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',path]))['streams']
    if [t['codec_type'] for t in tracks]!=['video']+(['audio'] if voice else []) or any(abs(float(t['duration'])-seconds)>.05 for t in tracks):
        raise ValueError('Wrong stream count or timing')
    cap=cv2.VideoCapture(str(path));count=0
    try:
        while True:
            ok,im=cap.read()
            if not ok:break
            if not count:first=im
            last=im;count+=1
    finally:cap.release()
    if count!=seconds*render.FPS or first.shape!=(1920,1080,3) or not np.array_equal(first,last):raise ValueError('Video failed frame or loop check')
    print(path, f'{count} frames, matching loop,',len(tracks),'stream(s)',flush=True)


def run(opts):
    q=' '.join(opts.question.split())
    if not q or len(q)>100 or any(x in q for x in '<>'):raise ValueError('Enter a short NF1 question')
    key=story.norm(q)
    slug=re.sub('[^a-z0-9]+','-',key).strip('-')[:60]+'-'+hashlib.sha256(key.encode()).hexdigest()[:10]
    examples=getattr(opts,'examples',False)
    fresh=examples or getattr(opts,'draft',False)
    if fresh:
        if opts.upload:raise ValueError('Local drafts cannot be uploaded.')
        if not (opts.silent or opts.description_only):opts.preview=True
        from tempfile import mkdtemp
        drafts=DATA_HOME/'drafts'/slug
        drafts.mkdir(parents=True,exist_ok=True)
        folder=Path(mkdtemp(dir=drafts,prefix='draft-'))
    else:folder=DATA_HOME/'queue'/slug
    folder.mkdir(parents=True,exist_ok=True)
    lock=(folder/'run.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    print(folder,flush=True)
    with performance.run(folder):
        return produce(opts,folder,q,key,fresh,examples)


def produce(opts,folder,q,key,fresh,examples):
    import cv2
    import numpy as np
    import intro_mix
    import render
    receipt=folder/'upload.json'
    if not (opts.preview or opts.description_only or (opts.upload and receipt.exists())):
        for tool in ('ffmpeg','ffprobe'):
            if not shutil.which(tool):
                raise ValueError(f'Missing {tool}: install FFmpeg or add its bin directory to PATH.')
    if opts.upload:
        session,channel=private_upload.connect()
        if receipt.exists():
            print(private_upload.deliver(session,channel,None,{'status':{'privacyStatus':'private'}},receipt));return
    track=None
    if not (opts.preview or opts.description_only or opts.silent or getattr(opts,'no_music',False)):
        track=intro_mix.choose(key,getattr(opts,'track',None))
    with performance.measure('story',cache_hit=(folder/'graph.json').exists()):
        if not (folder/'graph.json').exists():story.build(q,folder,fresh=fresh,examples=examples)
    render.HERE=folder
    render.cfg=json.loads((folder/'episode.json').read_text());render.graph=json.loads((folder/'graph.json').read_text())
    story.sync_opening(render.cfg['cuts']['short'])
    for scene in render.cfg['cuts']['short']['scenes']:
        scene['voice']=' '.join(scene['copy'].split())
    story.check_language(render.cfg['cuts']['short'])
    lines=narration.question_first(render.cfg['cuts']['short'])
    cv2.setNumThreads(1);render.prepare('short')
    dest=render.dest
    lead=render.cut['question_seconds']
    (dest/'transcript.txt').write_text('\n\n'.join(lines)+'\n')
    description=compose(render.cfg,render.graph,render.cut,render.BEAT)
    body=private_upload.metadata(render.cut['question'],description)
    (dest/'description.txt').write_text(description)
    (dest/'metadata.json').write_text(json.dumps(body,indent=2,ensure_ascii=False))
    if opts.description_only:
        print(dest/'description.txt')
        return
    times=[3]+[lead+6*i+3 for i in range(len(render.shots))]
    images=[cv2.resize(cv2.imdecode(np.frombuffer(render.draw(t*30),np.uint8),1),(243,432),interpolation=cv2.INTER_AREA) for t in times]
    if not cv2.imwrite(str(dest/'preview.png'),np.hstack(images)):raise ValueError('Preview write failed')
    print(dest/'preview.png',flush=True)
    if opts.preview:return
    silent=dest/'silent.mp4'
    if not opts.silent:
        with performance.measure('speech'):
            clips=narration.speak(lines)
            pcm=narration.prepare_voice(dest,lines,clips,render.shots,lead)
    style_marker=dest/'question-header-block-v2'
    signature=hashlib.sha256(json.dumps(render.cut,sort_keys=True).encode()).hexdigest()
    if not silent.exists() or opts.redraw or not style_marker.exists() or style_marker.read_text()!=signature:
        with performance.measure('render',cache_hit=False):
            temp=dest/'render.tmp.mp4';render.encode(temp,opts);verify(temp,False,render.total);temp.replace(silent);style_marker.write_text(signature)
    else:verify(silent,False,render.total)
    import cover
    if opts.silent:
        cover.extract(silent)
        return
    final=narration.mix(dest,lines,clips,pcm);verify(final,True,render.total)
    if track is not None:
        offsets={song+'.mp3':start for _,song,start in intro_mix.TRACKS.values()}
        final=intro_mix.mix_track(dest,dest,track,offsets.get(track.name,0),verify,str(folder.relative_to(DATA_HOME)),seconds=render.total)
    else:
        print('Voice only:',final)
    cover.extract(final)
    if opts.upload:print(private_upload.deliver(session,channel,final,body,receipt))


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('question')
    parser.add_argument('--draft',action='store_true',help='Local fresh evidence-first draft, bypassing cached and prepared scripts')
    parser.add_argument('--examples',action='store_true',help='Use provisional Assertion examples for a local draft only')
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--description-only',action='store_true',help='Prepare local description and metadata without speech or upload')
    group.add_argument('--preview',action='store_true',help='Storyboard only; no speech')
    group.add_argument('--silent',action='store_true',help='Local MP4 without speech')
    group.add_argument('--upload',action='store_true',help='Send narrated Short privately to the configured channel')
    audio=parser.add_mutually_exclusive_group()
    audio.add_argument('--track',metavar='FILENAME',help='Select an MP3 by filename from $NF1_SHORTS_HOME/music (default ~/NF1-Oracle/music)')
    audio.add_argument('--no-music',action='store_true',help='Use narration alone instead of the automatic music mix')
    parser.add_argument('--redraw',action='store_true',help='Re-encode local pictures for the saved storyboard')
    parser.add_argument('--jobs',type=int,default=4,choices=range(1,13))
    try:run(parser.parse_args())
    except FileNotFoundError as exc:sys.exit(f'Missing file or executable: {exc.filename}')
    except (ValueError,BlockingIOError) as exc:
        if type(exc)==ValueError:sys.exit(str(exc))
        sys.exit('Check job lock and response format.')
    except Exception as exc:sys.exit(f'{type(exc).__name__}: check configuration, service access, and queue before retrying. HTTP status: {getattr(exc,"status_code",None)}')
