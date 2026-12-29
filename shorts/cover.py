"""The G01 opening: continuous flight, a readable cover, then the compact header."""
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import cv2 as cv
import numpy as np
from PIL import Image
from brand import stamp
from sky import letters, text


def ease(z):
    z=min(1.,max(0.,z))
    return z**3*(10+z*(-15+6*z))


@lru_cache(1)
def artwork(theme,question,lines):
    if not lines or ' '.join(lines)!=question:
        words=question.split()
        count=min(3, max(1,(len(question)+13)//14),len(words))
        def score(rows):
            widths=[letters(row,100,'Heavy').shape[1] for row in rows]
            return max(widths)+.18*(max(widths)-min(widths))
        def split(indices):
            return tuple(' '.join(words[a:b]) for a,b in zip((0,*indices),(*indices,len(words))))
        lines=min((split(i) for i in combinations(range(1,len(words)),count-1)),key=score)
    path=Path(__file__).resolve().parent/'assets'/f'sun-{theme}.png'
    logo=np.asarray(Image.open(path).convert('RGBA').resize((550,344),Image.Resampling.LANCZOS),dtype=np.float32)
    y,x=np.ogrid[:1920,:1080]
    shade=np.float32(.86*np.exp(-((x-524)/570)**4-((y-973)/565)**4))[:,:,None]
    size=next(n for n in range(122,23,-1) if max(letters(s,n,'Heavy').shape[1] for s in lines)<=875)
    return logo,shade,lines,size


def draw(bg,sec,cut,color):
    lead=cut['question_seconds']
    a=ease((sec-1.05)/.95)*ease(lead-sec)
    logo,shade,lines,size=artwork(cut['theme'],cut['question'],tuple(cut.get('cover_lines',())))
    card=np.uint8(bg*(1-shade)+np.float32([6,10,29])*shade)
    roi=card[445:789,249:799];alpha=logo[:,:,3:]/255
    roi[:]=roi*(1-alpha)+logo[:,:,:3]*alpha
    text(card,524,804,'Oracle',82,style='Bold')
    for n,s in enumerate(lines):
        text(card,524,979+n*127+(3-len(lines))*50,s,size,color if n==1 else (250,252,255),cap=882)
    if a>=1:return card
    header=bg.copy()
    stamp(header,color,compact=True)
    text(header,505,192,cut['question'],38,color,cap=840,style='Bold')
    im=cv.addWeighted(bg,1-a,card,a,0)
    weight=ease((1.78-sec)/.73)+ease((sec-lead+.73)/.73)
    im[:235]=cv.addWeighted(im[:235],1-weight,header[:235],weight,0)
    return im


def extract(video):
    cap=cv.VideoCapture(str(video))
    try:
        cap.set(cv.CAP_PROP_POS_FRAMES,90)
        ok,frame=cap.read()
        if not ok or not cv.imwrite(str(video.parent/'thumbnail.png'),frame):
            raise ValueError('Could not export cover frame')
    finally:
        cap.release()
