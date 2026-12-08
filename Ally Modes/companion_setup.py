"""Local first-run setup. Reading devices and saving a profile do not switch modes."""
import json,os,subprocess,tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import ttk,messagebox
import audio_modes as audio
import display_modes as displays
import companion_ui as theme

WARNING=("BETA: Still in testing on the original ASUS ROG Ally Z1 Extreme (RC71L). "
         "Other systems have not been tested. Use at your own risk, or modify the included source for your needs. "
         "This public beta never enables, disables, or remaps controllers.")

def ps(script,overlay=None):
    command=subprocess.run(['powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-Command',script],
        capture_output=True,text=True,encoding='utf-8',env={**os.environ,**(overlay or {})},timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW,check=True)
    return json.loads(command.stdout)

def enumerate_controllers():
    data=ps(r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$devices=@(Get-PnpDevice -PresentOnly | Where-Object {$_.Status -eq 'OK' -and $_.Class -in @('HIDClass','XnaComposite')})
$out=@(foreach($d in $devices){
 if ($d.InstanceId -like 'HID\*' -or $d.Class -eq 'XnaComposite'){
  $ids=@((Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName 'DEVPKEY_Device_CompatibleIds' -ErrorAction SilentlyContinue).Data)
  if ($d.Class -eq 'XnaComposite' -or @($ids -match 'HID_DEVICE_SYSTEM_GAME|HID_DEVICE_UP:0001_U:000[45]').Count){
   [pscustomobject]@{id=$d.InstanceId;name=$d.FriendlyName}
  }
 }
})
ConvertTo-Json -InputObject $out -Compress
""")
    return [x for x in data if isinstance(x,dict) and x.get('id') and x.get('name')]

def controller_present(device_id):
    return bool(ps(r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$d=Get-PnpDevice -InstanceId $env:ALLY_BETA_GAMEPAD -PresentOnly -ErrorAction SilentlyContinue
ConvertTo-Json -InputObject ([bool]($d|Where-Object {$_.Status -eq 'OK'})) -Compress
""",{'ALLY_BETA_GAMEPAD':device_id}))

def write(path,data):
    with NamedTemporaryFile(mode='w',dir=path.parent,encoding='utf-8',delete=False) as file:
        tmp=Path(file.name)
        json.dump(data,file,indent=2)
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def read(path):
    try:value=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
    return value if isinstance(value,dict) else {}

def snapshot(endpoint=None):
    layout=displays.pack(*displays.query())
    endpoints,roles=audio.inspect()
    if not any(displays.is_panel(x) for x in layout['devices']) or not any(not displays.is_panel(x) for x in layout['devices']):
        raise RuntimeError('For a PC layout, connect your desk display and leave the built-in screen on.')
    output=endpoint or roles[1]
    if output not in endpoints:raise RuntimeError('Select an available desk audio output.')
    layout.update(baseline_audio_ids=list(endpoints),dock_audio=output,capture_audio_roles=roles)
    return layout

def capture(profile,endpoint=None):
    data=snapshot(endpoint);write(profile,data);return data

def save_setup(path,profile,handheld,controller=None,desk_output=None,save_desk=False):
    if handheld not in audio.inspect()[0]:raise RuntimeError('Choose an available handheld audio output.')
    layout=snapshot(desk_output) if save_desk else None
    config={'handheld_audio':handheld}
    if controller:config.update(controller_id=controller['id'],controller_name=controller['name'])
    if layout is not None:write(profile,layout)
    write(path,config)

