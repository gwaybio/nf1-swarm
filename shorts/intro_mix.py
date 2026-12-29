"""Mix licensed local tracks under narration, preserving voice-only masters."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import numpy as np


from story import DATA_HOME, resolve_local

ROOT = Path(__file__).resolve().parent
LIBRARY = resolve_local('music')
DEST = DATA_HOME / 'delivery' / 'intro-music'
TRACKS = {
    '02': ('revisions/frequency-v4/queue/how-common-is-nf1-fc7a6f885b', 'Patrick Patrikios - The Awakening', 8),
    '11': ('queue/can-surgery-remove-a-plexiform-neurofibroma-91750b3db7', 'Gentle Souls - Spiritual Awakening Drift', 42),
    '12': ('queue/what-did-a-selumetinib-trial-find-2c59146d74', 'Yoga Meditation Music - Rise to Triumph', 50),
}


def choose(key, requested=None):
    tracks = sorted(p for p in LIBRARY.glob('*') if p.is_file() and not p.is_symlink()
                    and p.suffix.lower()=='.mp3' and not p.name.startswith('.'))
    if requested is not None:
        for track in tracks:
            if track.name == requested:
                return track
        raise ValueError(f'No such MP3 in {LIBRARY}: {requested}')
    if not tracks:
        raise ValueError(f'Add a licensed MP3 to {LIBRARY} or pass --no-music.')
    return max(tracks, key=lambda p: hashlib.sha256((key+'\0'+p.name).encode()).digest())


def decode(path, start=0, loop=False, seconds=30):
    repeat = ['-stream_loop','-1'] if loop else []
    # Seek only once, then count samples across MP3 loop timestamp resets.
    seek = [] if loop else ['-ss',str(start)]
    trim = ['-af',f'asetpts=N/SR/TB,atrim=start={start},aresample=48000,atrim=end_sample={int(seconds*48000)},asetpts=N/SR/TB'] if loop else []
    pcm = sp.check_output(['ffmpeg','-v','error','-xerror',*repeat,*seek,'-i',path,'-vn',*trim,'-t',str(seconds),'-f','f32le','-ar','48000','-ac','2','-'])
    return np.frombuffer(pcm,np.float32).reshape(seconds*48000,2)


def rms(x):
    return np.sqrt(np.mean(x**2))


def mix(key):
    import oracle
    folder, song, offset = TRACKS[key]
    job = ROOT / folder
    src = job / 'out/short'
    dest = DEST / key
    dest.mkdir(parents=True,exist_ok=True)
    if (job/'upload.json').exists():
        raise ValueError('Already delivered or pending')
    track = choose(key, song+'.mp3')
    mix_track(src, dest, track, offset, oracle.verify, folder)
    for file in ['metadata.json','captions.srt','description.txt','sources.txt']:
        (dest/file).write_bytes((src/file).read_bytes())


def mix_track(src, dest, track, offset, verify, folder, seconds=30):
    voice = decode(src/'voice.mp4',seconds=seconds)
    # The final second leads directly into the opening sample across replay.
    raw = decode(track,offset,loop=True,seconds=seconds+1)
    music = raw[48000:].copy()
    angle = np.linspace(0,np.pi/2,48000)[:,None]
    music[-48000:] = music[-48000:]*np.cos(angle) + raw[:48000]*np.sin(angle)
    if not np.isfinite(music).all() or rms(music)<1e-6:
        raise ValueError(f'No usable music in {track.name}')
    # 20 ms speech activity, softened with a 200 ms attack/release window.
    active = np.max(abs(voice.reshape(-1,1920)),axis=1) > .025
    duck = np.convolve(np.convolve(active.astype(float),np.ones(12),'same').clip(0,1),np.ones(10)/10,'same')
    level = np.interp(np.arange(len(voice)),np.arange(len(duck))*960,duck)
    bed = music * (rms(voice)/rms(music)) * 10**((-13-6*level[:,None])/20)

    audio = voice+bed
    audio *= min(1,.84/abs(audio).max())
    tmp = dest/'mix.tmp.mp4'
    sp.run(['ffmpeg','-y','-v','error','-i',src/'voice.mp4','-f','f32le','-ar','48000','-ac','2','-i','pipe:0','-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','192k','-movflags','+faststart',tmp],input=audio.astype('f4').tobytes(),check=True)
    verify(tmp,True,seconds=seconds)
    check=decode(tmp,seconds=seconds)
    assert np.corrcoef(check.ravel(),audio.ravel())[0,1]>.98 and np.max(abs(check))<1
    def image_hash(file):
        return sp.check_output(['ffmpeg','-v','error','-i',file,'-map','0:v','-c','copy','-f','hash','-'])
    assert image_hash(src/'voice.mp4')==image_hash(tmp)
    target=tmp.replace(dest/'short.mp4')
    record=dict(folder=folder,track=track.name,offset=offset,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),music_relative_db=round(float(20*np.log10(rms(bed)/rms(voice))),2))
    (dest/'mix.json').write_text(json.dumps(record,indent=2))
    print('Music:',track.name, '→',target)
    return target


if __name__=='__main__':
    os.umask(0o077)
    for k in sys.argv[1:] or TRACKS:
        mix(k)
