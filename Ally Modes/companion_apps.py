import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import time
import csv
import subprocess
import winreg
import json
import os
import pathlib
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
import companion_ui as theme
import audio_modes as audio

CONFIG = pathlib.Path(__file__).with_name('Optional apps.json')
EXTENSIONS = {'.exe', '.lnk'}


def _read():
    try:
        data = json.loads(CONFIG.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError('Optional app settings are invalid.')
    return data


def _save(data, destination=CONFIG):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent,
                                     suffix='.tmp', delete=False) as f:
        tmp = pathlib.Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)


def _app_path(value):
    if not isinstance(value, str):
        raise ValueError('Invalid app path.')
    p = pathlib.Path(value)
    if (not p.is_absolute() or p.suffix.lower() not in EXTENSIONS or
            p.drive.startswith('\\\\')):
        raise ValueError('Choose a local Windows app (.exe) or shortcut (.lnk).')
    own_names = {'ally modes', 'ally modes app', 'ally companion', 'ally companion beta',
                 'handheld mode', 'pc mode', 'console mode', 'tv mode'}
    # Reject our own built-in mode launchers and conventional shortcut names.
    if p.stem.casefold() in own_names:
        raise ValueError('Choose an app other than Ally Companion or one of its mode shortcuts.')
    return p


JOURNAL = CONFIG.with_name('Mode startup processes.json')
PROMPT_KEY = '_prompt_before_switch'

class StartupAppsOpen(Exception):
    def __init__(self, outgoing, records):
        super().__init__('Startup apps are still open.')
        self.outgoing, self.records = outgoing, records


class ShellExecuteInfo(c.Structure):
    _fields_ = [('cbSize', w.DWORD), ('fMask', w.ULONG), ('hwnd', w.HWND),
                ('verb', w.LPCWSTR), ('file', w.LPCWSTR), ('parameters', w.LPCWSTR),
                ('directory', w.LPCWSTR), ('show', c.c_int), ('instance', w.HANDLE),
                ('idlist', c.c_void_p), ('cls', w.LPCWSTR), ('key', w.HKEY),
                ('hotkey', w.DWORD), ('icon', w.HANDLE), ('process', w.HANDLE)]


def _bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


_k = c.WinDLL('kernel32', use_last_error=True)
_u = c.WinDLL('user32', use_last_error=True)
_shell = _bind(c.WinDLL('shell32', use_last_error=True), 'ShellExecuteExW',
               w.BOOL, c.POINTER(ShellExecuteInfo))
