"""Opt-in local geometry diagnostic. Does not read the rendered cockpit."""
import ctypes as ct
import json
from pathlib import Path
import struct
import time

import numpy as np

from reshade5 import Reader, open_map, view, close, unmap
from atlas35 import trace, sheet, matches

ITEM = 32 + 32768 + 4096 + 14*4100 + 160
SIZE = 144 + ITEM * 64


def decode(vertices, indices, stride, index_size, count):
    """Recover triangle vertices with verified bounds. Never infer missing indices."""
    if not stride or len(vertices) % stride or not 0 < count <= 2048:
        return None
    if index_size not in (0, 2, 4) or len(indices) != count * index_size:
        return None
    idx = np.frombuffer(indices, "<u%d" % index_size) if index_size else np.arange(count)
    if idx.max() >= len(vertices) // stride:
        return None
    return np.frombuffer(vertices, "u1").reshape(-1,stride)[idx]


def quads(tris, offset=0):
    """Test a float2 position hypothesis for a triangle list, without assigning bearings."""
    if tris is None or len(tris)%6 or offset+8>tris.shape[1]:
        return []
    xy=tris[:,offset:offset+8].copy().view('<f4').reshape(-1,6,2).astype(float)
    if not np.isfinite(xy).all() or np.abs(xy).max()>1e5:
        return []
    centers=[]
    for item in xy:
        pts=np.unique(item,axis=0)
        if len(pts)!=4:return []
        span=np.ptp(pts,axis=0)
        if min(span)<1e-8:return []
        center=pts.mean(axis=0)
        if not np.allclose(pts[0]+pts[-1],pts[1]+pts[2],rtol=1e-5,atol=1e-7):
            return []
        centers.append(center.tolist())
    return centers


def inspect(pid,refs):
    """Read one trace. Only the two material summaries are sent to the native side."""
    handle=open_map(6,False,f"Local\\GlassPad-Symbols43-{pid}")
    if not handle:raise RuntimeError('V43 add-on is not loaded')
    try:base=view(handle,6,0,0,SIZE+3024)
    finally:close(handle)
    if not base:raise OSError('Cannot open symbol trace')
    try:
        if ct.c_uint32.from_address(base).value!=0x39525752:raise ValueError("Wrong trace version")
        raw=b''.join(bytes(a) for a in refs.values())
        if len(raw)!=128:raise ValueError('Expected two material signatures')
        with Reader(pid) as reader:
            if ct.c_uint32.from_address(reader.base+24).value:raise RuntimeError('Trace busy')
            ct.memmove(base+16,raw,128)
            info,rows=trace(reader,base+SIZE)
            ack=ct.c_uint32.from_address(reader.base+28).value
            _,seq,n,ignored=struct.unpack('<4I',ct.string_at(base,16))
            if not ack or ack!=seq or n>64:raise RuntimeError('Trace changed')
            report=dict(info,skipped=ignored,materials=[],geometry=[])
            names=list(refs)
            for row in rows:
                for name in matches(row[-1],refs):
                    report['materials'].append(dict(name=name,target=row[2],bind=row[3],
                        width=row[4],height=row[5],format=row[6],draws=row[7]))
            for i in range(n):
                p=base+144+i*ITEM
                role,count,stride,isize,vb,ib,instances,topology=struct.unpack('<8I',ct.string_at(p,32))
                if role>=2 or vb>32768 or ib>4096 or not 0<stride<=256:continue
                tris=decode(ct.string_at(p+32,vb),ct.string_at(p+32+32768,ib),stride,isize,count)
                candidates={}
                if topology==4 and instances==1 and tris is not None:
                    for offset in ([12] if stride==20 else [8]):
                        points=quads(tris,offset)
                        if points:candidates[str(offset)]=points
                start=p+32+32768+4096
                sizes=struct.unpack('<14I',ct.string_at(start,56))
                vs={str(k):ct.string_at(start+56+k*4096,n).hex() for k,n in enumerate(sizes[:1]) if 0<n<=4096}
                report['geometry'].append(dict(sheet=names[role],count=count,stride=stride,
                    indexed=bool(isize),instances=instances,topology=topology,valid=tris is not None,
                    vs=vs,possible_centers=candidates))
            if ct.c_uint32.from_address(base+4).value!=seq:raise RuntimeError("Trace changed")
            return report
    finally:unmap(base)


def local_refs(folder):
    """Read the user's two F-16C material sheets locally. No DCS assets are distributed."""
    root=folder.parent/'Mods/aircraft/F-16C/Cockpit/IndicationResources/RWR'
    return {k:sheet(root/(k+'.tga')) for k in ('font_RWR','indication_RWR')}