def open_setup(parent,path,profile):
    d=theme.dialog_for(parent,'Ally Companion Beta setup')
    if not parent.winfo_viewable():d.transient('')
    theme.label(d,'First-time setup',font=(theme.FACE,13,'bold')).pack(fill='x',pady=(0,5))
    theme.label(d,WARNING,wraplength=345).pack(fill='x',pady=(0,9))
    prior=read(path);desk=read(profile)
    theme.label(d,'Handheld playback device',font=(theme.FACE,10,'bold')).pack(fill='x')
    hand=ttk.Combobox(d,state='readonly',width=43);hand.pack(fill='x',pady=(2,7))
    theme.label(d,'Desk playback device (for PC Mode)',font=(theme.FACE,10,'bold')).pack(fill='x')
    dock=ttk.Combobox(d,state='readonly',width=43);dock.pack(fill='x',pady=(2,3))
    pc=tk.BooleanVar(d,False)
    theme.checkbox(d,'Save current display layout for PC Mode',pc).pack(fill='x',pady=(1,4))
    theme.label(d,'Optional. Connect your desk monitor(s) first. Leave unchecked if setting up handheld only.',
                muted=True,wraplength=345).pack(fill='x',pady=(0,6))
    theme.label(d,'External controller (optional Console check)',font=(theme.FACE,10,'bold')).pack(fill='x')
    gamepad=ttk.Combobox(d,state='readonly',width=43);gamepad.pack(fill='x',pady=(2,5))
    devices=[]; outputs=[]
    status=theme.label(d,'Saving does not switch your displays, audio, or controls.',muted=True,wraplength=345)
    def selected(widget,values,default=None):
        index=widget.current()
        return values[index] if 0<=index<len(values) else default
    def load_controllers():
        previous=selected(gamepad,devices)
        if previous is None and prior.get('controller_id'):
            previous={'id':prior['controller_id'],'name':prior.get('controller_name','Previous choice')}
        try:
            items=enumerate_controllers()
            if previous and all(x['id']!=previous['id'] for x in items):items.insert(0,previous)
            devices[:]=[None]+items
            gamepad['values']=['Do not require a controller']+[f"{i}. {x['name']}" for i,x in enumerate(items,1)]
            gamepad.current(next((i for i,x in enumerate(items,1) if previous and x['id']==previous['id']),0))
        except Exception:
            devices[:]=[None]+([previous] if previous else [])
            gamepad['values']=['Do not require a controller']+([previous['name']] if previous else [])
            gamepad.current(int(bool(previous)))
            status.configure(text='Controller detection did not complete. Choose no requirement or try Refresh controllers.')
    def refresh_audio():
        previous_hand=selected(hand,outputs,prior.get('handheld_audio'))
        previous_dock=selected(dock,outputs,desk.get('dock_audio'))
        endpoints,roles=audio.inspect()
        outputs[:]=sorted(endpoints,key=lambda k:(endpoints[k].casefold(),k))
        labels=[f'{i}. {endpoints[key]}' for i,key in enumerate(outputs,1)]
        for widget,preferred in ((hand,previous_hand),(dock,previous_dock)):
            widget['values']=labels
            key=preferred if preferred in outputs else roles[1]
            if key in outputs:widget.current(outputs.index(key))
            elif outputs:widget.current(0)
            else:widget.set('')
    def save():
        try:save_setup(path,profile,selected(hand,outputs),selected(gamepad,devices),selected(dock,outputs),pc.get())
        except Exception as ex:messagebox.showerror('First-time setup',str(ex),parent=d);return
        d.destroy()
    tools=tk.Frame(d,bg=theme.BG);tools.pack(fill='x',pady=(0,5))
    theme.button(tools,'Refresh controllers',load_controllers).pack(side='left')
    theme.button(tools,'Refresh audio',refresh_audio).pack(side='right')
    status.pack(fill='x',pady=(2,6))
    controls=tk.Frame(d,bg=theme.BG);controls.pack(fill='x')
    theme.button(controls,'Save setup',save,primary=True).pack(side='right')
    theme.button(controls,'Cancel',d.destroy).pack(side='right',padx=(0,5))
    try:refresh_audio()
    except Exception as ex:status.configure(text='Could not list audio outputs: '+str(ex))
    devices[:]=[None]+([{'id':prior['controller_id'],'name':prior.get('controller_name','Previous choice')}] if prior.get('controller_id') else [])
    gamepad['values']=['Do not require a controller']+([devices[1]['name']] if len(devices)>1 else [])
    gamepad.current(len(devices)-1)
    return theme.open_dialog(d)
