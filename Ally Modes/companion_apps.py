import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import time
import json
import os
import pathlib
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
import companion_ui as theme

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


def _launch(app, mode):
    started = w.FILETIME()
    info = ShellExecuteInfo()
    info.cbSize, info.fMask = c.sizeof(info), 0x540  # process handle, synchronous shell, no error UI
    info.file, info.show = str(app), 1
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


def launch_for(mode):
    """Start opted-in apps for a successfully applied mode; return nonfatal warnings."""
    try:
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
            record = _launch(app, mode)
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
