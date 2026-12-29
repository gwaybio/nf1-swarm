from retro01 import *
from validate import cv2
import tempfile

def frames(k):
 r,o,c,g,t,d,h=inputs(k);dest=base/k;dest.mkdir(parents=True,exist_ok=True);tempfile.tempdir=str(dest)
 path=o/f'Episode-{k}.mp4';cap=cv2.VideoCapture(str(path));fps=cap.get(cv2.CAP_PROP_FPS);count=cap.get(cv2.CAP_PROP_FRAME_COUNT);rows=[]
 try:
  require(cap.isOpened(),'open');timing=fps==30 and count==30*(t['question_seconds']+6*len(t['scenes']))
  for i,(num,ref) in enumerate(v.expected(c,g)):
   require(cap.set(cv2.CAP_PROP_POS_FRAMES,num),'seek');ok,a=cap.read();require(ok and a.shape==ref.shape and cap.get(cv2.CAP_PROP_POS_FRAMES)==num+1,'decode')
   regions=[('question',155,230)]
   if i:regions += [('heading',235,395),('diagram',1020,1210),('edge ID',1128,1166),('caption',1240,1470),('citation',1475,1560)]
   diff=cv2.absdiff(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),cv2.cvtColor(ref,cv2.COLOR_BGR2GRAY))
   scores={label:int(cv2.blur(diff[y:z],(12,12)).max()) for label,y,z in regions}
   rows.append(dict(scene=i,frame=num,scores=scores,failed=[l for l,n in scores.items() if n>=36]))
 finally:cap.release()
 require(h==inputs(k)[-1],'changed inputs');return dict(inputs=h,fps=fps,count=count,timing=timing,frames=rows)
def process(k):
 cv2.setNumThreads(1);a=frames(k);p=base/k/'frames.json'
 if sys.argv[1]=='check':require(a==get(p),'frame mismatch '+k)
 elif sys.argv[1]=='compute':save(p,a)
 print(k,a['timing'],[x['failed'] for x in a['frames']],flush=True)
if __name__=='__main__':
 with cf.ProcessPoolExecutor(2) as ex:list(ex.map(process,keys))
