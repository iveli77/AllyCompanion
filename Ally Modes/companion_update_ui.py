"""UI for explicit, user-approved release installs."""
import queue
import threading
import tkinter as tk
import companion_ui as theme
import companion_update as update


def open_updater(parent,root,quit_app):
    dialog=theme.dialog_for(parent,'Ally Companion updates')
    title=theme.label(dialog,'Checking GitHub for updates...',font=(theme.FACE,11,'bold'),wraplength=345)
    title.pack(fill='x',pady=(0,8))
    row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x',side='bottom')
    cancel=theme.button(row,'Close',dialog.destroy)
    cancel.pack(side='right')
    events=queue.Queue()
    def run(fn):
        def work():
            try:events.put((True,fn()))
            except Exception as ex:events.put((False,str(ex)))
        threading.Thread(target=work,daemon=False).start()
    run(update.check_release)
    def poll():
        if not dialog.winfo_exists():return
        try:ok,result=events.get_nowait()
        except queue.Empty:dialog.after(100,poll);return
        if not ok:title.configure(text='Could not check for updates:\n'+result);resize();return
        if result is None:title.configure(text='You have the latest version.');return
        title.configure(text='Ally Companion '+result['tag']+' is available')
        notes=tk.Text(dialog,width=43,height=9,wrap='word',bg=theme.TILE,fg=theme.FG,
                      font=(theme.FACE,9),relief='flat',padx=5,pady=5)
        notes.insert('1.0',result['notes'] or 'No release notes were provided.')
        notes.configure(state='disabled');notes.pack(fill='both',pady=(0,8))
        def install():
            go.configure(state='disabled');cancel.configure(state='disabled')
            dialog.protocol('WM_DELETE_WINDOW',lambda:None)
            dialog.bind('<Escape>',lambda _:'break')
            title.configure(text='Downloading and verifying the update...')
            run(lambda:update.prepare(root,result))
            dialog.after(100,finish)
        def finish():
            try:success,value=events.get_nowait()
            except queue.Empty:dialog.after(100,finish);return
            if success:
                try:update.start_worker(value)
                except OSError as ex:success=False;value=str(ex)
            if success:
                dialog.destroy();quit_app();return
            title.configure(text='Update not installed:\n'+value)
            go.configure(state='normal');cancel.configure(state='normal')
            dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
            dialog.bind('<Escape>',lambda _:dialog.destroy())
            resize()
        go=theme.button(row,'Install & restart',install,primary=True)
        go.pack(side='right',padx=(0,6));resize()
    def resize():
        dialog.update_idletasks()
        dialog.geometry(f'{max(theme.WIDTH-28,dialog.winfo_reqwidth())}x{dialog.winfo_reqheight()}')
    theme.open_dialog(dialog);dialog.after(100,poll)
    return dialog
