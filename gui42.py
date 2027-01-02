"""Original GlassPad launcher with an optional, persistent texture source."""
import sys, time, ctypes, subprocess
from ctypes import wintypes as wt
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
if not getattr(sys,'frozen',False):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
import portable26 as p
from backend import gui
from backend.config import enable_high_dpi


def admin_change(folder,action):
    """Use the Windows consent dialog for the file supervisor only."""
    class Info(ctypes.Structure):
        _fields_=[('size',wt.DWORD),('mask',wt.ULONG),('hwnd',wt.HWND),
                  ('verb',wt.LPCWSTR),('file',wt.LPCWSTR),('params',wt.LPCWSTR),
                  ('cwd',wt.LPCWSTR),('show',ctypes.c_int),('instance',wt.HINSTANCE),
                  ('idlist',ctypes.c_void_p),('cls',wt.LPCWSTR),('key',wt.HKEY),
                  ('hotkey',wt.DWORD),('icon',wt.HANDLE),('process',wt.HANDLE)]
    info=Info()
    info.size=ctypes.sizeof(info)
    info.mask=0x40|0x100
    info.verb='runas'
    info.file=sys.executable
    args=[] if p.FROZEN else ['-B','-P',str(Path(__file__).resolve())]
    info.params=subprocess.list2cmdline(args+['--component',action,str(folder)])
    info.cwd=str(p.HOME)
    info.show=0
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not info.process:
        raise RuntimeError('无法确认恢复程序状态')
    class Worker:
        returncode=None
        def poll(self):
            if self.returncode is None:
                code=wt.DWORD()
                handle=wt.HANDLE(info.process)
                if not ctypes.windll.kernel32.GetExitCodeProcess(handle,ctypes.byref(code)):
                    raise RuntimeError('无法查询恢复程序')
                if code.value!=259:
                    self.returncode=code.value
                    ctypes.windll.kernel32.CloseHandle(handle)
            return self.returncode
    return Worker()



import asyncio
from contextlib import asynccontextmanager
import managed39 as m
from aircraft.f16c import rwr as rwr42
import json, threading, queue

def change_files(folder,action):
    """Try normal permissions first. The HTTP service is never the UAC child."""
    try:
        return m.manage(folder,action)
    except PermissionError:
        worker=admin_change(folder,action)
        while worker.poll() is None:
            time.sleep(.12)
        if worker.returncode==10:
            return ['ReShade']
        if worker.returncode:
            raise RuntimeError('未能完成操作。请检查目录权限、游戏是否关闭及组件是否冲突。')
        return []

def build_app(settings,active_aircraft,folder,profile):
    """Use the normal control server and its lifecycle; the reader may start mid-flight."""
    app=gui.create_app(settings,active_aircraft=active_aircraft)
    gate=m.Gate(folder,profile)
    latest=[None,0]
    def allowed():
        return latest[0] if time.monotonic()<latest[1] else None
    backend=app.state.bridge.get_backend('f16c')
    p.reader.shared_v4=m.is_v4(folder)
    # Older rollback builds still use v4. Keep each map paired with its reader.
    from backend import reshade
    import reshade33
    p.reader.catalog_api = reshade if m.is_v5(folder) else reshade33
    backend.use_textures(allowed,p.reader)
    backend.can_trace=m.diagnostic(folder)
    backend.game_folder=folder

    backend.rwr_enabled=backend.can_trace
    def eligible(pid):
        return (pid and pid==allowed() and backend.rwr_enabled and gate.local
                and backend.textures.users and time.monotonic()-backend.last_packet<1
                and backend.payload.get("rwrSource") in ("hmd","empty","unavailable") and backend.payload.get("rwr"))
    async def sample_rwr():
        refs=None
        while True:
            pid=allowed()
            delay=1/6
            started=time.monotonic()
            try:
                if eligible(pid):
                    if refs is None:refs=await asyncio.to_thread(rwr42.profile,folder)
                    tracks, draw_count = await asyncio.to_thread(rwr42.capture, pid, refs)
                    if eligible(pid) and time.monotonic()-started<.35 and isinstance(tracks,rwr42.Snapshot):
                        backend.rwr_frame=(started+.36,tracks)
                    else:
                        # A complete central reticle with missing labels is a
                        # visible blink. Missing geometry is a transport gap.
                        if draw_count==4:
                            backend.rwr_frame=(0,[])
                        elif not draw_count:delay=.5
                        if not eligible(pid):backend.rwr_frame=(0,[])
                else:backend.rwr_frame=(0,[])
            except Exception:
                import logging
                logging.getLogger(__name__).exception("RWR sampling failed")
                backend.rwr_frame=(0,[])
                delay=4
            await asyncio.sleep(max(.035,delay-(time.monotonic()-started)))

    async def poll():
        timed=False
        try:
            while True:
                pid=await asyncio.to_thread(gate) if backend.textures.users else None
                if pid and not timed:
                    timed=ctypes.windll.winmm.timeBeginPeriod(1)==0
                elif not pid and timed:
                    ctypes.windll.winmm.timeEndPeriod(1)
                    timed=False
                latest[:]=[pid,time.monotonic()+2]
                await asyncio.sleep(.5)
        finally:
            if timed:
                ctypes.windll.winmm.timeEndPeriod(1)
            latest[:]=[None,0]
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state:
            task=asyncio.create_task(poll())
            rwr_task=asyncio.create_task(sample_rwr())
            try:
                yield state
            finally:
                task.cancel()
                rwr_task.cancel()
                await asyncio.gather(task,rwr_task,return_exceptions=True)
    app.router.lifespan_context=lifespan
    return app


