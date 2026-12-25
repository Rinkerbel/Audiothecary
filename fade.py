"""Throwaway, from the root of the repo: python fade.py <last book file> <other files...>. Only reads."""
import sys, time; sys.path[:0]=[".","tests","tools"]
from pathlib import Path
from converter.audio import pauses, chapter_fit
from converter.audio.engine import read_book, find_tools
T=find_tools()
real=pauses._without_fading
def both(book,a,b):
    levels=pauses.loudness(pauses.sound(book,a,b,T))
    pauses._without_fading=lambda l,s,e,m,k:(s,e); old=pauses.in_levels(levels,a)
    pauses._without_fading=real; new=pauses.in_levels(levels,a)
    return levels,old,new
def show(ps,d): return " ".join(f"{p.start-d:.1f}..{p.end-d:.1f}" for p in ps)
for number,name in enumerate(sys.argv[1:]):
    book=read_book(Path(name),T); d=book.duration; t=time.time()
    if number==0:
        levels,old,new=both(book,(d//600)*600 if d%600>200 else d-600,d); a=d-len(levels)*pauses.SECONDS
        print("quiet_below",round(pauses.quiet_below(levels),1)); 
        print("chapters near the end", [(round(s-d,2),n) for s,n in book.chapters if s>d-1200])
        print("mean level per second, last 200 s:", [round(sum(levels[i:i+50])/50) for i in range(len(levels)-10000,len(levels),50)])
        print("old pauses, seconds from the end:",show([p for p in old if p.end>d-200],d)); print("new:",show([p for p in new if p.end>d-200],d))
    olds,news=[],[]
    for a in range(0,int(d),600):
        l,o,n=both(book,a,min(d,a+600)); olds+=o; news+=n
    pairs=list(zip(olds,news)); changed=[(o,n) for o,n in pairs if o!=n]
    starts=[s for s,_ in book.chapters]
    def off(ps): return [min((abs(p.mark-s) for p in ps if p.length>=.7),default=99) for s in starts[1:]]
    print("==",number,"hours",round(d/3600,1),"pauses",len(olds),len(news),"long",sum(o.length>=.7 for o in olds),"changed",len(changed),"mark moved >0.1s",sum(abs(o.mark-n.mark)>.1 for o,n in changed),"took",round(time.time()-t))
    print("  chapter starts: distance to the nearest mark, median/within 0.6: old",sorted(off(olds))[len(starts)//2-1] if len(starts)>2 else "",sum(x<.6 for x in off(olds)),"new",sum(x<.6 for x in off(news)),"of",len(starts)-1)
    print("  changed (start end -> start end, how many seconds from the nearest chapter start):",[(round(o.start,1),round(o.end,1),round(n.start,1),round(n.end,1),round(min(abs(s-o.end) for s in starts),1)) for o,n in changed][:40])
    for label,ps in (("old",olds),("new",news)):
        r=chapter_fit.snap(starts,ps,d); print("  snap",label,"fits",r.fits,"moved >0.5:",[(i+1,round(b-a,1),"END" if d-b<5 else "") for i,(a,b) in enumerate(zip(starts,r.starts)) if abs(a-b)>.5][:25])
