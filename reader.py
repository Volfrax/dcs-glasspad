"""Read the lab add-on's PID-specific map. Does not create a map or open a game process."""
import ctypes as ct
from ctypes import wintypes as wt
import struct
import sys
import time
from pathlib import Path

import numpy as np
import reshade33 as catalog_api
if not getattr(sys, "frozen", False):
    import cv2

HERE=Path(__file__).resolve().parent

from backend.viewport_stream import encode_bgra_to_png

API=ct.WinDLL('kernel32',use_last_error=True)
def bind(name, result, *args):
    fn=getattr(API,name)
    fn.argtypes=args
    fn.restype=result
    return fn
open_map=bind('OpenFileMappingW',wt.HANDLE,wt.DWORD,wt.BOOL,wt.LPCWSTR)
view=bind('MapViewOfFile',ct.c_void_p,wt.HANDLE,wt.DWORD,wt.DWORD,wt.DWORD,ct.c_size_t)
unmap=bind('UnmapViewOfFile',wt.BOOL,ct.c_void_p)
close=bind('CloseHandle',wt.BOOL,wt.HANDLE)
ticks=bind('GetTickCount',wt.DWORD)
BASE=16384
STRIDE=2048*2048*8
MAGIC=0x47503233
HEADER=struct.Struct('<24I')
ENTRY=struct.Struct('<4I64s')

class Unavailable(Exception):
    pass

def _float_table(bits):
    """Precompute the original half-float conversion for every channel code."""
    codes = np.arange(1 << bits, dtype='<u2')
    values = (codes << (15 - bits)).view('<f2').astype(np.float32)
    return (np.nan_to_num(values).clip(0, 1) * 255).astype(np.uint8)


_BLUE, _RG = _float_table(10), _float_table(11)


def unpack(raw,n,fmt):
    """Convert DXGI byte layout to top-down BGRA. Alpha is ignored by GlassPad."""
    if fmt==10:
        floats=np.frombuffer(raw,"<f2").reshape(n,n,4).astype(np.float32)
        np.nan_to_num(floats,copy=False)
        np.clip(floats,0,1,out=floats)
        return cv2.cvtColor((floats*255+0.5).astype(np.uint8),cv2.COLOR_RGBA2BGRA)
    if fmt in (87,88,90,91,92,93):
        return np.frombuffer(raw,np.uint8).reshape(n,n,4)
    if fmt in (27,28,29):
        # Reorder channels without a Python pixel loop.
        src=np.frombuffer(raw,np.uint8).reshape(n,n,4)
        out=np.empty_like(src)
        out[:,:,0]=src[:,:,2]
        out[:,:,1]=src[:,:,1]
        out[:,:,2]=src[:,:,0]
        out[:,:,3]=255
        return out
    a=np.frombuffer(raw,'<u4').reshape(n,n)
    out=np.empty((n,n,4),np.uint8)
    if fmt==24:
        for plane,shift in enumerate((20,10,0)):
            out[:,:,plane]=(((a>>shift)&1023)*255+511)//1023
    elif fmt==26:
        out[:, :, 0] = _BLUE[a >> 22]
        out[:, :, 1] = _RG[(a >> 11) & 2047]
        out[:, :, 2] = _RG[a & 2047]
    else:
        raise Unavailable(f"Unsupported DXGI format {fmt}")
    out[:,:,3]=255
    return out

def pack(images,sharpen=False):
    """Recompose tiles at the largest native size. No sharpening by default."""
    n=max(im.shape[0] for im in images)
    out=np.empty((3,n,n,4),np.uint8)
    for i,im in enumerate(images):
        tile=im if n==im.shape[0] else cv2.resize(im,(n,n),interpolation=cv2.INTER_LINEAR)
        if sharpen and i<2:
            # Optional mild local contrast, only on the two MFDs.
            blur=cv2.GaussianBlur(tile,(3,3),.85)
            cv2.addWeighted(tile,1.28,blur,-.28,0,dst=out[i])
        else:
            out[i]=tile
    if len(images)==1:raise ValueError("Single samples must not be routed into the panel")
    if len(images)==2:
        out[2].fill(0)
        scale=n/620
        cv2.putText(out[2],"NO EHSI",(int(.30*n),int(.52*n)),cv2.FONT_HERSHEY_DUPLEX,
                    scale,(151,166,178,255),max(1,int(scale*2)),cv2.LINE_AA)
    return encode_bgra_to_png(n,n*3,out.tobytes())

