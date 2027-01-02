"""Own only the files introduced by GlassPad. Never launch or modify DCS binaries."""
import configparser
import ctypes
from ctypes import wintypes as wt
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time

import portable26 as p

MARK='GlassPad-Volfrax.install.json'
ADD='Volfrax23.addon64'
DLL='dxgi.dll'
INI='ReShade.ini'
BACK='GlassPad-Volfrax.screen.json'
DEFAULT=b'[GENERAL]\r\nNoReloadOnInit=1\r\nNoEffectCache=1\r\n\r\n[OVERLAY]\r\nTutorialProgress=4\r\nShowFPS=0\r\nShowClock=0\r\nShowFrameTime=0\r\nShowPresetName=0\r\nShowPresetTransitionMessage=0\r\nShowScreenshotMessage=0\r\n'
HASH={**p.HASHES,INI:hashlib.sha256(DEFAULT).hexdigest()}

OLD=HASH[ADD]
STABLE="85a4e90e00dde962932c6b1e4ce4730decd02b9e559c116d8cae4e7ed130fc9b"
PREVIOUS="c2596ba8ad07a402f0e7796e90c9d35408672c26b93130c67ccc5271b0f94daf"
V37="434a0468e6c7c1cb4cc6ccc2cb94b67550f953e656ebbac2e7f906b40e05fb71"
V38="e893337fff78fd29b3152e2b0858c115af2e07b7816a647aa5ffe10deee9f450"
V42="8d8a5b4b95b967bd2713a617d677f6dd4e06a292262cbea7d505632c673a654f"
V43="f319349a9ec8f7c7b9c28d2166d7ee960ac415ee2a6ac011d2343258e763e8cd"
HASH[ADD]="2a9a735d07f53ddd5b42caabf37777e5dc923871a90ce7a78de611a9145c8feb"
SUPPORTED=(OLD,STABLE,PREVIOUS,V37,V38,V42,V43,HASH[ADD])

def is_v4(folder):
    return installed(folder) and p.s.digest(record(folder)[0]) in (STABLE,PREVIOUS,V37,V38,V42,V43,HASH[ADD])

def is_v5(folder):
    """The previous companion already supported ABI 5 video."""
    return installed(folder) and p.s.digest(record(folder)[0]) in (V43,HASH[ADD])

def diagnostic(folder):
    return installed(folder) and p.s.digest(record(folder)[0])==HASH[ADD]

def check_conflict(folder):
    if any((d/'GlassPad.addon64').exists() for d in {folder,addon_dir(folder)}):
        raise ValueError("检测到另一套 GlassPad 直读组件，请先核对安装目录。")

def upgrade(folder,rollback=False):
    """Replace only a known GlassPad add-on, leaving the host and receipt untouched."""
    check_conflict(folder)
    addon=record(folder)[0]
    before=p.s.digest(addon)
    expected=STABLE if rollback else HASH[ADD]
    if not installed(folder) or before not in ((HASH[ADD],) if rollback else (OLD,STABLE,PREVIOUS,V37,V38,V42,V43)):
        raise ValueError("未找到可更新的旧版直读插件。")
    data=(p.BASE/'lab'/('stable.bin' if rollback else ADD)).read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected:
        raise ValueError("随包插件校验失败。")
    tmp=addon.with_name(f".{ADD}.{os.getpid()}.{time.time_ns()}.tmp")
    create(tmp,data)
    try:
        if (record(folder)[0]!=addon or p.s.digest(addon)!=before or
                p.s.digest(tmp)!=expected or tmp.resolve()!=tmp):
            raise ValueError("直读组件已变化，已停止更新。")
        os.replace(tmp,addon)
    finally:
        tmp.unlink(missing_ok=True)
    return []

def create(path,data):
    with path.open('xb') as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            path.unlink(missing_ok=True)
            raise

def check_root(folder,install):
    if (not folder.is_absolute() or folder.name.lower() not in ('bin','bin-mt')
            or folder.resolve()!=folder or str(folder).startswith('\\\\')
            or not (folder/'DCS.exe').is_file()):
        raise ValueError('无效的 DCS 游戏目录')
    if install and p.s.digest(folder/'DCS.exe')!=p.APP_HASH:
        raise ValueError('DCS 可执行文件与验证版本不同，未安装。请使用屏幕采集。')
    if p.s.running():
        raise RuntimeError('请先退出 DCS 和启动器。安装后可随时打开 GlassPad。')

def addon_dir(folder):
    path=folder/INI
    if not path.exists():
        return folder
    if path.resolve()!=path or path.stat().st_size>4*1024**2:
        raise ValueError('ReShade.ini 路径或大小异常')
    cfg=configparser.ConfigParser(interpolation=None,strict=False,allow_no_value=True)
    try:
        cfg.read_string(path.read_text('utf-8-sig'))
    except (UnicodeError,configparser.Error) as e:
        raise ValueError('无法解析已有 ReShade.ini，未更改') from e
    rel=(cfg.get('ADDON','AddonPath',fallback='') or '').strip().strip('"')
    dest=Path(os.path.abspath(folder/rel))
    if not dest.is_relative_to(folder) or dest.resolve()!=dest or not dest.is_dir():
        raise ValueError('已有 ReShade 使用外部或无效的插件目录，已保留原设置。')
    return dest

