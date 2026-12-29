"""No music or fallback voice. Cache ElevenLabs scenes separately by voice, model and line."""
import hashlib
import os
import re
import subprocess as sp
from pathlib import Path

from story import DATA_HOME, LEGACY_HOME, resolve_local

ROOT=Path(__file__).resolve().parent

def clock(ms):
    return f'00:{ms//60000:02}:{ms//1000%60:02},{ms%1000:03}'


def speak(lines,*,cache_only=False):
    from dotenv import load_dotenv
    load_dotenv(resolve_local('.env'),interpolate=False)
    if not os.getenv('ELEVENLABS_API_KEY'):
        raise ValueError(f'Configure ElevenLabs in {DATA_HOME}/.env or {LEGACY_HOME}/.env')
    from elevenlabs import ElevenLabs
    client=ElevenLabs()
    model=os.getenv('ELEVENLABS_MODEL_ID','eleven_v4')
    voice=os.getenv('ELEVENLABS_VOICE_ID','JBFqnCBsd6RMkjVDRZzb')
    cache=DATA_HOME/'cache'/'speech';cache.mkdir(parents=True,exist_ok=True)
    legacy_cache=LEGACY_HOME/'cache'/'speech'
    paths=[]
    for line in lines:
        text=re.sub(r'\bNF1\b','N F one',line)
        name=hashlib.sha256(repr((model,voice,text)).encode()).hexdigest()
        path=cache/(name+'.mp3')
        legacy_path=legacy_cache/(name+'.mp3')
        if not path.exists() and legacy_path.exists():
            path=legacy_path
        if not path.exists():
            if cache_only:raise ValueError('Missing cached speech; no new narration requested')
            data=b''.join(client.text_to_speech.convert(text=text,voice_id=voice,model_id=model,output_format='mp3_44100_128'))
            if not data:raise ValueError('Empty ElevenLabs response')
            tmp=path.with_suffix('.part');tmp.write_bytes(data)
            sp.run(['ffmpeg','-v','error','-xerror','-i',tmp,'-f','null','-'],check=True)
            tmp.replace(path)
        paths.append(path)
    return paths


def question_first(cut):
    question=' '.join(cut['question'].split())
    if not question.endswith('?'):question+='?'
    if not cut.get('cover_intro'):
        cut['question_seconds']=max(5,cut.get('question_seconds',4)+1)
    cut.update(question=question,question_header=True,smooth_intro=True,cover_intro=True)
    return [question]+[' '.join(s['copy'].split()) for s in cut['scenes']]


def prepare_voice(dest,lines,clips,shots,question_seconds=0):
    import numpy as np
    if not lines or len(clips)!=len(lines):raise ValueError('One clip per six-second scene required')
    pcm=bytearray();subs=[]
    for i,(line,clip) in enumerate(zip(lines,clips,strict=True)):
        def decode(rate):
            return sp.check_output(['ffmpeg','-v','error','-i',clip,'-af',f'atempo={rate}','-f','s16le','-ar','48000','-ac','1','-'])
        opening=bool(question_seconds and i==0)
        slot=question_seconds*1000 if opening else 6000
        pause=600 if opening and question_seconds>=5 else 0
        tail=400 if pause else 0
        data=decode(1);speed=len(data)/(96*(slot-pause-tail-270 if opening else 5450))
        if speed>1.24:raise ValueError(f'Shorten narration for scene {i+1}.')
        if speed>1:data=decode(speed)
        if not 96*250<len(data)<96*(slot-200-pause-tail):raise ValueError('Check clip timing')
        samples=np.frombuffer(data,dtype='<i2').astype(float)
        energy=np.sqrt(np.mean(samples[:len(samples)//480*480].reshape(-1,480)**2,axis=1))
        active=np.flatnonzero(energy>max(25,energy.max()*.025))
        if not len(active):raise ValueError('Silent scene')
        onset=200+pause+int(active[0])*10
        if shots is not None and not opening:shots[i-int(bool(question_seconds))]['speech_start']=onset/1000
        base=len(pcm)//96
        subs.append(f'{i+1}\n{clock(base+onset)} --> {clock(base+slot-tail-(30 if opening else 190))}\n{line}\n')
        pcm.extend((bytes((200+pause)*96)+data).ljust(slot*96,b'\0'))
    (dest/'captions.srt').write_text('\n'.join(subs))
    return pcm


def mix(dest,lines,clips,pcm=None):
    if pcm is None:pcm=prepare_voice(dest,lines,clips,None)
    tmp=dest/'mix.tmp.mp4'
    sp.run(['ffmpeg','-v','error','-y','-i',dest/'silent.mp4','-f','s16le','-ar','48000','-ac','1','-i','pipe:0','-map','0:v','-map','1:a','-c:v','copy','-af','loudnorm=I=-16:TP=-1.5:LRA=9','-ar','48000','-c:a','aac','-b:a','160k','-movflags','+faststart',tmp],input=pcm,check=True)
    return tmp.replace(dest/'voice.mp4')