class Reader:
    def __init__(self,pid):
        self.key=f'Local\\Volfrax-GlassPad-23-{int(pid)}'
        h=open_map(6,False,self.key)
        if not h:raise ct.WinError(ct.get_last_error())
        try:self.base=view(h,6,0,0,BASE+3*STRIDE)
        finally:close(h)
        if not self.base:raise ct.WinError(ct.get_last_error())
        self.last=None
        if self.word(0)!=MAGIC or self.word(1)!=3:
            self.close()
            raise Unavailable("Unknown mapping")
        self.pulse()
    def word(self,i,value=None):
        cell=ct.c_uint32.from_address(self.base+4*i)
        if value is not None: cell.value=value
        return cell.value
    def pulse(self):
        self.word(3,ticks())
    def close(self):
        if self.base:
            unmap(self.base)
            self.base=None
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def catalog(self):
        self.pulse()
        for _ in range(8):
            seq=self.word(2)
            if not seq%2:
                buf=ct.string_at(self.base,BASE)
                if seq==self.word(2):
                    hd=HEADER.unpack_from(buf)
                    if hd[0]!=MAGIC:raise Unavailable('Producer closed')
                    entries=[]
                    for i in range(min(hd[17],128)):
                        *meta,name=ENTRY.unpack_from(buf,128+i*80)
                        entries.append((*meta,name.split(b'\0',1)[0].decode('utf8','replace')))
                    return hd,sorted(entries)
            time.sleep(.001)
        raise Unavailable("Busy")
    def select(self,ids):
        if len(ids) not in (1,2,3) or (any(ids) and (len(set(ids))!=len(ids) or not all(ids))):
            raise ValueError('Need 1, 2 or 3 different IDs, or 0 0 0 for exact names')
        if any(ids) and not set(ids).issubset(x[0] for x in self.catalog()[1]):
            raise ValueError('Inactive selection')
        self.pulse()
        ids=list(ids)+[0xffffffff]*(3-len(ids))
        config=((self.word(22)+2)&0xfffffffe) or 2
        self.word(22,config-1)
        for i,v in enumerate(ids):self.word(4+i,v)
        self.word(22,config)
        self.last=None
    def read(self):
        self.pulse()
        for _ in range(5):
            hd=HEADER.unpack(ct.string_at(self.base,96))
            if hd[2]%2:
                time.sleep(.001)
                continue
            if hd[0]!=MAGIC:raise Unavailable('Producer closed')
            if hd[22]!=hd[23] or hd[22]%2 or not hd[16] or hd[21]:
                raise Unavailable('Waiting for matched render targets')
            if (ticks()-hd[16])&0xffffffff > 350:
                raise Unavailable('Texture timeout')
            if self.last==hd[19]:return None
            count=1 if hd[5]==0xffffffff else (2 if hd[6]==0xffffffff else 3)
            sizes=hd[10:10+count]
            selected=hd[7:7+count]
            if not all(128<=n<=2048 for n in sizes) or 0 in selected or len(set(selected))!=count or (hd[4] and hd[4:4+count]!=selected):
                raise Unavailable('Invalid instrument header')
            raw=[ct.string_at(self.base+BASE+i*STRIDE,n*n*(8 if hd[13+i]==10 else 4)) for i,n in enumerate(sizes)]
            if hd[2]!=self.word(2) or hd[22]!=self.word(22):continue
            self.last=hd[19]
            return [unpack(b,n,f) for b,n,f in zip(raw,sizes,hd[13:16])]
        return None