def plan(folder):
    check_conflict(folder)
    if (folder/MARK).exists():
        raise ValueError('已有 GlassPad 安装记录，请先卸载')
    hosts=[f for f in (folder/DLL,folder/'d3d11.dll') if f.exists()]
    if len(hosts)>1 or any(f.resolve()!=f or p.s.digest(f)!=HASH[DLL] for f in hosts):
        raise ValueError('已有其他图形组件或未验证的 ReShade 版本，未覆盖。仅自动复用 6.9.1 完整插件版。')
    dest=addon_dir(folder)
    if any((d/ADD).exists() for d in {dest,folder}):
        raise ValueError('已存在同名插件，未覆盖。')
    if not hosts and any(f.suffix.lower() in ('.addon','.addon64') for f in dest.iterdir()):
        raise ValueError('发现已有插件但未识别 ReShade，请核对安装目录。')
    files=[dest/ADD]
    if not hosts:
        if not (folder/INI).exists():
            files.append(folder/INI)
        files.append(folder/DLL)
    return files

def record(folder):
    mark=folder/MARK
    if not mark.is_file() or mark.resolve()!=mark or mark.stat().st_size>8192:
        raise ValueError('缺少有效的 GlassPad 安装记录')
    data=json.loads(mark.read_text('utf8'))
    if not isinstance(data,dict) or data.get('version')!=1:
        raise ValueError('无法确认组件归属')
    files=data.get('files')
    if not isinstance(files,list) or not 1<=len(files)<=3:
        raise ValueError('组件列表异常')
    result=[]
    for name in files:
        if not isinstance(name,str) or '..' in Path(name).parts or Path(name).anchor:
            raise ValueError('组件路径异常')
        path=folder/name
        if (Path(name).is_absolute() or not path.is_relative_to(folder) or path.resolve()!=path or
            path.name not in HASH or (path.name!=ADD and path.parent!=folder) or
            (path.name==ADD and path.parent!=folder and path.parent!=addon_dir(folder))):
            raise ValueError('组件位置已变化，未自动删除。')
        result.append(path)
    if [x.name for x in result] not in ([ADD],[ADD,DLL],[ADD,INI,DLL]):
        raise ValueError('无法确认原始安装内容')
    return result

def installed(folder):
    try:
        files=record(folder)
        return (files[0].parent==addon_dir(folder) and p.s.digest(files[0]) in SUPPORTED
                and any(x.is_file() and p.s.digest(x)==HASH[DLL]
                        for x in (folder/DLL,folder/'d3d11.dll')))
    except (OSError,ValueError,TypeError):
        return False

def shared_reason(folder, paths):
    """Only remove a pristine private runtime. A custom configuration may
    load content outside bin, so retain the entire runtime if it changed.
    """
    if folder/DLL not in paths:
        return 'ReShade 原本已安装'
    if folder/INI not in paths:
        return '检测到原有的 ReShade 配置'
    for file in (folder/INI, folder/DLL):
        if not file.is_file() or p.s.digest(file)!=HASH[file.name]:
            return f'{file.name} 已变化'
    # Bound traversal and never follow junctions into unrelated directories.
    pending=[folder]
    budget=4096
    while pending:
        for item in pending.pop().iterdir():
            budget-=1
            if budget<0 or item.is_symlink() or item.is_junction():
                return '无法确认 ReShade 是否独占'
            if item in paths:
                continue
            name=item.name.lower()
            if item.is_dir():
                if name.startswith('reshade') or name in ('shaders','presets','addons'):
                    return '检测到其他 ReShade 内容'
                pending.append(item)
            elif (item.suffix.lower() in ('.addon','.addon64','.addon32','.fx','.fxh','.ini')
                  or name in ('d3d11.dll','reshade64.dll','reshade32.dll')):
                return f'检测到其他插件或配置（{item.name}）'
    return ''

def removal_plan(folder, addon_only=False):
    """Return files to remove and why any shared components will stay."""
    paths=record(folder)
    addon=paths[0]
    if addon.exists() and (not addon.is_file() or p.s.digest(addon) not in SUPPORTED):
        raise ValueError('直读插件已被替换。为保护现有文件，已停止卸载。')
    try:
        reason=shared_reason(folder,paths)
    except OSError:
        reason='无法完整核对 ReShade 目录'
    if addon_only and not reason:
        reason='已选择只卸载直读插件'
    return ([addon] if reason else paths),reason