_clock = _bind(_k, 'GetSystemTimePreciseAsFileTime', None, c.POINTER(w.FILETIME))
_times = _bind(_k, 'GetProcessTimes', w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))
_pid = _bind(_k, 'GetProcessId', w.DWORD, w.HANDLE)
_open = _bind(_k, 'OpenProcess', w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_close = _bind(_k, 'CloseHandle', w.BOOL, w.HANDLE)
_wait = _bind(_k, 'WaitForSingleObject', w.DWORD, w.HANDLE, w.DWORD)
_window_pid = _bind(_u, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))
_visible = _bind(_u, 'IsWindowVisible', w.BOOL, w.HWND)
_owner = _bind(_u, 'GetWindow', w.HWND, w.HWND, w.UINT)
_post = _bind(_u, 'PostMessageW', w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
_enum = _bind(_u, 'EnumWindows', w.BOOL, _callback, w.LPARAM)


def _stamp(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _born(handle):
    vals = [w.FILETIME() for _ in range(4)]
    return _stamp(vals[0]) if _times(handle, *(c.byref(v) for v in vals)) else None


@contextmanager
def _identity(record):
    # Synchronize + query limited information only. No right to terminate.
    h = _open(0x101000, False, record['pid'])
    try:
        yield h if h and _born(h) == record['born'] and _wait(h, 0) == 258 else None
    finally:
        if h:
            _close(h)


def _launch(app, mode, arguments=None, *, show=1):
    started = w.FILETIME()
    info = ShellExecuteInfo()
    info.cbSize, info.fMask = c.sizeof(info), 0x540  # process handle, synchronous shell, no error UI
    info.file, info.show, info.parameters = str(app), show, arguments
    if app.suffix.lower() == '.exe':
        info.directory = str(app.parent)
    _clock(c.byref(started))
    if not _shell(c.byref(info)):
        raise c.WinError(c.get_last_error())
    if not info.process:
        return None  # no new process (for example, existing single-instance app)
    try:
        pid, born = _pid(info.process), _born(info.process)
        if pid and born and born >= _stamp(started) and _wait(info.process, 0) == 258:
            return dict(mode=mode, name=app.stem, path=str(app), pid=pid, born=born)
    finally:
        _close(info.process)
    return None


def _records():
    try:
        data = json.loads(JOURNAL.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [r for r in data if isinstance(r, dict)
            and r.get('mode') in ('Handheld', 'PC', 'Console', 'TV')
            and isinstance(r.get('name'), str) and isinstance(r.get('path'), str)
            and type(r.get('pid')) is int and 0 < r['pid'] < 2**32
            and type(r.get('born')) is int and r['born'] > 0]


def _alive(record):
    with _identity(record) as h:
        return bool(h)


def _windows(pid):
    result = []
    @_callback
    def collect(hwnd, _):
        owner_pid = w.DWORD()
        _window_pid(hwnd, c.byref(owner_pid))
        if owner_pid.value == pid and _visible(hwnd) and not _owner(hwnd, 4):
            result.append(hwnd)
        return True
    _enum(collect, 0)
    return result


def before_switch(outgoing, target, answer):
    if not outgoing or outgoing == target:
        return
    if answer is None:
        try:
            if _read().get(PROMPT_KEY, True) is False:
                return
        except (OSError, ValueError):
            return
        candidates = [r for r in _records() if r['mode'] == outgoing and _alive(r)]
        if candidates:
            raise StartupAppsOpen(outgoing, candidates)
    elif answer[0] == 'close':
        if answer[1].outgoing != outgoing:
            raise RuntimeError('The active mode changed. Try the switch again.')
        _request_close(answer[1].records)


def _request_close(records, seconds=15):
    # Never identify an app by executable name or close a child/shared process.
    active = [r for r in records if _alive(r)]
    missing = [r['name'] for r in active if not _windows(r['pid'])]
    if missing:
        raise RuntimeError('Close these apps manually or select Keep open & switch: ' + ', '.join(missing))
    for r in active:
        with _identity(r) as h:
            if h:
                for hwnd in _windows(r['pid']):
                    owner_pid = w.DWORD()
                    _window_pid(hwnd, c.byref(owner_pid))
                    if owner_pid.value == r['pid'] and _wait(h, 0) == 258:
                        _post(hwnd, 0x0010, 0, 0)  # WM_CLOSE allows save/cancel prompts
    end = time.monotonic() + seconds
    while active:
        active = [r for r in active if _alive(r)]
        if not active:
            return
        if time.monotonic() >= end:
            raise RuntimeError('Still open: ' + ', '.join(r['name'] for r in active)
                               + '. Finish closing them or choose Keep open & switch.')
        time.sleep(.15)


def switch_prompt(parent, target, pending):
    dialog = theme.dialog_for(parent, 'Startup apps are still open')
    if not parent.winfo_viewable():
        dialog.transient('')
    theme.label(dialog, f'{pending.outgoing} Mode opened these apps.',
                wraplength=340).pack(fill='x')
    names = tk.Listbox(dialog, height=min(len(pending.records), 5), width=34,
                       bg=theme.TILE, fg=theme.FG, highlightthickness=0,
                       takefocus=False, exportselection=False)
    theme.rounded(names)
    names.pack(fill='x', pady=6)
    for r in pending.records:
        names.insert('end', r['name'])
    theme.label(dialog, 'Save any changes when asked. If an app stays open, the switch waits or is cancelled.',
                muted=True, wraplength=340).pack(fill='x', pady=(0, 6))
    answer = None
    def finish(choice):
        nonlocal answer
        answer = (choice, pending)
        dialog.destroy()
    theme.button(dialog, 'Close & switch', lambda: finish('close')).pack(fill='x', pady=2)
    theme.button(dialog, 'Keep open & switch', lambda: finish('keep')).pack(fill='x', pady=2)
    cancel = theme.button(dialog, 'Cancel', dialog.destroy, primary=True)
    cancel.pack(fill='x', pady=2)
    theme.open_dialog(dialog)
    dialog.lift()
    cancel.focus_set()
    parent.wait_window(dialog)
    return answer


def playnite_fullscreen():
    local=os.environ.get('LOCALAPPDATA')
    exe=pathlib.Path(local)/'Playnite'/'Playnite.FullscreenApp.exe' if local else None
    return exe if exe and exe.is_file() else None


CONSOLE_ARROW_KEY='_console_alternate'
TV_ARROW_KEY='_tv_alternate'


def _console_choices(value):
    # Existing single-app profiles remain valid; never seed a clean profile.
    raw=[value] if isinstance(value,str) else value if isinstance(value,list) else []
    result=[];seen=set()
    for v in raw:
        try:
            canonical='@playnite' if v=='@playnite' else str(_app_path(v))
        except (OSError,ValueError):
            continue
        path=playnite_fullscreen() if canonical=='@playnite' else pathlib.Path(canonical)
        key=os.path.normcase(str(path)) if path else canonical
        if key not in seen:
            seen.add(key)
            result.append(canonical)
    return result


def _console_option(value):
    return playnite_fullscreen() if value=='@playnite' else _app_path(value)


def _alternate_paths(key):
    try:values=_console_choices(_read().get(key))
    except (OSError,ValueError):return []
    return [p for v in values if (p:=_console_option(v)) is not None]


def console_alternate_paths():
    return _alternate_paths(CONSOLE_ARROW_KEY)


def tv_alternate_paths():
    return _alternate_paths(TV_ARROW_KEY)


def tv_once_target(selected):
    exe=_app_path(selected)
    if exe not in tv_alternate_paths() or not exe.is_file():
        raise FileNotFoundError('Alternate app not found. Choose an app in Settings > Launchers > TV arrow (alt. launcher setups).')
    return exe


def console_alternate_name(path):
    return 'Playnite' if path.name.casefold()=='playnite.fullscreenapp.exe' else path.stem


def configured_launcher_candidates(config=None):
    # Keep the exact executable or shortcut path used by the launcher.
    if config is None:
        try:config=_read()
        except (OSError,ValueError):return []
    paths={}
    def remember(value,origin):
        try:
            path=_console_option(value)
            if path is not None and path.is_file():
                paths.setdefault(theme.LoadingScreens.key(path),(path,origin))
        except (OSError,TypeError,ValueError):
            pass
    def startup(mode):
        entry=config.get(mode,{})
        values=entry.get('apps') if isinstance(entry,dict) else None
        if isinstance(values,list):
            for value in values:remember(value,mode+' startup')
    startup('Console')
    for value in _console_choices(config.get(CONSOLE_ARROW_KEY)):
        remember(value,'Console arrow')
    for mode in ('Handheld','PC','TV'):startup(mode)
    return list(paths.values())


def suggested_loading_launcher(candidates,screen):
    # Preselect a single match without saving or changing any mapping.
    def identity(value):
        return ''.join(ch for ch in value.casefold() if ch.isalnum())
    expected=identity(screen)
    matches=[i for i,(path,_) in enumerate(candidates)
             if expected and (identity(console_alternate_name(path))==expected or
                 (expected in ('bigbox','playnite') and identity(path.stem).startswith(expected)))]
    if len(matches)==1:return matches[0]
    if not matches and len(candidates)==1 and expected not in ('bigbox','playnite'):return 0
    return None


def console_once_target(selected):
    exe=_app_path(selected)
    if exe not in console_alternate_paths() or not exe.is_file():
        raise FileNotFoundError('Alternate app not found. Choose an app in Settings > Launchers > Console arrow (alt. launcher setups).')
    default=_read().get('Console',{})
    names={pathlib.Path(x).stem.casefold() for x in default.get('apps',[]) if isinstance(x,str)} if isinstance(default,dict) and default.get('enabled') is True else set()
    if names.intersection({'bigbox','big box','big box (drive-aware)'}) and 'bigbox.exe' in _vr_running():
        raise RuntimeError('Close Big Box before opening the alternate Console app.')
    return exe


def edit_console_arrow(parent,on_change,*,mode='Console'):
    if mode not in ('Console','TV'):raise ValueError('Unknown alternate launcher mode.')
    title=mode+' arrow'
    key=CONSOLE_ARROW_KEY if mode=='Console' else TV_ARROW_KEY
    dialog=theme.dialog_for(parent,title)
    try:values=_console_choices(_read().get(key))
    except (OSError,ValueError):values=[]
    theme.label(dialog,f'Pick one of these launchers from the {mode} arrow for a single session.',
                muted=True,wraplength=315).pack(fill='x',pady=(0,8))
    area=tk.Frame(dialog,bg=theme.BG);area.pack(fill='x',pady=(0,6))
    listing=tk.Listbox(area,height=5,width=27,exportselection=False,font=(theme.FACE,12),
                       bg=theme.TILE,fg=theme.FG,selectbackground=theme.SELECTION,selectforeground=theme.FG)
    sc=tk.Scrollbar(area,orient='vertical',command=listing.yview)
    listing.configure(yscrollcommand=sc.set)
    listing.pack(side='left',fill='both',expand=True)
    sc.pack(side='right',fill='y')
    actions=tk.Frame(dialog,bg=theme.BG);actions.pack(fill='x')
    editor=tk.Frame(dialog,bg=theme.BG);editor.pack(fill='x',pady=(5,0))
    def picked():
        idx=listing.curselection()
        return idx[0] if idx and values else None
    def refresh_actions(_=None):
        i=picked()
        remove.configure(state='normal' if i is not None else 'disabled')
        up.configure(state='normal' if i is not None and i>0 else 'disabled')
        down.configure(state='normal' if i is not None and i<len(values)-1 else 'disabled')
        count.configure(text=f'{len(values)} alternative'+('s' if len(values)!=1 else '') if values else f'No alternatives. The {mode} arrow is hidden.')
    def render(i=None):
        listing.delete(0,'end')
        for v in values:
            target=_console_option(v)
            caption=console_alternate_name(target) if target else 'Playnite'
            if target is None or not target.is_file():caption+=' (not found)'
            listing.insert('end',caption)
        if i is not None and values:
            i=min(len(values)-1,i);listing.selection_set(i);listing.see(i)
        refresh_actions()
    def commit(new,index=None):
        new=_console_choices(new)
        try:
            data=_read()
            data[key]=new
            _save(data)
        except (OSError,ValueError) as ex:
            messagebox.showerror(title,'Could not save this change: '+str(ex),parent=dialog)
            return
        values[:]=new
        render(index)
        on_change()
    def add_value(value):
        new=_console_choices([*values,value])
        if len(new)==len(values):
            messagebox.showinfo(title,'That app is already on the list.',parent=dialog)
            return
        commit(new,len(new)-1)
    def choose():
        selected=filedialog.askopenfilename(parent=dialog,title=f'Add an alternate {mode} launcher',
                    filetypes=[('Windows apps and shortcuts','*.exe *.lnk')])
        if not selected:return
        try:
            path=_app_path(selected)
            if not path.is_file():raise FileNotFoundError('That file could not be found.')
        except (OSError,ValueError) as ex:
            messagebox.showerror(title,str(ex),parent=dialog);return
        add_value(str(path))
    def delete():
        i=picked()
        if i is not None:commit(values[:i]+values[i+1:],i)
    def move(delta):
        i=picked()
        if i is None or not 0<=i+delta<len(values):return
        new=values[:];new[i],new[i+delta]=new[i+delta],new[i]
        commit(new,i+delta)
    def button(row,caption,command):
        b=theme.button(row,caption,command,padx=6,pady=8)
        b.pack(side='left',fill='x',expand=True,padx=(0,4))
        return b
    button(actions,'+ Add app or shortcut',choose)
    if playnite_fullscreen():button(actions,'+ Playnite',lambda:add_value('@playnite'))
    remove=button(editor,'Remove',delete)
    up=button(editor,'Move up',lambda:move(-1))
    down=button(editor,'Move down',lambda:move(1))
    count=theme.label(dialog,'',muted=True,wraplength=315);count.pack(fill='x',pady=(5,0))
    listing.bind('<<ListboxSelect>>',refresh_actions)
    render()
    return theme.open_dialog(dialog,width=344)


def loading_window_targets(app):
    if app.suffix.lower()=='.exe':
        base=app
    elif app.stem.casefold()=='big box (drive-aware)':
        # Optional local shortcut can hand off through a script rather than its .exe.
        base=pathlib.Path.home()/'LaunchBox'/'BigBox.exe'
        if not base.is_file():return set()
    else:
        try:
            env={**os.environ,'AC_LOADING_LINK':str(app)}
            args=[r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe','-NoProfile','-NonInteractive',
                  '-Command',"$OutputEncoding=[Console]::OutputEncoding=[Text.UTF8Encoding]::new(); (New-Object -ComObject WScript.Shell).CreateShortcut($env:AC_LOADING_LINK).TargetPath"]
            value=subprocess.check_output(args,env=env,timeout=2,creationflags=0x08000000).decode('utf-8').strip()
            base=pathlib.Path(value)
            if not(base.is_absolute() and base.suffix.lower()=='.exe'):return set()
        except (OSError,subprocess.SubprocessError,UnicodeError):
            return set()
    targets={base.resolve()}
    if base.name.casefold()=='bigbox.exe':targets.add((base.parent/'Core'/base.name).resolve())
    return targets


def ready_launcher_window(targets,screen):
    rect_fn=_bind(_u,'GetWindowRect',w.BOOL,w.HWND,c.POINTER(w.RECT))
    iconic=_bind(_u,'IsIconic',w.BOOL,w.HWND)
    cloaked=c.c_int()
    try:dwm=_bind(c.WinDLL('dwmapi'),'DwmGetWindowAttribute',c.c_long,w.HWND,w.DWORD,c.c_void_p,w.DWORD)
    except OSError:dwm=None
    names={x.name.casefold() for x in targets}
    left,top,right,bottom=screen
    for name,pid in _vr_tasks():
        if name not in names:continue
        h=_open(0x1000,False,pid)
        if not h:continue
        try:
            exe=_process_image(h)
            if exe is None or exe.resolve() not in targets:continue
            for hwnd in _windows(pid):
                rect=w.RECT()
                if iconic(hwnd) or not rect_fn(hwnd,c.byref(rect)):continue
                if dwm and not dwm(hwnd,14,c.byref(cloaked),c.sizeof(cloaked)) and cloaked.value:continue
                width=min(rect.right,right)-max(rect.left,left)
                height=min(rect.bottom,bottom)-max(rect.top,top)
                if width>=min(360,(right-left)//3) and height>=min(220,(bottom-top)//3):return hwnd
        finally:_close(h)
    return None


def launcher_fills_screen(hwnd,screen):
    """Only crossfade over a launcher occupying the whole target display."""
    if not hwnd or not _bind(_u,'IsWindowVisible',w.BOOL,w.HWND)(hwnd):return False
    if _bind(_u,'IsIconic',w.BOOL,w.HWND)(hwnd):return False
    rect=w.RECT()
    if not _bind(_u,'GetWindowRect',w.BOOL,w.HWND,c.POINTER(w.RECT))(hwnd,c.byref(rect)):return False
    left,top,right,bottom=screen
    return rect.left<=left and rect.top<=top and rect.right>=right and rect.bottom>=bottom


def launch_for(mode, *, once=None, before_launch=None):
    """Start opted-in apps for a successfully applied mode; return nonfatal warnings."""
    try:
        if once is not None:
            apps=[str(once)]
        else:
            entry = _read().get(mode, {})
            if not isinstance(entry, dict) or entry.get('enabled') is not True:
                return []
            apps = entry.get('apps')
        if not isinstance(apps, list):
            raise ValueError('The enabled app list is invalid.')
    except (OSError, ValueError) as ex:
        return ['Optional apps were not started: ' + str(ex)]
    warnings, seen = [], set()
    records = [r for r in _records() if _alive(r)]
    for value in apps:
        try:
            app = _app_path(value)
            key = os.path.normcase(str(app.resolve()))
            if key in seen:
                continue
            seen.add(key)
            if not app.is_file():
                raise FileNotFoundError('App or shortcut not found.')
            if any(os.path.normcase(r['path']) == key for r in records):
                continue  # do not launch another copy of a known running mode app
            if before_launch is not None:
                callback,before_launch=before_launch,None
                callback(app)
            record = (_launch(app, mode, "--hidesplashscreen") if once is not None and
                      app.name.casefold()=='playnite.fullscreenapp.exe' else _launch(app, mode))
            if record:
                record['path'] = key
                records.append(record)
        except (OSError, ValueError) as ex:
            name = pathlib.Path(value).name if isinstance(value, str) else 'Unknown app'
            warnings.append(f'{name}: {ex}')
    try:
        _save(records, JOURNAL)
    except OSError:
        warnings.append("Startup apps opened, but couldn’t be tracked for the next switch.")
    return warnings


def show_settings(parent, modes):
    """Present an editable opt-in list for each mode and return the dialog."""
    try:
        original = _read()
    except (OSError, ValueError) as ex:
        messagebox.showerror('Optional app launch', str(ex), parent=parent)
        return None

    dialog = theme.dialog_for(parent,'Optional app launch')
    fg, bg, tile = theme.FG, theme.BG, theme.TILE
    theme.label(dialog,'Startup apps',font=(theme.FACE,11,'bold')).pack(fill='x')
    theme.label(dialog,'Apps open only after the selected mode applies.',muted=True).pack(fill='x',pady=(0,8))
    mode_var = tk.StringVar(dialog, value=modes[0])
    theme.options(dialog,[(mode,mode) for mode in modes],mode_var).pack(fill='x',pady=(0,6))
    prompt = tk.BooleanVar(dialog, value=original.get(PROMPT_KEY, True) is not False)
    theme.checkbox(dialog, 'Ask before closing apps when switching modes', prompt).pack(fill='x', pady=(0, 6))
    enabled = tk.BooleanVar(dialog)
    draft = {}
    for mode in modes:
        entry = original.get(mode, {})
        if not isinstance(entry, dict):
            entry = {}
        paths = entry.get('apps', [])
        draft[mode] = dict(enabled=entry.get('enabled') is True,
                           apps=[p for p in paths if isinstance(p, str)] if isinstance(paths, list) else [])

    def commit():
        try:
            data = _read()
            data.update(draft)
            data[PROMPT_KEY] = prompt.get()
            _save(data)
        except (OSError, ValueError) as ex:
            messagebox.showerror('Optional app launch','Could not save this change: '+str(ex),parent=dialog)
            return False
        return True

    def set_enabled():
        entry = draft[mode_var.get()]
        before = entry['enabled']
        entry['enabled'] = enabled.get()
        if not commit():
            entry['enabled'] = before
            enabled.set(before)

    def set_prompt(*_):
        nonlocal changing_prompt, saved_prompt
        if changing_prompt:return
        if commit():saved_prompt=prompt.get()
        else:
            changing_prompt=True
            try:prompt.set(saved_prompt)
            finally:changing_prompt=False

    saved_prompt=prompt.get()
    changing_prompt=False
    prompt.trace_add('write',set_prompt)

    tk.Checkbutton(dialog, text='Launch apps in this mode', variable=enabled, command=set_enabled,
                   fg=fg, bg=bg, selectcolor=tile, activebackground=bg, activeforeground=fg,
                   anchor='w',font=(theme.FACE,10),highlightthickness=0).pack(fill='x')
    list_frame = tk.Frame(dialog, bg=bg)
    list_frame.pack(fill='x', pady=(6, 8))
    listbox = tk.Listbox(list_frame, height=4, width=34, bg=tile, fg=fg, font=(theme.FACE,9),
                         highlightbackground=theme.EDGE,highlightcolor=theme.RED,bd=0,
                         selectbackground=theme.SELECTION,selectforeground=fg, exportselection=False)
    overflow = tk.Scrollbar(list_frame, orient='horizontal', command=listbox.xview,
                            bg=theme.EDGE,activebackground=theme.HOVER,troughcolor=bg,bd=0,width=10)
    overflow.pack(side='bottom', fill='x')
    vertical = tk.Scrollbar(list_frame, command=listbox.yview,
                            bg=theme.EDGE,activebackground=theme.HOVER,troughcolor=bg,bd=0,width=10)
    vertical.pack(side='right', fill='y')
    listbox.configure(xscrollcommand=overflow.set, yscrollcommand=vertical.set)
    theme.rounded(listbox)
    listbox.pack(side='left', fill='both', expand=True)
    row = tk.Frame(dialog, bg=bg)
    row.pack(fill='x')

    def button(label, command):
        choice = theme.button(row,label,command,padx=6)
        choice.pack(side='left', padx=(0, 5))
        return choice

    def select_refresh(*_):
        state = 'normal' if listbox.curselection() else 'disabled'
        replace_btn.configure(state=state)
        remove_btn.configure(state=state)

    def render(*_, selected=None):
        entry = draft[mode_var.get()]
        enabled.set(entry['enabled'])
        listbox.delete(0, 'end')
        for value in entry['apps']:
            listbox.insert('end', value)
        if selected is not None and selected < len(entry['apps']):
            listbox.selection_set(selected)
            listbox.see(selected)
        select_refresh()

    def choose(replace=False):
        apps = draft[mode_var.get()]['apps']
        sel = listbox.curselection()
        if replace and not sel:
            return
        index = sel[0] if replace else None
        dialog_opts = {'initialdir': str(pathlib.Path(apps[index]).parent)} if replace else {}
        choice = filedialog.askopenfilename(parent=dialog, title='Choose a Windows app or shortcut',
                                             filetypes=[('Windows app or shortcut', '*.exe *.lnk')], **dialog_opts)
        if not choice:
            return
        try:
            app = _app_path(choice)
            if not app.is_file():
                raise ValueError('The selected file no longer exists.')
            key = os.path.normcase(str(app))
            if any(os.path.normcase(old) == key for i, old in enumerate(apps) if i != index):
                raise ValueError('That app is already in this mode.')
        except (OSError, ValueError) as ex:
            messagebox.showerror('Optional app launch', str(ex), parent=dialog)
            return
        previous=apps[:]
        if replace:
            apps[index] = str(app)
        else:
            index = len(apps)
            apps.append(str(app))
        if not commit():
            apps[:]=previous
            return
        render(selected=index)

    def remove():
        selected = listbox.curselection()
        if selected:
            apps = draft[mode_var.get()]['apps']
            index=selected[0]
            removed=apps.pop(index)
            if not commit():
                apps.insert(index,removed)
                return
            render(selected=min(index, len(apps)-1) if apps else None)

    button('+ Add app', choose)
    replace_btn = button('Replace', lambda: choose(True))
    remove_btn = button('Remove', remove)
    dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
    listbox.bind('<<ListboxSelect>>', select_refresh)
    listbox.bind('<Double-Button-1>', lambda _: choose(True))
    mode_var.trace_add('write', render)
    dialog.bind('<Escape>', lambda _: dialog.destroy())
    render()
    return theme.open_dialog(dialog)


VR_CONFIG = CONFIG.with_name('VR startup apps.json')
VR_DEFAULTS = ('@steam', '@steamvr')
VR_META = '@meta'
VR_BUILTINS = (*VR_DEFAULTS, VR_META)
META_PROCESSES = {'oculusclient.exe', 'metaquestlink.exe'}
VR_PREFERENCES = CONFIG.with_name('VR preferences.json')
VR_STARTUP_SECONDS = 45

def _vr_preferences():
    try:
        data=json.loads(VR_PREFERENCES.read_text(encoding='utf-8'))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}

def vr_enabled():
    return _vr_preferences().get('enabled') is True

def enable_vr(value):
    _save({**_vr_preferences(),'enabled':bool(value)},VR_PREFERENCES)

def vr_return_app():
    value=_vr_preferences().get('return_app')
    try:
        path=_app_path(value)
        return path if path.suffix.lower()=='.exe' else None
    except (OSError,ValueError):
        return None
def vr_app_list():
    try:
        values = json.loads(VR_CONFIG.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
        raise ValueError('VR startup list is invalid. Restore the defaults in Settings.')
    return values


def vr_name(value):
    return {'@steam': 'Steam', '@steamvr': 'SteamVR', '@meta': 'Meta Quest Link'}.get(value, pathlib.Path(value).stem)


def _steam_exe():
    for key, name, hive in [(r'Software\Valve\Steam','SteamPath',winreg.HKEY_CURRENT_USER),
                             (r'SOFTWARE\WOW6432Node\Valve\Steam','InstallPath',winreg.HKEY_LOCAL_MACHINE)]:
        try:
            with winreg.OpenKey(hive,key) as h:
                exe=pathlib.Path(winreg.QueryValueEx(h,name)[0])/'steam.exe'
                if _app_path(str(exe)).is_file():
                    return exe
        except (OSError, ValueError, TypeError):
            pass
    for var in ('ProgramFiles(x86)','ProgramFiles'):
        if os.environ.get(var):
            exe=pathlib.Path(os.environ[var])/'Steam'/'steam.exe'
            if exe.is_file():
                return exe
    return None


def _meta_exe():
    bases=[]
    for view in (winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Oculus VR, LLC\Oculus',0,winreg.KEY_READ|view) as h:
                bases.append(pathlib.Path(winreg.QueryValueEx(h,'Base')[0]))
        except (OSError,TypeError):
            pass
    if os.environ.get('ProgramFiles'):
        base=pathlib.Path(os.environ['ProgramFiles'])
        bases.extend((base/'Meta Horizon',base/'Oculus'))
    for base in bases:
        for name in ('OculusClient.exe','MetaQuestLink.exe','Client.exe'):
            candidate=base/'Support'/'oculus-client'/name
            try:
                if _app_path(str(candidate)).is_file():return candidate
            except (OSError,ValueError):
                pass
    return None


def vr_preset(values,preset):
    return list(preset)+[v for v in values if v not in VR_BUILTINS]


def choose_vr_setup(parent):
    dialog=theme.dialog_for(parent,'Choose your VR startup')
    chosen=None
    def finish(steps):
        nonlocal chosen
        chosen=list(steps)
        dialog.destroy()
    def custom():
        value=filedialog.askopenfilename(parent=dialog,title='Choose your first VR app or shortcut',
                                        filetypes=[('Windows app or shortcut','*.exe *.lnk')])
        if not value:return
        try:
            app=_app_path(value)
            if not app.is_file():raise ValueError('The file could not be found.')
        except (OSError,ValueError) as ex:
            messagebox.showerror('Custom VR apps',str(ex),parent=dialog)
            return
        finish([str(app)])
    theme.label(dialog,'What should Prepare VR start?',font=(theme.FACE,11,'bold')).pack(fill='x',pady=(0,7))
    for caption,action in [('Steam + SteamVR',lambda:finish(VR_DEFAULTS)),
                            ('Meta Quest Link',lambda:finish([VR_META])),('Custom apps...',custom)]:
        theme.button(dialog,caption,action,anchor='w').pack(fill='x',pady=2)
    theme.label(dialog,'You can change this list later. Nothing launches now.',
                muted=True,wraplength=340).pack(fill='x',pady=(6,4))
    theme.button(dialog,'Cancel',dialog.destroy).pack(anchor='e')
    dialog.bind('<Escape>',lambda _:dialog.destroy())
    theme.open_dialog(dialog)
    parent.wait_window(dialog)
    if parent.winfo_viewable() and parent.winfo_exists():parent.grab_set()
    return chosen


def configure_vr(parent):
    if VR_CONFIG.exists():return True
    apps=choose_vr_setup(parent)
    if not apps:return False
    _save(apps,VR_CONFIG)
    return True


def _vr_bin(steam):
    if not steam:
        return None
    libs=[steam.parent]
    try:
        import re
        data=(steam.parent/'steamapps'/'libraryfolders.vdf').read_text(encoding='utf-8',errors='replace')
        for found in re.findall(r'"path"\s+"([^"]+)"',data,re.I):
            p=pathlib.Path(found.replace('\\\\','\\'))
            if p.is_absolute() and not p.drive.startswith('\\\\'):
                libs.append(p)
    except OSError:
        pass
    bins=[d/'steamapps'/'common'/'SteamVR'/'bin'/'win64' for d in libs]
    return next((d for d in bins if (d/'vrserver.exe').is_file()),None)


def _vr_installed(steam):
    return _vr_bin(steam) is not None


def _vr_tasks():
    tasklist=pathlib.Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'tasklist.exe'
    output=subprocess.run([str(tasklist),'/FO','CSV','/NH'],stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,creationflags=0x08000000,timeout=4,check=True)
    return [(row[0].lower(),int(row[1])) for row in csv.reader(output.stdout.decode('ascii',errors='replace').splitlines())
            if len(row)>1 and row[1].isdigit()]


def _vr_running():
    return {name for name,_ in _vr_tasks()}


def vr_readiness():
    apps=vr_app_list()
    running=_vr_running()
    rows=[]; missing=[]
    def add(label,active,found):
        rows.append((label,'connected' if active else ('optional' if found else 'missing'),
                     'Running' if active else ('Installed, not running' if found else 'Not detected')))
        if not (active or found):missing.append(label)
    if '@steam' in apps or '@steamvr' in apps:
        steam=_steam_exe()
        add('Steam','steam.exe' in running,steam)
        if '@steamvr' in apps:add('SteamVR','vrserver.exe' in running,_vr_installed(steam))
    if VR_META in apps:add('Meta Quest Link',bool(META_PROCESSES & running),_meta_exe())
    missing.extend(vr_name(v) for v in apps if v not in VR_BUILTINS and not _app_path(v).is_file())
    rows.extend([('Headset','optional','Confirm connection in your headset app'),
                 ('VR audio','optional','After connecting, confirm sound plays through your headset or preferred audio device.'),
                 ('Startup list','missing' if missing else ('connected' if apps else 'optional'),
                  'Missing: '+', '.join(missing) if missing else (f'{len(apps)} configured' if apps else 'No apps configured'))])
    return ('Nothing was started.',rows)


def _quiet_steam(app, mode, arguments):
    # SW_SHOWMINNOACTIVE: ask Windows not to give the launcher focus.
    return _launch(app, mode, arguments, show=7)


def _minimize_vr_status():
    """Minimize only the ordinary status window, not sign-in or error dialogs."""
    iconic=_bind(_u,'IsIconic',w.BOOL,w.HWND)
    show=_bind(_u,'ShowWindowAsync',w.BOOL,w.HWND,c.c_int)
    title=_bind(_u,'GetWindowTextW',c.c_int,w.HWND,w.LPWSTR,c.c_int)
    image=_bind(_k,'QueryFullProcessImageNameW',w.BOOL,w.HANDLE,w.DWORD,
                w.LPWSTR,c.POINTER(w.DWORD))
    targets=[]
    @_callback
    def visit(hwnd,_):
        if not _visible(hwnd) or _owner(hwnd,4):
            return True
        label=c.create_unicode_buffer(64)
        if not title(hwnd,label,len(label)) or label.value.strip()!='SteamVR':
            return True
        pid=w.DWORD()
        _window_pid(hwnd,c.byref(pid))
        handle=_open(0x1000,False,pid.value)
        if not handle:
            return True
        try:
            buf=c.create_unicode_buffer(1024)
            size=w.DWORD(len(buf))
            if image(handle,0,buf,c.byref(size)) and pathlib.Path(buf.value).name.lower()=='vrmonitor.exe':
                targets.append(hwnd)
        finally:
            _close(handle)
        return True
    _enum(visit,0)
    # If the window is ambiguous, don't touch it.
    if len(targets)==1:
        if iconic(targets[0]):return True
        show(targets[0],7)  # SW_SHOWMINNOACTIVE; confirm on the next poll.
    return False


def _watch_new_vr_status():
    import threading
    def watch():
        deadline=time.monotonic()+VR_STARTUP_SECONDS
        while time.monotonic()<deadline:
            if _minimize_vr_status():
                break
            time.sleep(.25)
    threading.Thread(target=watch,daemon=True,name='SteamVR quiet startup').start()


class VREndDetector:
    def __init__(self):
        self.headset_seen=False
        self.missing=0
        self.reason=None
        self.count=0

    def observe(self,required_present,headset):
        if headset is True:self.headset_seen=True
        self.missing=self.missing+1 if self.headset_seen and headset is False else 0
        reason='VR app closed' if not required_present else None
        self.count=self.count+1 if reason and reason==self.reason else int(bool(reason))
        self.reason=reason
        if self.count>=3:return reason
        if self.missing>=8:return 'Headset disconnected'
        return None


class _SteamVRHeadset:
    # Valve OpenVR flat ABI: IVRSystem_026, IsTrackedDeviceConnected, HMD index 0.
    def __init__(self,bin_dir):
        self.api=None
        self.connected=None
        self.active=False
        self.bin=bin_dir

    def read(self):
        if self.bin is None:return None
        try:
            if self.api is None:
                self.api=c.CDLL(str(self.bin/'openvr_api.dll'))
                self.init=_bind(self.api,'VR_InitInternal',c.c_uint32,c.POINTER(c.c_int),c.c_int)
                self.interface=_bind(self.api,'VR_GetGenericInterface',c.c_void_p,c.c_char_p,c.POINTER(c.c_int))
                self.shutdown=_bind(self.api,'VR_ShutdownInternal',None)
            if not self.active:
                error=c.c_int()
                self.init(c.byref(error),3)  # Background: never starts SteamVR.
                if error.value:return None
                self.active=True
                table=self.interface(b'FnTable:IVRSystem_026',c.byref(error))
                if error.value or not table:
                    self.close()
                    self.bin=None
                    return None
                slot=c.cast(table,c.POINTER(c.c_void_p))[21]
                if not slot:
                    self.close()
                    self.bin=None
                    return None
                self.connected=c.WINFUNCTYPE(c.c_bool,c.c_uint32)(slot)
            return bool(self.connected(0))
        except (OSError,AttributeError,ValueError):
            self.close()
            self.bin=None
            return None

    def close(self):
        if self.active:self.shutdown()
        self.active=False
        self.connected=None


def _process_image(handle):
    image=_bind(_k,'QueryFullProcessImageNameW',w.BOOL,w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD))
    buf=c.create_unicode_buffer(2048)
    size=w.DWORD(len(buf))
    return pathlib.Path(buf.value) if image(handle,0,buf,c.byref(size)) else None


def _runtime_record(tasks,exe,after):
    if exe is None:return None
    for name,pid in tasks:
        if name!=exe.name.lower():continue
        handle=_open(0x101000,False,pid)
        if not handle:continue
        try:
            born=_born(handle)
            if born and born>=after and _process_image(handle)==exe and _wait(handle,0)==258:
                return dict(pid=pid,born=born,name=exe.stem,path=str(exe))
        finally:_close(handle)
    return None


def _focus_vr_return():
    # Nothing is selected by default; never start another application here.
    target=vr_return_app()
    if target is None:return ''
    target=target.resolve()
    candidates={target}
    if target.name.casefold()=='bigbox.exe':
        candidates.add(target.parent/'Core'/target.name)
    label='Big Box' if target.name.casefold()=='bigbox.exe' else target.stem
    for name,pid in _vr_tasks():
        if name!=target.name.casefold():continue
        h=_open(0x1000,False,pid)
        if not h:continue
        try:
            exe=_process_image(h)
            if exe is None or exe.resolve() not in candidates:
                continue
            windows=_windows(pid)
            if len(windows)!=1:continue
            hwnd=windows[0]
            if _bind(_u,'IsIconic',w.BOOL,w.HWND)(hwnd):
                _bind(_u,'ShowWindowAsync',w.BOOL,w.HWND,c.c_int)(hwnd,4)
            if _bind(_u,'SetForegroundWindow',w.BOOL,w.HWND)(hwnd):return label+' is back in focus.'
            _bind(_u,'FlashWindow',w.BOOL,w.HWND,w.BOOL)(hwnd,True)
            return 'Select '+label+' on the taskbar to return.'
        finally:_close(h)
    return label+' was not open.'


class VRSession:
    def __init__(self,done):
        import threading
        self.lock=threading.Lock()
        self.done=done
        self.active=False
        self._stop=threading.Event()
        self._audio_route=None
        self._cleaning=False

    @property
    def unloading(self):
        return self._cleaning or self._stop.is_set()

    def request_unload(self):
        if not self.active or self.unloading:return False
        self._stop.set()
        return True

    def prepare(self):
        with self.lock:
            if self.active:return 'VR session is already being watched.'
            if _vr_preferences().get('use_oculus_audio') is not True:
                return prepare_vr(session=self)
            try:route=audio.OculusVRAudio()
            except (OSError,RuntimeError):
                return prepare_vr(session=self)+' Could not read the current Windows audio settings.'
            result=prepare_vr(session=self)
            if not self.active:return result
            try:route.apply()
            except (OSError,RuntimeError) as exc:return result+' '+str(exc)
            self._audio_route=route
            return result+' Audio: Oculus Virtual Audio Device at 100%.'

    def watch(self,apps,initial,steam,begin,records,requested):
        import threading
        self._stop.clear()
        self._cleaning=False
        self.active=True
        def work():
            try:message=self._watch(apps,initial,steam,begin,records,requested)
            except Exception as exc:message='VR cleanup could not finish: '+str(exc)
            finally:
                with self.lock:
                    if self._audio_route is not None:
                        try:self._audio_route.restore()
                        except (OSError,RuntimeError):message+=' Windows could not fully restore the previous audio settings.'
                        finally:self._audio_route=None
                    self.active=False
                    self._cleaning=False
                    self._stop.clear()
            self.done(message)
        threading.Thread(target=work,daemon=True,name='VR session cleanup').start()

    def _watch(self,apps,initial,steam,begin,records,requested):
        bin_dir=_vr_bin(steam) if '@steamvr' in apps else None
        server_exe=bin_dir/'vrserver.exe' if bin_dir else None
        headset=_SteamVRHeadset(bin_dir)
        end=VREndDetector()
        seen=set()
        owned={}
        start=time.monotonic()
        close_steam_on_vr_exit=bool(steam and '@steamvr' in apps and _vr_preferences().get('close_steam_on_vr_exit') is True)
        meta_name=next((pathlib.Path(r['path']).name.lower() for r in records
                        if r.get('vr_token')==VR_META),None)
        try:
            while True:
                try:tasks=_vr_tasks()
                except (OSError,subprocess.SubprocessError):
                    if self._stop.is_set():
                        reason='VR unloaded'
                        break
                    end.observe(True,None)
                    self._stop.wait(2)
                    continue
                names={name for name,_ in tasks}
                signals=set()
                if steam and any(v in VR_DEFAULTS for v in apps) and 'steam.exe' in names:signals.add('Steam')
                if '@steamvr' in apps and 'vrserver.exe' in names:signals.add('SteamVR')
                if VR_META in apps and (META_PROCESSES.intersection(names) or (meta_name and meta_name in names)):
                    signals.add('Meta Quest Link')
                seen.update(signals)
                if close_steam_on_vr_exit and '@steam' not in owned:
                    client=_runtime_record(tasks,steam,0)
                    if client:owned['@steam']=client
                if time.monotonic()-start<=VR_STARTUP_SECONDS+5:
                    for token,exe,name in [('@steam',steam,'steam.exe'),('@steamvr',server_exe,'vrserver.exe')]:
                        if token not in owned and token in requested and name not in initial:
                            record=_runtime_record(tasks,exe,begin)
                            if record:owned[token]=record
                if self._stop.is_set():
                    reason='VR unloaded'
                    break
                reason=end.observe(seen<=signals,headset.read() if 'SteamVR' in signals else None)
                if reason:break
                if records and not any(v in VR_BUILTINS for v in apps) and not any(_alive(r) for r in records):
                    reason='VR apps closed'
                    break
                if any(v in VR_BUILTINS for v in apps) and not seen and not any(_alive(r) for r in records) and time.monotonic()-start>=VR_STARTUP_SECONDS+10:
                    return 'No VR session detected.'
                self._stop.wait(2)
        finally:headset.close()

        self._cleaning=True
        while True:
            left=self._cleanup(owned,bin_dir,steam,records)
            if not left:break
            self._stop.clear()
            self._cleaning=False
            self.done('Still open: '+', '.join(left)+'. Select Unload VR to retry.')
            self._stop.wait()
            self._cleaning=True
            reason='VR unloaded'
        if reason=='VR unloaded' and not owned and not records:
            reason='VR session ended. Apps already open were left running'
        return (reason+'. '+_focus_vr_return()).strip()

    def _cleanup(self,owned,bin_dir,steam,records):
        left=[]
        vr=owned.get('@steamvr')
        if vr and _alive(vr):
            stop=bin_dir/'vrstartup.exe'
            with _identity(vr) as h:
                if h and stop.is_file():_launch(stop,'VR','-shutdown',show=7)
            deadline=time.monotonic()+10
            while _alive(vr) and time.monotonic()<deadline:time.sleep(.25)
            if _alive(vr):left.append('SteamVR')
        client=owned.get('@steam')
        if client and _alive(client):
            # Do not shut down Steam underneath a session we did not start or could not stop.
            runtime={'vrserver.exe','vrcompositor.exe','vrmonitor.exe'}
            deadline=time.monotonic()+10
            while runtime & _vr_running() and time.monotonic()<deadline:time.sleep(.25)
            if runtime & _vr_running():
                left.append('Steam')
            else:
                with _identity(client) as h:
                    if h:_quiet_steam(steam,'VR','-shutdown')
                deadline=time.monotonic()+10
                while _alive(client) and time.monotonic()<deadline:time.sleep(.25)
                if _alive(client):left.append('Steam')
        for record in reversed(records):
            try:_request_close([record],seconds=4)
            except (OSError,RuntimeError):left.append(record['name'])
        return left


def prepare_vr(*, read=vr_app_list, find_steam=_steam_exe, installed=_vr_installed, find_meta=_meta_exe,
               running=_vr_running, start=_launch, quiet_start=None, quiet_status=None,
               sleep=time.sleep, clock=time.monotonic, session=None):
    if quiet_start is None:quiet_start=_quiet_steam if start is _launch else start
    if quiet_status is None:quiet_status=_watch_new_vr_status if start is _launch else lambda:None
    apps=read()
    if not apps:
        raise ValueError('Add an app under Settings → VR startup apps first.')
    steam=find_steam() if any(x in VR_DEFAULTS for x in apps) else None
    meta=find_meta() if VR_META in apps else None
    initial=running()
    missing=[]
    for v in apps:
        if v=='@steam' and 'steam.exe' not in initial and not steam:
            missing.append('Steam')
        elif v=='@steamvr' and 'vrserver.exe' not in initial and (not steam or not installed(steam)):
            missing.append('SteamVR')
        elif v==VR_META and not meta and not META_PROCESSES.intersection(initial):
            missing.append('Meta Quest Link')
        elif v not in VR_BUILTINS and not _app_path(v).is_file():
            missing.append(vr_name(v))
    if missing:
        raise FileNotFoundError('Not found: '+', '.join(missing)+'. Check Settings → VR startup apps.')
    requested=set()
    started=[]
    stamp=w.FILETIME()
    if session:_clock(c.byref(stamp))
    def ensure_steam():
        if 'steam.exe' not in initial and '@steam' not in requested:
            quiet_start(steam,'VR','-silent')
            requested.add('@steam')
    try:
        for i,v in enumerate(apps):
            if v=='@steam':
                if tuple(apps[i+1:i+2])!=('@steamvr',) or 'vrserver.exe' in initial:
                    ensure_steam()
            elif v=='@steamvr':
                if 'vrserver.exe' not in initial:
                    quiet_start(steam,'VR','-silent -applaunch 250820')
                    requested.update(('@steam',v))
                    if 'vrmonitor.exe' not in initial:quiet_status()
            elif v==VR_META:
                if not META_PROCESSES.intersection(initial) and meta.name.lower() not in initial:
                    record=start(meta,'VR')
                    if record:started.append(dict(record,vr_token=VR_META))
            else:
                path=_app_path(v)
                if path.suffix.lower()=='.exe' and path.name.lower() in initial:
                    continue
                record=start(path,'VR')
                # A returned record identifies only a new process, including for shortcuts.
                if record:started.append(record)
    finally:
        if session and (started or requested or any(v in VR_BUILTINS for v in apps)):
            session.watch(apps,initial,steam,_stamp(stamp),started,requested)
    if '@steamvr' in apps:
        if 'vrserver.exe' in initial:
            return 'SteamVR is running. Connect your headset using Steam Link.'
        end=clock()+VR_STARTUP_SECONDS
        while True:
            try:ready='vrserver.exe' in running()
            except (OSError,subprocess.SubprocessError):ready=False
            if ready:
                return 'SteamVR is running. Connect your headset using Steam Link.'
            left=end-clock()
            if left<=0:break
            sleep(min(.5,left))
        return 'SteamVR is taking longer than expected. Check Steam for a prompt while it finishes starting.'
    if VR_META in apps:return 'Meta Quest Link is open or starting. Connect your headset with Quest Link or Air Link.'
    return 'VR startup steps started. Open your headset app when ready.'


def show_vr_settings(parent):
    try:
        values=vr_app_list()
    except (OSError,ValueError) as ex:
        messagebox.showerror('VR startup apps',str(ex),parent=parent)
        values=[]
    dialog=theme.dialog_for(parent,'VR startup apps')
    theme.label(dialog,'Apps start in this order when you select Prepare VR.',
                wraplength=340,muted=True).pack(fill='x',pady=(0,8))
    listing=tk.Listbox(dialog,height=5,bg=theme.TILE,fg=theme.FG,exportselection=False,
                      selectbackground=theme.SELECTION,selectforeground=theme.FG)
    theme.rounded(listing); listing.pack(fill='x',pady=(0,6))
    row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x')
    detail=theme.label(dialog,'',muted=True,wraplength=340)
    detail.pack(fill='x',pady=(6,0))
    def selected():
        sel=listing.curselection()
        return sel[0] if sel else None
    def select(*_):
        i=selected()
        detail.configure(text='' if i is None else (values[i] if values[i] not in VR_BUILTINS else 'Detected from the Windows installation.'))
        for btn in (change,remove,up,down):
            btn.configure(state='normal' if i is not None else 'disabled')
        if i is not None:
            up.configure(state='disabled' if i==0 else 'normal')
            down.configure(state='disabled' if i+1==len(values) else 'normal')
    def render(i=None):
        listing.delete(0,'end')
        for v in values:listing.insert('end',vr_name(v))
        if i is not None and values:
            listing.selection_set(i); listing.see(i)
        select()
    def commit(new,i=None):
        try:_save(new,VR_CONFIG)
        except (OSError,ValueError) as ex:
            messagebox.showerror('VR startup apps','Could not save: '+str(ex),parent=dialog)
            return
        values[:]=new
        render(i)
    def choose(replace=False):
        i=selected() if replace else None
        if replace and i is None:return
        value=filedialog.askopenfilename(parent=dialog,title='Choose a VR app or shortcut',
                                        filetypes=[('Windows app or shortcut','*.exe *.lnk')])
        if not value:return
        try:
            path=_app_path(value)
            if not path.is_file():raise ValueError('The file could not be found.')
            if any(os.path.normcase(x)==os.path.normcase(str(path)) for j,x in enumerate(values) if j!=i):
                raise ValueError('That app is already listed.')
        except (OSError,ValueError) as ex:
            messagebox.showerror('VR startup apps',str(ex),parent=dialog);return
        new=values[:]
        if i is None:i=len(new);new.append(str(path))
        else:new[i]=str(path)
        commit(new,i)
    def delete():
        i=selected()
        if i is None:return
        new=values[:];new.pop(i)
        commit(new,min(i,len(new)-1) if new else None)
    def move(step):
        i=selected()
        if i is None or not 0<=i+step<len(values):return
        new=values[:];new[i],new[i+step]=new[i+step],new[i]
        commit(new,i+step)
    def add(label,action):
        button=theme.button(row,label,action,padx=5)
        button.pack(side='left',padx=(0,4))
        return button
    add('+ Add',choose)
    change=add('Replace',lambda:choose(True))
    remove=add('Remove',delete)
    up=add('Up',lambda:move(-1))
    down=add('Down',lambda:move(1))
    presets=tk.Frame(dialog,bg=theme.BG);presets.pack(fill='x',pady=(6,0))
    theme.button(presets,'Use Steam + SteamVR',lambda:commit(vr_preset(values,VR_DEFAULTS),0)).pack(side='left',fill='x',expand=True,padx=(0,3))
    theme.button(presets,'Use Meta Quest Link',lambda:commit(vr_preset(values,[VR_META]),0)).pack(side='left',fill='x',expand=True,padx=(3,0))
    return_row=tk.Frame(dialog,bg=theme.BG);return_row.pack(fill='x',pady=(8,0))
    current_return=vr_return_app()
    return_label=theme.label(return_row,'Return focus: '+(current_return.stem if current_return else 'Off'),
                             muted=True,wraplength=165)
    return_label.pack(side='left',fill='x',expand=True)
    def set_return(value):
        try:_save({**_vr_preferences(),'return_app':value},VR_PREFERENCES)
        except OSError as ex:
            messagebox.showerror('VR startup apps',str(ex),parent=dialog);return
        target=vr_return_app()
        return_label.configure(text='Return focus: '+(target.stem if target else 'Off'))
    def choose_return():
        value=filedialog.askopenfilename(parent=dialog,title='Choose an app to refocus after VR',
                                        filetypes=[('Windows executables','*.exe')])
        if value:
            try:
                path=_app_path(value)
                if path.suffix.lower()!='.exe' or not path.is_file():raise ValueError('Choose an existing .exe file.')
            except (OSError,ValueError) as ex:
                messagebox.showerror('VR startup apps',str(ex),parent=dialog);return
            set_return(str(path))
    theme.button(return_row,'Choose app...',choose_return,padx=5).pack(side='left',padx=3)
    theme.button(return_row,'Off',lambda:set_return(None),padx=5).pack(side='left')
    close_steam=tk.BooleanVar(master=dialog,value=_vr_preferences().get('close_steam_on_vr_exit') is True)
    def toggle_close_steam():
        value=close_steam.get()
        try:_save({**_vr_preferences(),'close_steam_on_vr_exit':value},VR_PREFERENCES)
        except OSError as ex:
            close_steam.set(not value)
            messagebox.showerror('VR startup apps',str(ex),parent=dialog)
    tk.Checkbutton(dialog,text='Quit Steam when SteamVR ends (even if Steam was already open)',
                   variable=close_steam,command=toggle_close_steam,bg=theme.BG,fg=theme.FG,
                   activebackground=theme.BG,activeforeground=theme.FG,selectcolor=theme.TILE,
                   wraplength=315,justify='left',anchor='w').pack(fill='x',pady=(6,0))
    listing.bind('<<ListboxSelect>>',select)
    dialog.bind('<Escape>',lambda _:dialog.destroy())
    render()
    return theme.open_dialog(dialog)
