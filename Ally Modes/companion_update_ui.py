"""UI for explicit, user-approved release installs."""
import queue
import threading
import time
import tkinter as tk
import companion_ui as theme
import companion_update as update


class BadgeMonitor:
    """Check release metadata while the main window is open. Never downloads an asset."""
    REFRESH_SECONDS = 30 * 60
    RETRY_SECONDS = 10 * 60

    def __init__(self,paint):
        self.paint=paint
        self.channel=None
        self.next_check=0
        self.waiting=False
        self.generation=0
        self.results=queue.Queue()

    def tick(self,allow_beta,visible):
        now=time.monotonic()
        if allow_beta!=self.channel:
            self.channel=allow_beta
            self.next_check=now
            self.generation+=1
            self.paint(False)
        try:token,ok,release=self.results.get_nowait()
        except queue.Empty:pass
        else:
            self.waiting=False
            if token==self.generation:
                self.next_check=now+(self.REFRESH_SECONDS if ok else self.RETRY_SECONDS)
                if ok:self.paint(release is not None)
        if not visible or self.waiting or now<self.next_check:
            return
        token=self.generation
        self.waiting=True
        def query():
            try:value=update.check_release(allow_beta)
            except Exception:self.results.put((token,False,None))
            else:self.results.put((token,True,value))
        threading.Thread(target=query,daemon=True).start()

    def record_manual(self,allow_beta,release):
        if allow_beta!=self.channel:
            self.channel=allow_beta
        self.generation+=1
        self.next_check=time.monotonic()+self.REFRESH_SECONDS
        self.paint(release is not None)


def open_updater(parent,root,quit_app,allow_beta=False,on_check=None):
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
    run(lambda:update.check_release(allow_beta))
    def poll():
        if not dialog.winfo_exists():return
        try:ok,result=events.get_nowait()
        except queue.Empty:dialog.after(100,poll);return
        if not ok:title.configure(text='Could not check for updates:\n'+result);resize();return
        if on_check is not None:on_check(allow_beta,result)
        if result is None:
            title.configure(text="You're up to date.")
            channel='stable or beta' if allow_beta else 'stable'
            theme.label(dialog,'No newer '+channel+' release is available.',muted=True).pack(fill='x',pady=(0,8))
            resize()
            return
        title.configure(text='Ally Companion '+result['tag']+(' beta' if result['prerelease'] else '')+' is available')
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
