"""One-frame RWR destination trace. Only static source alpha summaries and
draw destination metadata cross the diagnostic interface. Never read the scene.
"""
import ctypes as ct
from pathlib import Path
import struct,time,subprocess
import numpy as np
from reshade33 import Reader,Target

OFFSET=416+128*100
HEADER=struct.Struct("<6I")
ROW=struct.Struct("<9I64s")
TAG=0x35525752

def sheet(path):
    """Load the installed 32-bit uncompressed TGA alpha locally, respecting orientation."""
    data=Path(path).read_bytes()
    if data[1:3]!=bytes([0,2]) or struct.unpack_from("<HHB",data,12)!=(512,512,32):
        raise ValueError("Unexpected material format")
    image=np.frombuffer(data,dtype=np.uint8,count=512*512*4,offset=18+data[0]).reshape(512,512,4)
    alpha=image[:,:,3]
    if not data[17]&32:alpha=alpha[::-1]
    if data[17]&16:alpha=alpha[:,::-1]
    return alpha[::2,::2].reshape(8,32,8,32).mean((1,3)).astype('u1').flatten()

def matches(sig,refs):
    """Strictly compare every cell including empty cells. Never match on file size alone."""
    if not any(sig):return []
    cells=np.frombuffer(sig,np.uint8).reshape(8,8).astype('f')
    return [label for label,ref in refs.items()
            if min(np.abs(cells-r).mean() for r in (ref.reshape(8,8),ref.reshape(8,8)[::-1]))<=1.5]

def trace(reader):
    """Arm one frame only. A stock V4 producer never receives a request."""
    req,ack=(ct.c_uint32*2).from_address(reader.base+24)
    if req:raise RuntimeError("Trace busy")
    for _ in range(60):
        reader.pulse()
        if ct.c_uint32.from_address(reader.base+OFFSET).value==TAG:break
        time.sleep(.02)
    else:raise RuntimeError("This producer lacks the draw trace")
    control=(ct.c_uint32*2).from_address(reader.base+24)
    key=(control[1]+1)&0x7fffffff or 1
    control[0]=key
    try:
        for _ in range(150):
            reader.pulse()
            if control[1]==key:
                data=ct.string_at(reader.base+OFFSET,HEADER.size+ROW.size*30)
                tag,n,draws,dropped,pending,ignored=HEADER.unpack_from(data)
                if tag!=TAG or n>30 or control[1]!=key:raise ValueError("Invalid trace")
                return dict(draws=draws,dropped=dropped,pending=pending,otherFormats=ignored),[
                    ROW.unpack_from(data,HEADER.size+i*ROW.size) for i in range(n)]
            time.sleep(.013)
        raise TimeoutError("No trace acknowledgement")
    finally:
        if control[0]==key:control[0]=0
