"""Decode F-16C symbols only where the local geometry has a usable reference."""
import math
import numpy as np

# Cells verified against simultaneous F-16 cockpit exports. Unknown glyphs
# remain unplaced rather than guessing their identity from draw order.
CODES={(4,8):'15',(4,9):'16',(5,12):'29',(18,6):'E3',(8,3):'50'}

def glyph(draw):
    return tuple(int(x*7)+7*int(y*7) for x,y in draw['possible_centers'].get('12',[]))

class Snapshot(list):
    """Keep reticle-relative overlays independent of the text list."""
    def __init__(self):
        super().__init__()
        self.overlays=[]

def outline(draw):
    if draw['sheet']!='indication_RWR':return None
    coords=draw['possible_centers'].get('12',[])
    if len(coords)!=1:return None
    u,v=coords[0]
    for kind,cx,cy in [('diamond',.25,.235),('circle',.74,.75),('square',.245,.73)]:
        if abs(u-cx)<.045 and abs(v-cy)<.045:return kind
    return None

def decode(report):
    draws=report['geometry']
    if not 4<=len(draws)<=64 or report.get('skipped'):return []
    if any(not d['valid'] or d['instances']!=1 or d['stride']!=20 for d in draws):return []
    if any(glyph(d) not in ((18,),(19,)) for d in draws[-4:]):return []
    if any(d['sheet']!='indication_RWR' for d in draws[-4:]):return []
    if 'varying' in report:
        field=lambda k:report['varying']['0.'+str(k)]
        m=np.array([field(i) for i in [1,2,3,5,6,7,13,14,15]]).T.reshape(-1,3,3)
    else:
        raw=[bytes.fromhex(d['vs'].get('0','')) for d in draws]
        if any(len(b)<64 for b in raw):return []
        m=np.stack([np.frombuffer(b,'<f4',16) for b in raw]).astype(float).reshape(-1,4,4)[:,[0,1,3],1:]
    if not np.isfinite(m).all():return []
    # Express translations in the instrument plane to remove camera projection.
    basis=m[0,:,:2][:,::-1]
    if np.linalg.cond(basis)>100:return []
    xy=(m[:,:,2]-m[-1,:,2])@np.linalg.pinv(basis).T*1000
    # Locate opposing arms even when the missing/rotated arm changes.
    arms=xy[-4:]
    distances=np.linalg.norm(arms[:,None]-arms[None,:],axis=2)
    center=arms.mean(axis=0)
    if not np.allclose(distances.max(axis=1),12.64,atol=.8):return []
    if not np.allclose(np.linalg.norm(arms-center,axis=1),6.32,atol=.7):return []

    marks=[p for p,d in zip(xy,draws) if d['sheet']=='indication_RWR' and glyph(d)==(8,)]
    # Retain the exact relative placement of the air emitter caret.
    carets=[p for p,d in zip(xy,draws) if d['sheet']=='indication_RWR' and glyph(d)==(4,)]
    result=Snapshot()
    for p,d in zip(xy,draws):
        kind=outline(d)
        if not kind:continue
        x,y=(p-center)*2.75
        if math.hypot(x,y)<=115:
            result.overlays.append(dict(kind=kind,x=float(x),y=float(-y)))
    for p,d in zip(xy,draws):
        if d['sheet']!='font_RWR':continue
        code=CODES.get(glyph(d))
        x,y=p-center
        if not code or not 0.1<math.hypot(x,y)<42:continue
        result.append(dict(code=code,az=math.atan2(x,y),radius=math.hypot(x,y)*2.75,
            caret=next((float((q[1]-p[1])*2.75) for q in carets if abs(q[0]-p[0])<.06 and 2<q[1]-p[1]<5.5),None),
            primary=any(np.linalg.norm(p-q)<.1 for q in marks)))
    return result

def apply(state,tracks):
    """Use the visible instrument snapshot even when the helmet has no bearing."""
    if state.get('rwrSource') not in ('hmd','empty','unavailable') or not isinstance(tracks,Snapshot):return
    labels=state.get('rwr') or []
    left=list(labels.values() if isinstance(labels,dict) else labels)
    chosen=[]
    for track in sorted(tracks,key=lambda t:not t['primary']):
        if track['code'] in left:
            left.remove(track['code'])
            chosen.append(track)
    # Never make a helmet primary reappear in the off phase of a drawn alert.
    state['rwrOverlays']=tracks.overlays
    state['contacts']=chosen
    state['rwrGeometry']=True
