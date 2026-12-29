"""Rotate resolved alpha-carbon traces; never interpolate structures or bridge gaps."""
from pathlib import Path
from functools import lru_cache
import numpy as np
import cv2 as cv


def switch(im,mode,q,alpha):
    """A schematic of the nucleotide on Ras, distinct from experimental traces."""
    from sky import sm,text,dot,ln,WHITE
    part=sm((q-1.7)/1.8) if mode=='release' else float(mode=='off')
    cyan=(99,232,251); gold=(255,219,116)
    layer=im.copy()
    if mode=='assay':
        text(layer,502,493,'How strongly each fragment helps Ras',39,WHITE)
        for y,name,w,color in [(625,'Unchanged fragment',640,cyan),(809,'Changed fragment  •  K1423Q',1.6,gold)]:
            text(layer,502,y-45,name,36,color)
            cv.rectangle(layer,(182,y),(822,y+39),(33,49,78),-1)
            cv.rectangle(layer,(182,y),(182+max(1,round(w*sm(q/1.25)))-1,y+39),color,-1)
        text(layer,502,944,'Relative activity in a lab test',30,WHITE,style='Bold')
        cv.addWeighted(layer,float(alpha),im,1-float(alpha),0,dst=im)
        return
    cv.ellipse(layer,(469,695),(292,183),0,0,360,(20,39,74),-1,cv.LINE_AA)
    cv.ellipse(layer,(469,695),(292,183),0,0,360,cyan,4,cv.LINE_AA)
    text(layer,469,595,'Ras',64,WHITE)
    ln(layer,(315,711),(553,711),cyan,8)
    ln(layer,(553,711),(661,711),tuple(int(v*(1-sm(part*5))) for v in cyan),7)
    dot(layer,(315,711),58,(55,81,124));text(layer,315,711,'G',48)
    for x,y in [(445,711),(553,711),(661+193*part,711-130*part)]:
        dot(layer,(x,y),40,gold);text(layer,x,y,'P',39,(27,33,60))
    text(layer,469,818,'GTP   •   ON' if part<.22 else 'GDP   •   OFF',40,cyan)
    if part>.75:text(layer,855,659,'Phosphate',30,gold,alpha=sm((part-.75)*4))
    text(layer,502,956,'Simplified view   •   P = phosphate',30,WHITE,style='Bold')
    cv.addWeighted(layer,float(alpha),im,1-float(alpha),0,dst=im)


def recruit(im,mode,q,alpha):
    from sky import text,sm,dot,ln
    layer=im.copy();ink=(18,29,53);blue=(99,232,251);orange=(255,157,107)
    text(layer,502,452,'Cell membrane',36)
    for x in range(133,884,25):
        y=543+5*np.sin(x/94+q)
        for sign in [-1,1]:
            ln(layer,(x,y),(x,y+sign*29),(102,138,188),4)
            dot(layer,(x,y+sign*29),10,(146,186,225))
    def protein(x,y,r,label,col):
        cv.ellipse(layer,(int(x),int(y)),(r,53),0,0,360,col,-1,cv.LINE_AA)
        text(layer,x,y,label,34,ink,cap=r*1.8)
    if mode=='lipid':
        ln(layer,(502,617),(502,540),(255,227,109),10)
        ln(layer,(502,540),(519,523),(255,227,109),10)
        protein(502,662,135,'SPRED1',blue)
        text(layer,502,803,'Gold: fatty attachment',38)
    elif mode=='interior':
        protein(270,815,110,'SPRED1 P415A',blue)
    elif mode not in ('alone','ras'):protein(271,635,100,'SPRED1' if mode!='variant' else 'SPRED1 T102R',blue)
    if mode in ('ras','both'):protein(775,635,83,'Ras',(255,227,109))
    if mode not in ('ras','lipid'):
        f=sm((q-.65)/2.4) if mode=='both' else 0
        protein(527+18*np.sin(q)*(1-f),815-165*f+6*np.cos(q),161,'Neurofibromin',orange)
    text(layer,502,951,'Inside the cell   •   Simplified view',30)
    cv.addWeighted(layer,float(alpha),im,1-float(alpha),0,dst=im)


@lru_cache(3)
def trace(code):
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
    if code not in ('7PGR','7PGT','6V65'):raise ValueError(code)
    from story import resolve_local
    cif = resolve_local(Path('structures') / (code + '.cif'))
    if not cif.exists():
        cif = Path(__file__).parent / 'structures' / (code + '.cif')
    data=MMCIF2Dict(str(cif))
    assert data['_entry.id']==[code] and data['_citation.pdbx_database_id_PubMed'][0]==('32697994' if code=='6V65' else '34707296')
    def col(k):return np.asarray(data['_atom_site.'+k])
    keep=col('label_atom_id')=='CA'
    xyz=np.stack([col('Cartn_'+c)[keep].astype(float) for c in 'xyz'],axis=1)
    chain=col('auth_asym_id')[keep];seq=col('auth_seq_id')[keep].astype(int)
    contiguous=(chain[:-1]==chain[1:]) & (np.diff(seq)==1) & (np.linalg.norm(np.diff(xyz,axis=0),axis=1)<4.5)
    if code=='6V65':
        assert set(chain)=={'A','B','C'}
        z=xyz[chain=='C'].mean(0)-xyz[chain=='A'].mean(0);z/=np.linalg.norm(z)
        x=np.cross(z,[0,0,1]);x/=np.linalg.norm(x)
        coords=xyz@np.stack((x,np.cross(z,x),z),axis=1)
        coords-=np.mean([coords.max(0),coords.min(0)],axis=0)
        scale=min(149/abs(coords[:,2]).max(),80/np.linalg.norm(coords[:,:2],axis=1).max())
        return coords*scale,chain,np.flatnonzero(contiguous),None
    assert set(chain)=={'N','F'}
    return xyz-[350,348,350],chain,np.flatnonzero(contiguous),np.flatnonzero((seq==1276)&(chain=='N')).item()


def draw(layer,code,t,show_site):
    xyz,chain,idx,site=trace(code)
    a=.6*np.sin(t*.45)+.24
    x,y,z=xyz.T
    depth=x*np.cos(a)+y*np.sin(a)
    uv=np.stack((z,x*np.sin(a)-y*np.cos(a)),axis=1)*2.62+[492,350]
    coords=np.int32(np.rint(uv*16))
    segments=np.stack([coords[idx],coords[idx+1]],axis=1)
    bins=np.clip(((depth[idx]+85)/9).astype(int),0,18)
    colors=[('A',(99,232,251)),('B',(255,157,107)),('C',(255,227,109))] if code=='6V65' else [('F',(52,215,242)),('N',(255,142,92))]
    for n in range(19):
        for c,color in colors:
            paths=segments[(bins==n)&(chain[idx]==c)]
            if not len(paths):continue
            rgb=tuple(int(v*(.32+.035*n)) for v in color)
            cv.polylines(layer,paths,False,(6,15,31),8,cv.LINE_AA,4)
            cv.polylines(layer,paths,False,rgb,5,cv.LINE_AA,4)
            cv.polylines(layer,paths,False,tuple(min(255,v+38) for v in rgb),1,cv.LINE_AA,4)
    if show_site:
        p=tuple(np.int32(uv[site]));cv.circle(layer,p,19,(255,242,126),3,cv.LINE_AA);cv.circle(layer,p,7,(255,252,184),-1,cv.LINE_AA)
