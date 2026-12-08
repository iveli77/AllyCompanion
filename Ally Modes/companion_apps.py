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


def _save(data):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=CONFIG.parent,
                                     suffix='.tmp', delete=False) as f:
        tmp = pathlib.Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, CONFIG)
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
    for value in apps:
        try:
            app = _app_path(value)
            key = os.path.normcase(str(app.resolve()))
            if key in seen:
                continue
            seen.add(key)
            if not app.is_file():
                raise FileNotFoundError('App or shortcut not found.')
            if app.suffix.lower() == '.lnk':
                os.startfile(str(app))
            else:
                os.startfile(str(app), cwd=str(app.parent))
        except (OSError, ValueError) as ex:
            name = pathlib.Path(value).name if isinstance(value, str) else 'Unknown app'
            warnings.append(f'{name}: {ex}')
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
    enabled = tk.BooleanVar(dialog)
    draft = {}
    for mode in modes:
        entry = original.get(mode, {})
        if not isinstance(entry, dict):
            entry = {}
        paths = entry.get('apps', [])
        draft[mode] = dict(enabled=entry.get('enabled') is True,
                           apps=[p for p in paths if isinstance(p, str)] if isinstance(paths, list) else [])

    def set_enabled():
        draft[mode_var.get()]['enabled'] = enabled.get()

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
    listbox.pack(side='left', fill='both', expand=True)
    row = tk.Frame(dialog, bg=bg)
    row.pack(fill='x')

    def button(label, command):
        choice = theme.button(row,label,command,primary=label=='Save',padx=6)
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
        if replace:
            apps[index] = str(app)
        else:
            index = len(apps)
            apps.append(str(app))
        render(selected=index)

    def remove():
        selected = listbox.curselection()
        if selected:
            apps = draft[mode_var.get()]['apps']
            apps.pop(selected[0])
            render(selected=min(selected[0], len(apps)-1) if apps else None)

    def save():
        try:
            data = _read()
            data.update(draft)
            _save(data)
        except (OSError, ValueError) as ex:
            messagebox.showerror('Optional app launch', str(ex), parent=dialog)
            return
        dialog.destroy()

    button('+ Add app', choose)
    replace_btn = button('Replace…', lambda: choose(True))
    remove_btn = button('Remove', remove)
    button('Save', save)
    button('Cancel', dialog.destroy)
    listbox.bind('<<ListboxSelect>>', select_refresh)
    listbox.bind('<Double-Button-1>', lambda _: choose(True))
    mode_var.trace_add('write', render)
    dialog.bind('<Escape>', lambda _: dialog.destroy())
    render()
    return theme.open_dialog(dialog)
