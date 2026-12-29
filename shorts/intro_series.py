"""Rebuild the local intro series from existing narration and approved clips."""
import json
import hashlib
import shutil
from intro_mix import TRACKS, ROOT, DEST, choose, mix_track
import oracle

# Keep the pre-approved 02, 11 and 12 excerpts. Vary passages elsewhere.
_, a, _ = TRACKS['02']
_, b, _ = TRACKS['11']
_, c, _ = TRACKS['12']
SERIES = {
 '01':('queue/what-is-nf1-e5669ac020',c,16),
 '02':TRACKS['02'],
 '03':('queue/what-are-some-signs-of-nf1-f7622e563d',b,20),
 '04':('queue/how-common-are-caf-au-lait-spots-in-nf1-df1c92c1a4',c,34),
 '05':('queue/what-are-lisch-nodules-d51e1d1d91',a,17),
 '06':('queue/how-can-nf1-affect-the-spine-a77fe8ad6b',b,72),
 '07':('queue/how-can-nf1-affect-learning-ec11316bf4',a,34),
 '08':('queue/what-is-a-cutaneous-neurofibroma-b6b14ec618',b,113),
 '09':('queue/what-does-neurofibromin-do-709b2244b3',c,66),
 '10':('queue/what-is-nf1-haploinsufficiency-2620721753',a,49),
 '11':TRACKS['11'], '12':TRACKS['12']}
PUBLIC={'01','08','09'}
REMAKES={'03','04','05','06','07','10'}

if __name__=='__main__':
    for key,(folder,song,start) in SERIES.items():
        src=ROOT/folder/'out/short';dest=DEST/key;dest.mkdir(exist_ok=True)
        track=choose(key,song+'.mp3')
        if not (dest/'short.mp4').exists():
            mix_track(src,dest,track,start,oracle.verify,folder)
        record=json.loads((dest/'mix.json').read_text())
        assert record['folder']==folder and record['track'] in (song,track.name) and record['offset']==start
        assert hashlib.sha256((dest/'short.mp4').read_bytes()).hexdigest()==record['sha256']
        for f in ['metadata.json','captions.srt','description.txt','sources.txt']:
            if not (dest/f).exists():shutil.copyfile(src/f,dest/f)
            assert (src/f).read_bytes()==(dest/f).read_bytes()
        print(key,song,record['music_relative_db'],flush=True)