def manage(folder,action):
    """Recheck even after the confirmation dialog and any UAC handoff."""
    if action not in ('install','remove','remove-addon','upgrade','rollback'):
        raise ValueError('未知操作')
    check_root(folder,action in ('install','upgrade','rollback'))
    if action in ('upgrade','rollback'):return upgrade(folder,action=='rollback')
    mark=folder/MARK
    if action!='install':
        paths,reason=removal_plan(folder,action=='remove-addon')
        for path in paths:
            if path.exists():
                if path.resolve()!=path or p.s.digest(path) not in (SUPPORTED if path.name==ADD else (HASH[path.name],)):
                    raise ValueError('组件在卸载过程中发生变化，已停止。请重新检查。')
                path.unlink()
        mark.unlink()
        return ['ReShade'] if reason else []
    paths=plan(folder)
    blobs={f.name:DEFAULT if f.name==INI else (p.BASE/'lab'/f.name).read_bytes() for f in paths}
    if any(hashlib.sha256(data).hexdigest()!=HASH[name] for name,data in blobs.items()):
        raise ValueError('随包组件校验失败')
    receipt=json.dumps(dict(version=1,files=[str(x.relative_to(folder)) for x in paths])).encode()
    create(mark,receipt)
    done=[]
    try:
        for path in paths:
            create(path,blobs[path.name])
            done.append(path)
            if p.s.digest(path) not in (SUPPORTED if path.name==ADD else (HASH[path.name],)):
                raise ValueError('写入校验失败')
    except BaseException:
        for path in reversed(done):
            if p.s.digest(path)==HASH[path.name]:
                path.unlink()
        mark.unlink()
        raise
    return []

def profile_mode(profile,enable):
    """Save only the four display fields, preserving unrelated edits and user profiles."""
    options=profile/'Config/options.lua'
    backup=profile/'Config'/BACK
    if not enable and not backup.exists():
        return
    before=options.read_bytes()
    if enable:
        if p.graphics(before)['multiMonitorSetup']=='"1camera"':
            return
        after=p.convert(before,p.manager.edge_layout(profile,'f16c'))
        create(backup,json.dumps([p.graphics(before),p.graphics(after)]).encode())
        try:
            p.swap(options,before,after)
        except BaseException:
            backup.unlink()
            raise
    else:
        old,expected=json.loads(backup.read_text('utf8'))
        orig=p.graphics(before,old)
        temp=p.graphics(before,expected)
        if p.convert(orig,p.manager.edge_layout(profile,'f16c'))!=temp:
            raise ValueError('旧布局已更改，请使用原界面重新应用显示器导出。')
        p.swap(options,before,p.revert(before,orig,temp))
        backup.unlink()

def cockpit_ready(log, folder):
    """Match the current local cockpit in either mission type, in either event order.

    The stream handler separately requires live F-16C telemetry. An old
    connection or a previous spawn must not determine the new mission.
    """
    path, _ = p.command(log)
    if path != folder/'DCS.exe' or "['multiMonitorSetup'] = '1camera'" not in log:
        return False
    if 'DX11Renderer initialization' not in log or re.search(r'application shutdown|=== Log closed', log, re.I):
        return False
    scene = log.rsplit('Dispatcher (Main): Stop', 1)[-1]
    _, spawn, tail = scene.rpartition('MissionSpawn:spawnLocalPlayer ')
    return bool(spawn and re.match(r'\d+,F-16C(?:_50)?[ \t]*\r?$', tail, re.M)
                and 'Control passed to the player' in scene)


def game_pid(folder):
    """Select only the game from the logged bin directory. The updater
    still blocks file changes in check_root, but never blocks a live feed.
    """
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    op=kernel.OpenProcess
    op.argtypes=[wt.DWORD,wt.BOOL,wt.DWORD]
    op.restype=wt.HANDLE
    query=kernel.QueryFullProcessImageNameW
    query.argtypes=[wt.HANDLE,wt.DWORD,wt.LPWSTR,ctypes.POINTER(wt.DWORD)]
    kernel.CloseHandle.argtypes=[wt.HANDLE]
    games=[]
    for pid in p.s.running():
        h=op(0x1000,False,pid)
        if not h:continue
        try:
            buf=ctypes.create_unicode_buffer(32768)
            size=wt.DWORD(len(buf))
            if query(h,0,buf,ctypes.byref(size)) and Path(buf.value)==folder/'DCS.exe':
                games.append(pid)
        finally:
            kernel.CloseHandle(h)
    return games[0] if len(games)==1 else None


class Gate:
    """Match one running DCS process, including missions started before GlassPad."""
    def __init__(self,folder,profile):
        self.folder=folder
        self.log=profile/'Logs/dcs.log'
        self.signature=None
        self.valid=False
        self.local=False
        self.pid=None
        self.next_check=0

    def __call__(self):
        try:
            st=self.log.stat()
            sig=st.st_mtime_ns,st.st_size
            if sig!=self.signature:
                log=self.log.read_text('utf-8-sig',errors='replace')
                self.valid=cockpit_ready(log,self.folder)
                last=log.rsplit("Dispatcher (Main): Stop",1)[-1]
                self.local=("Running in single player mode." in last and "Running in multiplayer" not in last and "PlayerSensors=[1]" in last)
                self.signature=sig
            if not self.valid:
                self.pid=None
                return None
            now=time.monotonic()
            if not self.pid or now>=self.next_check:
                self.pid=game_pid(self.folder)
                self.next_check=now+2
            return self.pid
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            return None