class Window(gui.GlassPadLauncherApp):
    """Keep the upstream GUI and controls. The added row owns only the optional add-on."""
    task28=False
    use_direct=False

    def _build_ui(self):
        super()._build_ui()
        gap=self._px(6)
        self.extra=ttk.Frame(self.frm_server)
        self.extra.grid(row=5,column=0,columnspan=4,sticky='ew',pady=(gap,0))
        self.install=ttk.Button(self.extra,text='安装 ReShade',command=lambda:self.change('install'))
        self.remove=ttk.Button(self.extra,text='卸载直读',command=lambda:self.change('remove'))
        self.install.pack(side='left')
        self.remove.pack(side='left',padx=(gap,gap))
        self.scope_button=ttk.Button(self.extra,text="RWR 6 Hz",command=self.toggle_scope)
        self.scope_button.pack(side="left",padx=(0,gap))
        self.tip=tk.StringVar(value='检测中')
        ttk.Label(self.extra,textvariable=self.tip,wraplength=self._px(255)).pack(side='left')

    def panel_source(self):
        if (self.use_direct and self.server.is_running and self._selected_aircraft_id=="f16c"
                and self.server.bridge):
            return self.server.bridge.get_backend("f16c")
        return None

    def toggle_scope(self):
        panel=self.panel_source()
        if panel:
            panel.rwr_enabled=not panel.rwr_enabled
            panel.rwr_frame=(0,[])

    def show_direct(self):
        if self.use_direct and self._selected_aircraft_id=="f16c":
            en=self.lang=="en"
            self.lbl_detected_val.configure(text="ReShade direct" if en else "ReShade 纹理直读",foreground="#1a7f39")
            self.var_selected_mode.set("none")
            self.rb_none.configure(text="ReShade direct" if en else "ReShade 纹理直读",state="disabled")
            self.rb_display.configure(state="disabled")
            self.rb_patch.configure(state="disabled")
            self.btn_apply.configure(state="disabled")
            self.lbl_mode_info.configure(text=("Direct textures. No extra monitor required. Remove direct capture to change modes."
                if en else "已启用 ReShade 直读，无需额外显示器。切换回屏幕采集前请先卸载直读组件。"))
            self._update_vdd_widgets()
            self.btn_displays.grid_remove()
        elif getattr(self,"_direct_badge",False):
            self.rb_none.configure(text=self._t("opt_none"),state="normal")
            self.btn_apply.configure(state="normal")
            super().refresh_status(sync_radio=False)
            super()._update_mode_info()
        self._direct_badge=self.use_direct and self._selected_aircraft_id=="f16c"

    def paths(self):
        root=Path(self.var_dcs_dir.get().strip()).resolve()
        profile=Path(self.var_sg_dir.get().strip()).resolve()
        owned=[root/x for x in ('bin','bin-mt') if (root/x/m.MARK).is_file()]
        if len(owned)>1:
            raise ValueError('检测到重复安装，需先核对目录。')
        return (owned[0] if owned else p.pick_bin(root,profile)),profile

    def sync(self):
        if self._selected_aircraft_id!='f16c':
            self.extra.grid_remove()
            return
        self.extra.grid()
        if self.task28:return
        try:
            folder,profile=self.paths()
            owned=(folder/m.MARK).exists()
            ok=owned and m.installed(folder)
            upgrade=ok and not m.diagnostic(folder)
            rollback=ok and not upgrade
            if ok:
                msg="更新后可启用 RWR" if upgrade else f"{folder.name} · V43 · RWR"
                if p.previous(profile) not in (None,folder/'DCS.exe'):
                    msg='启动目录已变，请退出 DCS 后卸载并重新安装'
            elif owned:
                msg='组件已变化，请核对后卸载'
            else:
                msg='已有 ReShade · 安装前检查兼容性' if any((folder/n).exists() for n in ('dxgi.dll','d3d11.dll')) else f'{folder.name} · 直读未安装'
            existing=any((folder/n).exists() for n in ('dxgi.dll','d3d11.dll'))
            self.install.configure(text='回退 V34' if rollback else ('Update add-on' if self.lang=='en' else '更新直读') if upgrade else '安装直读插件' if existing and not owned else '安装 ReShade',
                                   state='disabled' if owned and not ok else 'normal')
            self.remove.configure(state='normal' if owned else 'disabled')
            self.tip.set(msg)
        except (OSError,ValueError):
            self.tip.set('请检查下方路径，或先正常运行一次 DCS')
            for b in (self.install,self.remove):b.configure(state='disabled')

    def refresh_status(self,*args,**kwargs):
        result=super().refresh_status(*args,**kwargs)
        self.sync()
        self.show_direct()
        return result

    def start_server(self):
        self.server.app_factory=gui.create_app
        self.use_direct=False
        try:
            folder,profile=self.paths()
            if m.installed(folder):
                self.server.app_factory=lambda settings,active_aircraft:build_app(settings,active_aircraft,folder,profile)
                self.use_direct=True
        except (OSError,ValueError):
            pass
        super().start_server()
        self._update_mode_info()

    def _update_server_widgets(self):
        super()._update_server_widgets()
        if hasattr(self,"scope_button"):
            panel=self.panel_source()
            enabled=(panel and getattr(panel,"can_trace",False) and panel.textures.get_pid()
                     and not self.task28)
            self.scope_button.configure(text="RWR 6 Hz" if getattr(panel,"rwr_enabled",False) else "RWR OFF",state="normal" if enabled else "disabled")
        if self.use_direct and self.server.is_running and self._selected_aircraft_id=='f16c':
            bridge=self.server.bridge
            if bridge and bridge.connected and bridge.dcs_aircraft_name in ('F-16C','F-16C_50'):
                source=bridge.get_backend('f16c').textures
                if source:
                    caption={'IDLE':'等待 iPad','LIVE':'正在传输','CHECK MFD TARGETS':'等待纹理匹配',
                             'WAITING FOR COCKPIT':'等待 F-16C 座舱','WAITING FOR TEXTURES':'等待仪表画面',
                             'SYNCING INSTRUMENTS':'同步仪表中','CHECK EHSI':'等待 EHSI 匹配','CHECK DIRECT SOURCE':'未检测到插件，请检查启动目录'}
                    self.lbl_dcs_link.configure(text='F-16C · ReShade 直读 · '+caption.get(source.status,source.status))

    def change(self,action):
        if self._busy:return
        installing=action=='install'
        try:
            folder,profile=self.paths()
            m.check_root(folder,installing)
            if installing and m.diagnostic(folder):
                action='rollback'
                files=[m.record(folder)[0]]
                msg="还原 V34 直读插件，保留 ReShade 与原设置。"
            elif installing and m.installed(folder):
                action='upgrade'
                files=[m.record(folder)[0]]
                msg="换用 V43 直读插件，保留原有 ReShade 和配置。需要时可点回退 V34。"
            elif installing:
                if not all(p.manager.is_export_installed(profile,'f16c')):
                    raise ValueError('请先在下方选择基础导出模式并应用，安装 GlassPad 的 F-16C 脚本。')
                if p.PENDING.exists() or (p.WORK/'active.json').exists():
                    raise ValueError('请先恢复上一轮临时安装。')
                files=m.plan(folder)
                reused=not any(f.name==m.DLL for f in files)
                msg=('复用现有 ReShade，仅添加 GlassPad 插件。' if reused else '安装 ReShade 6.9.1 完整插件版和 GlassPad 直读组件。')
                msg+='\n安装后每次启动游戏都会加载，关闭 GlassPad 不会卸载。联机兼容性未验证。'
                if p.graphics((profile/'Config/options.lua').read_bytes())['multiMonitorSetup']=='"glasspad_f16c"':
                    msg+='\n会将旧版屏幕采集切到单屏，卸载时尝试还原。'
            else:
                files,reason=m.removal_plan(folder)
                if reason:
                    action='remove-addon'
                    msg=reason+'。\n只卸载 GlassPad 直读插件，保留 ReShade、配置和其他插件。'
                else:
                    msg='ReShade 由 GlassPad 安装，未发现其他用途。\n将一并卸载直读插件、ReShade 和默认配置。'
                files=[f for f in files if f.exists()]+[folder/m.MARK]
            msg+='\n\n'+'\n'.join(str(f) for f in files)+'\n\n是否继续？'
        except Exception as e:
            messagebox.showerror('GlassPad',str(e),parent=self.root)
            return
        if not messagebox.askyesno('GlassPad · ReShade',msg,parent=self.root):return
        self._persist_prefs()
        self.task28=True
        self.was_on=self.server.is_running
        self.tip.set('正在安装…' if installing else '正在卸载…')
        self.locked=[(b,b.cget('state')) for b in (self.btn_toggle_server,self.cmb_module,
                    self.cmb_dcs,self.cmb_sg,self.btn_displays,self.install,self.remove)]
        for b,_ in self.locked:b.configure(state='disabled')
        def run():
            self.server.stop()
            if self.server.is_running:raise RuntimeError('服务仍在运行，请稍后重试。')
            if action in ('upgrade','rollback'):return change_files(folder,action)
            if installing:
                if (profile/'Config'/m.BACK).exists():
                    raise ValueError('检测到上次的单屏备份，请先核对配置。')
                m.profile_mode(profile,True)
                try:
                    change_files(folder,action)
                except Exception:
                    m.profile_mode(profile,False)
                    raise
            else:
                kept=change_files(folder,action)
                m.profile_mode(profile,False)
                if kept:
                    return ['已卸载 GlassPad 直读插件，保留了 ReShade 和现有配置。']
                return ['已卸载 GlassPad 直读插件及随附的 ReShade。']
            return []
        self._run_background_action(run,'安装完成。按原来的方式启动 DCS 即可。' if installing else '已卸载 GlassPad 直读组件。')

    def _finish_background_action(self,lines,done_msg,error):
        if self.task28:
            if not error and lines:
                done_msg=lines[-1]
            self.task28=False
            for b,state in self.locked:b.configure(state=state)
            if self.was_on or not error:self.start_server()
            if error and '1223' in error:error='已取消 Windows 权限请求。'
        super()._finish_background_action(lines,done_msg,error)

    def _update_mode_info(self):
        super()._update_mode_info()
        self.show_direct()

    def _on_apply_mode(self):
        if self._selected_aircraft_id=='f16c' and self.use_direct:
            messagebox.showinfo('GlassPad','请先卸载直读组件，再切换导出设置。',parent=self.root)
            return
        super()._on_apply_mode()

    def _on_uninstall_all(self):
        if self.use_direct:
            messagebox.showinfo('GlassPad','请先点击上方的「卸载直读」，再卸载 GlassPad。',parent=self.root)
            return
        super()._on_uninstall_all()

    def _on_close(self):
        if self.task28:
            self.tip.set('请等待安装或卸载完成')
            return
        super()._on_close()


def main():
    args=sys.argv[1:]
    if len(args)==3 and args[0]=='--component':
        try:
            return 10 if m.manage(Path(args[2]),args[1]) else 0
        except Exception:
            return 1
    if args==['--ui-check']:
        enable_high_dpi()
        root=tk.Tk()
        root.withdraw()
        ui=Window(root,aircraft_id='f16c',auto_start=False)
        root.update_idletasks()
        valid=ui.install.winfo_exists() and ui.remove.winfo_exists() and ui.btn_apply.winfo_exists() and not ui.server.is_running
        root.destroy()
        return 0 if valid else 2
    if args:
        from run_server import main as original
        return original(args)
    enable_high_dpi()
    gui._set_windows_app_id()
    root=tk.Tk()
    Window(root,aircraft_id='f16c',auto_start=True)
    root.mainloop()

if __name__=='__main__':
    sys.exit(main())
