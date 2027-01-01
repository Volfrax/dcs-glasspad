"""Portable single-player GlassPad. Does not launch DCS or modify its shortcuts."""
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timezone
import sys, os, time, re, json, subprocess, socket, threading, shutil, tempfile, ctypes

BASE = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, 'frozen', False))
if not FROZEN:
    sys.path[:0] = [str(BASE)]
import session as s
from backend import dcs_manager as manager
from backend.config import load_runtime_settings, load_ui_preferences
import reader
import uvicorn
from backend.app import create_app

HOME = Path(sys.executable).parent if FROZEN else BASE
WORK = HOME/'Volfrax-session'
PENDING = WORK/'state.json'
HASHES = {'dxgi.dll':'df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b',
          'Volfrax23.addon64':'f26b49b5e8ac7e9a12f53651fe9825557d26d38a3bbf9ead35dacdf639b53456'}
APP_HASH = 'd9867fead7269f694c9b7448321d26cdaafc0190bcb8028f009ab1df49f4ec56'
CMD = re.compile(r'^([0-9:. -]+) INFO\s+APP \(Main\): Command line:\s*("[^"]+"|.+?DCS\.exe)(?=\s|$)',re.M|re.I)

def command(log):
    matches = list(CMD.finditer(log))
    if not matches:
        return None, 0
    row = matches[-1]
    stamp = datetime.strptime(row[1].strip(),'%Y-%m-%d %H:%M:%S.%f').replace(tzinfo=timezone.utc)
    return Path(row[2].strip('"')), stamp.timestamp()

def previous(profile):
    for name in ('dcs.log','dcs.log.old'):
        f = profile/'Logs'/name
        if f.is_file():
            with f.open('r',encoding='utf-8-sig',errors='replace') as src:
                path,_ = command(src.read(256*1024))
            if path:
                return path
    return None

def pick_bin(root, profile):
    """Only a known executable under the selected installation can be selected."""
    candidates = [root/name for name in ('bin','bin-mt') if (root/name/'DCS.exe').is_file()]
    last = previous(profile)
    if last:
        candidates = [folder for folder in candidates if folder/'DCS.exe' == last]
    if len(candidates)!=1 or candidates[0].resolve()!=candidates[0]:
        raise ValueError('无法确认启动目录。按平时方式运行一次 DCS 后退出，检查 GlassPad 路径。')
    return candidates[0]

def local(log,start,folder):
    path,stamp = command(log)
    if stamp<start or path!=folder/'DCS.exe':
        return False
    if re.search(r'NET \(Main\): connect|multiplayer session|application shutdown|=== Log closed',log,re.I):
        return False
    scene=log.rsplit('Dispatcher (Main): Stop',1)[-1]
    return bool("['multiMonitorSetup'] = '1camera'" in log and 'DX11Renderer initialization' in log and
                re.search(r'MissionSpawn:spawnLocalPlayer \d+,F-16C(?:_50)?\s*$',scene,re.M) and
                'Control passed to the player' in scene)

def graphics(data, updates=None):
    text=data.decode('utf8')
    span=manager._find_graphics_block_span(text)
    if not span:
        raise ValueError('未找到 DCS 图形设置')
    a,b=span
    block=text[a:b]
    values={}
    for key in ('width','height','aspect','multiMonitorSetup'):
        rx=re.compile(r'(\["'+key+r'"\]\s*=\s*)("[^"]*"|[0-9.eE+-]+)')
        found=rx.findall(block)
        if len(found)!=1:
            raise ValueError('无法确认 '+key)
        values[key]=found[0][1]
        if updates and key in updates:
            block=rx.sub(lambda m:m[1]+updates[key],block)
    return (text[:a]+block+text[b:]).encode('utf8') if updates is not None else values

def convert(data,cfg):
    old=graphics(data)
    if old['multiMonitorSetup']=='"1camera"':
        return data
    if old['multiMonitorSetup']!='"glasspad_f16c"' or not cfg:
        raise ValueError('保留自定义多屏配置，未做修改。请先在 DCS 选择单屏。')
    w,h=cfg['width'],cfg['height']
    if not (640<=w<=16384 and 480<=h<=16384 and [int(old['width']),int(old['height'])]==cfg['canvas']):
        raise ValueError('屏幕布局已变化，未做修改')
    return graphics(data,dict(width=str(w),height=str(h),aspect=format(w/h,'.14g'),multiMonitorSetup='"1camera"'))

def revert(current,original,temporary):
    if current==original or original==temporary:
        return current
    if current==temporary:
        return original
    now=graphics(current)
    old=graphics(original)
    expected=graphics(temporary)
    if now==old:
        return current
    if any(now[k]!=v and (k!='aspect' or abs(float(v)-float(now[k]))>1e-8) for k,v in expected.items()):
        raise ValueError('检测到新的显示设置，已保留原始备份，未覆盖')
    return graphics(current,{k:v for k,v in old.items() if v!=expected[k]})

def swap(path,old,new):
    if old==new:
        return
    if path.resolve()!=path:
        raise ValueError('unexpected options link')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        tmp=Path(out.name)
        out.write(new)
        out.flush()
        os.fsync(out.fileno())
    try:
        if path.read_bytes()!=old:
            raise ValueError('文件被其他程序修改')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
