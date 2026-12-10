import re
"""Local first-run setup. Reading devices and saving a profile do not switch modes."""
import json,os,queue,subprocess,threading,tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import ttk,messagebox
import audio_modes as audio
import display_modes as displays
import companion_ui as theme

def ps(script,overlay=None):
    command=subprocess.run(['powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-Command',script],
        capture_output=True,text=True,encoding='utf-8',env={**os.environ,**(overlay or {})},timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW,check=True)
    return json.loads(command.stdout)

def enumerate_controllers(*,include_embedded=False):
    data=ps(r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$devices=@(Get-PnpDevice -PresentOnly | Where-Object {$_.Status -eq 'OK' -and $_.Class -in @('HIDClass','XnaComposite')})
$out=@(foreach($d in $devices){
 if ($d.InstanceId -like 'HID\*' -or $d.Class -eq 'XnaComposite'){
  $id=[string]$d.InstanceId
  $ids=@((Get-PnpDeviceProperty -InstanceId $id -KeyName 'DEVPKEY_Device_CompatibleIds' -ErrorAction SilentlyContinue).Data)
  $dual=$id -match 'VID(?:_|&(?:0002)?)054C.*PID(?:_|&)0(CE6|DF2)(?![0-9A-F])'
  $looksLikeGamepad=($d.Class -eq 'XnaComposite' -or $dual -or $d.FriendlyName -eq 'HID-compliant game controller' -or @($ids -match 'HID_DEVICE_SYSTEM_GAME|HID_DEVICE_UP:0001_U:000[45]').Count)
  if($looksLikeGamepad){
   $ancestor=$id;$embedded=$false
   for($step=0;$step -lt 4 -and $ancestor;$step++){
    if($ancestor -eq 'USB\VID_045E&PID_028E\1DD5F3D'){$embedded=$true;break}
    if($id -notmatch 'VID_045E&PID_028E'){break}
    $ancestor=(Get-PnpDeviceProperty -InstanceId $ancestor -KeyName 'DEVPKEY_Device_Parent' -ErrorAction SilentlyContinue).Data
   }
   if(!$embedded -or $env:ALLY_LIST_EMBEDDED -eq '1'){
    $name=if($embedded){'Ally built-in gamepad'}elseif($dual){if($id -match '0DF2'){'DualSense Edge Wireless Controller'}else{'DualSense Wireless Controller'}}else{$d.FriendlyName}
    [pscustomobject]@{id=$id;name=$name; embedded=$embedded}
   }
  }
 }
})
ConvertTo-Json -InputObject $out -Compress
""",{'ALLY_LIST_EMBEDDED':'1' if include_embedded else '0'})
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
        raise RuntimeError('For a PC layout, connect your desktop display and leave the built-in screen on.')
    output=endpoint or roles[1]
    if output not in endpoints:raise RuntimeError('Select an available desktop audio output.')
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
    prior=read(path);desk=read(profile)
    theme.label(d,'Handheld audio playback device',font=(theme.FACE,10,'bold')).pack(fill='x')
    hand=ttk.Combobox(d,state='readonly',width=43);theme.rounded(hand);hand.pack(fill='x',pady=(2,7))
    theme.label(d,'Desktop audio playback device',font=(theme.FACE,10,'bold')).pack(fill='x')
    dock=ttk.Combobox(d,state='readonly',width=43);theme.rounded(dock);dock.pack(fill='x',pady=(2,3))
    pc=tk.BooleanVar(d,False)
    theme.checkbox(d,'Save current display layout for PC Mode',pc).pack(fill='x',pady=(1,4))
    theme.label(d,'PC Mode is designed for a dock with an audio output and one or more external displays. Connect your setup before saving this optional layout.',
                muted=True,wraplength=345).pack(fill='x',pady=(0,6))
    theme.label(d,'External controller (optional)',font=(theme.FACE,10,'bold')).pack(fill='x')
    gamepad=ttk.Combobox(d,state='readonly',width=43);theme.rounded(gamepad);gamepad.pack(fill='x',pady=(2,5))
    devices=[]; outputs=[]
    controller_timer=None
    def schedule_controller(delay,callback):
        nonlocal controller_timer
        if controller_timer is not None:d.after_cancel(controller_timer)
        def run():
            nonlocal controller_timer
            controller_timer=None
            callback()
        controller_timer=d.after(delay,run)
    def cancel_controller(event):
        nonlocal controller_timer
        if event.widget is d and controller_timer is not None:
            d.after_cancel(controller_timer)
            controller_timer=None
    d.bind('<Destroy>',cancel_controller,add='+')
    status=theme.label(d,'Saving won’t switch modes.',muted=True,wraplength=345)
    def selected(widget,values,default=None):
        index=widget.current()
        return values[index] if 0<=index<len(values) else default
    def load_controllers():
        previous=selected(gamepad,devices)
        results=queue.Queue()
        refresh_pad.configure(state='disabled')
        status.configure(text='Looking for controllers...')
        def scan():
            try:results.put((True,enumerate_controllers()))
            except Exception:results.put((False,[]))
        def display_results():
            try:ok,items=results.get_nowait()
            except queue.Empty:
                schedule_controller(100,display_results)
                return
            if previous and all(x['id']!=previous['id'] for x in items):
                items.insert(0,{**previous,'name':previous['name'].removesuffix(' (not detected)')+' (not detected)'})
            devices[:]=[None]+items
            gamepad['values']=['Do not require a controller']+[f"{i}. {x['name']}" for i,x in enumerate(items,1)]
            gamepad.current(next((i for i,x in enumerate(items,1) if previous and x['id']==previous['id']),0))
            refresh_pad.configure(state='normal')
            if ok and any(not x['name'].endswith(' (not detected)') for x in items):
                status.configure(text='Saving won’t switch modes.')
            else:
                status.configure(text='No controllers found. Connect one and refresh, or skip.' if ok
                                 else 'Couldn’t detect controllers. Refresh or skip.')
        threading.Thread(target=scan,daemon=True).start()
        schedule_controller(100,display_results)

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
    refresh_pad=theme.button(tools,'Refresh controllers',load_controllers)
    refresh_pad.pack(side='left')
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
    theme.open_dialog(d)
    schedule_controller(50,load_controllers)
    return d


# Used only by the installer after the user opts into a button change.
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
from datetime import datetime
import stat
import sys

def _ghelper_running(names=('ghelper.exe','g-helper.exe')):

    kernel = c.WinDLL('kernel32', use_last_error=True)

    ulong_ptr = c.c_size_t



    class Entry(c.Structure):

        _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD),

                    ('heap', ulong_ptr), ('module', w.DWORD), ('threads', w.DWORD),

                    ('parent', w.DWORD), ('priority', w.LONG), ('flags', w.DWORD),

                    ('exe', c.c_wchar * 260)]



    snapshot = kernel.CreateToolhelp32Snapshot

    snapshot.argtypes = (w.DWORD, w.DWORD)

    snapshot.restype = w.HANDLE

    first = kernel.Process32FirstW

    follow = kernel.Process32NextW

    for fn in (first, follow):

        fn.argtypes = (w.HANDLE, c.POINTER(Entry))

        fn.restype = w.BOOL

    close = kernel.CloseHandle

    close.argtypes = (w.HANDLE,)

    close.restype = w.BOOL

    handle = snapshot(2, 0)

    if not handle or handle == w.HANDLE(-1).value:

        raise OSError('Could not check whether G-Helper is running. Nothing changed.')

    entry = Entry()

    entry.size = c.sizeof(entry)

    try:

        if first(handle, c.byref(entry)):

            while True:

                if entry.exe.casefold() in names:

                    return True

                if not follow(handle, c.byref(entry)):

                    break

        if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES

            raise OSError('Could not finish checking for G-Helper. Nothing changed.')

        return False

    finally:

        close(handle)





def _ghelper_parse(raw):

    def unique(pairs):

        out = {}

        for key, val in pairs:

            if key in out:

                raise ValueError('Duplicate setting: ' + key)

            out[key] = val

        return out

    try:

        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique)

    except (ValueError, UnicodeError) as exc:

        raise RuntimeError('G-Helper configuration could not be read safely. Nothing changed.') from exc

    if not isinstance(data, dict):

        raise RuntimeError('G-Helper configuration has an unexpected shape. Nothing changed.')

    return data






def _gh_original(path):
    for item in (path.parent,path):
        if item.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise RuntimeError('G-Helper settings use a linked path. Use Show me how instead.')
    with path.open('rb') as source:
        raw=source.read(1024*1024+1)
    if len(raw)>1024*1024:
        raise RuntimeError('G-Helper settings are too large to edit safely.')
    return raw,_ghelper_parse(raw)


def _gh_token(data):
    snapshot=[(k in data,data.get(k)) for k in ('cc','cc_custom')]
    return sha256(json.dumps(snapshot,sort_keys=True,ensure_ascii=True).encode('ascii')).hexdigest()


def _gh_bound(data,launcher):
    value=data.get('cc_custom')
    return (data.get('cc')=='custom' and isinstance(value,str) and
            os.path.normcase(value.strip().strip('"'))==os.path.normcase(str(launcher)))


def _gh_probe(path,launcher):
    _,data=_gh_original(path)
    state='already' if _gh_bound(data,launcher) else 'confirm' if data.get('cc') else 'new'
    return f'{state}:{_gh_token(data)}'


def _gh_bind(path,launcher,token,approved,running=_ghelper_running):
    if running():raise RuntimeError('Quit G-Helper from its tray icon before applying the binding.')
    raw,data=_gh_original(path)
    if _gh_bound(data,launcher):return 'Command Center already opens Ally Companion Beta.'
    if _gh_token(data)!=token or (data.get('cc') and not approved):
        raise RuntimeError('The Command Center assignment changed or was not approved. Retry setup.')
    data['cc']='custom'
    data['cc_custom']=f'"{launcher}"'
    _gh_write(path,raw,data,running,'Ally-Companion-before-CC-')
    return 'Command Center now opens Ally Companion Beta. Reopen G-Helper to try it.'


def _gh_restore_info(path,launcher):
    raw,current=_gh_original(path)
    if not _gh_bound(current,launcher):
        raise RuntimeError('The Command Center Button no longer points to Ally Companion. Nothing changed.')
    pattern=r'Ally-Companion-before-CC-\d{8}-\d{6}-\d{6}\.json'
    backups=sorted((p for p in path.parent.glob('Ally-Companion-before-CC-*.json')
                    if re.fullmatch(pattern,p.name)),reverse=True)
    if not backups:
        raise RuntimeError('No previous Command Center assignment was saved.')
    old_raw,previous=_gh_original(backups[0])
    if _gh_bound(previous,launcher):
        raise RuntimeError('The saved assignment already points to Ally Companion.')
    token=sha256(_gh_token(current).encode('ascii')+backups[0].name.encode('ascii')+old_raw).hexdigest()
    return raw,current,previous,token


def _gh_restore(path,launcher,token,running=_ghelper_running):
    if running():raise RuntimeError('Quit G-Helper from its tray icon before restoring the binding.')
    raw,current,previous,expected=_gh_restore_info(path,launcher)
    if token!=expected:raise RuntimeError('The saved assignment changed. Nothing was restored.')
    for key in ('cc','cc_custom'):
        if key in previous:current[key]=previous[key]
        else:current.pop(key,None)
    _gh_write(path,raw,current,running,'Ally-Companion-before-restore-')
    return 'The previous Command Center Button assignment was restored.'


def _gh_write(path,raw,data,running,backup_prefix):
    payload=(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode('utf-8')
    assert _ghelper_parse(payload)==data
    backup=path.parent/(backup_prefix+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')
    with backup.open('xb') as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())
    with NamedTemporaryFile(prefix='.ally-cc-',suffix='.tmp',dir=path.parent,delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if running() or _gh_original(path)[0]!=raw:
            raise RuntimeError('G-Helper restarted or its settings changed. The binding was not changed.')
        os.replace(tmp,path)
        if _gh_original(path)[0]!=payload:
            raise RuntimeError('The binding could not be verified. The prior settings were backed up.')
    finally:
        tmp.unlink(missing_ok=True)



# Original RC71L built-in gamepad control; firmware report documented at
# https://github.com/seerge/g-helper/blob/main/app/Ally/AllyControl.cs
import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import functools
import re
import time
import uuid
import winreg

_HID_GUID=(c.c_ubyte*16).from_buffer_copy(uuid.UUID('4d1e55b2-f16f-11cf-88cb-001111000030').bytes_le)
_PREFIX=r'\\?\hid#vid_0b05&pid_1abe&mi_02&col01#'
_PAD=r'USB\VID_045E&PID_028E\1DD5F3D'

@functools.lru_cache(maxsize=1)
def supported_model():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\BIOS') as key:
            maker=winreg.QueryValueEx(key,'SystemManufacturer')[0]
            model=winreg.QueryValueEx(key,'SystemProductName')[0]
        return maker.casefold()=='asustek computer inc.' and bool(re.fullmatch(r'ROG Ally RC71L(?:_RC71L)?',model,re.I))
    except OSError:
        return False

def _api(dll,name,args,ret):
    f=getattr(dll,name)
    f.argtypes=args
    f.restype=ret
    return f

def control_interface():
    if not supported_model():return None
    cm=c.WinDLL('cfgmgr32')
    size=_api(cm,'CM_Get_Device_Interface_List_SizeW',(c.POINTER(w.ULONG),c.c_void_p,w.LPCWSTR,w.ULONG),w.ULONG)
    enum=_api(cm,'CM_Get_Device_Interface_ListW',(c.c_void_p,w.LPCWSTR,w.LPWSTR,w.ULONG,w.ULONG),w.ULONG)
    for _ in range(3):
        count=w.ULONG()
        if size(c.byref(count),c.byref(_HID_GUID),None,0) or not 1<=count.value<=65536:
            raise OSError('Could not read the Ally control interface list.')
        buf=c.create_unicode_buffer(count.value)
        rc=enum(c.byref(_HID_GUID),None,buf,count.value,0)
        if rc==0:
            matches=[s for s in buf[:].split('\0') if s.casefold().startswith(_PREFIX) and
                     s.casefold().endswith('#{4d1e55b2-f16f-11cf-88cb-001111000030}')]
            return matches[0] if len(matches)==1 else None
        if rc!=0x1a:break  # CR_BUFFER_SMALL: retry when device topology changes.
    raise OSError('Could not read the Ally control interface list.')

def enabled():
    if control_interface() is None:return None
    cm=c.WinDLL('cfgmgr32')
    locate=_api(cm,'CM_Locate_DevNodeW',(c.POINTER(w.ULONG),w.LPWSTR,w.ULONG),w.ULONG)
    status=_api(cm,'CM_Get_DevNode_Status',(c.POINTER(w.ULONG),c.POINTER(w.ULONG),w.ULONG,w.ULONG),w.ULONG)
    node=w.ULONG()
    rc=locate(c.byref(node),c.create_unicode_buffer(_PAD),0)
    if rc==0x0d:return False  # CR_NO_SUCH_DEVNODE
    if rc:raise OSError('Could not check the built-in gamepad.')
    flags,problem=w.ULONG(),w.ULONG()
    if status(c.byref(flags),c.byref(problem),node.value,0):
        raise OSError('Could not check the built-in gamepad.')
    if problem.value:raise OSError('Windows reports a problem with the built-in gamepad.')
    return bool(flags.value & 0x08)  # DN_STARTED

class _Caps(c.Structure):
    _fields_=[('usage',w.USHORT),('page',w.USHORT),('input',w.USHORT),('output',w.USHORT),
              ('feature',w.USHORT),('rest',w.USHORT*27)]

@contextmanager
def _handle(path,access):
    k=c.WinDLL('kernel32',use_last_error=True)
    open_=_api(k,'CreateFileW',(w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE),w.HANDLE)
    close=_api(k,'CloseHandle',(w.HANDLE,),w.BOOL)
    h=open_(path,access,3,None,3,0,None)
    if h is None or h==c.c_void_p(-1).value:raise c.WinError(c.get_last_error())
    try:yield h
    finally:close(h)

def _validated_caps(h):
    hid=c.WinDLL('hid',use_last_error=True)
    get=_api(hid,'HidD_GetPreparsedData',(w.HANDLE,c.POINTER(c.c_void_p)),w.BOOL)
    free=_api(hid,'HidD_FreePreparsedData',(c.c_void_p,),w.BOOL)
    get_caps=_api(hid,'HidP_GetCaps',(c.c_void_p,c.POINTER(_Caps)),w.LONG)
    pp=c.c_void_p()
    if not get(h,c.byref(pp)):raise OSError('Could not validate the ASUS control interface.')
    try:
        caps=_Caps()
        if get_caps(pp,c.byref(caps))!=0x00110000 or caps.feature!=64 or caps.page<0xff00:
            raise OSError('The ASUS control interface does not match the supported Ally hardware.')
    finally:free(pp)

def probe():
    path=control_interface()
    if path is None:return False
    with _handle(path,0xC0000000) as h:_validated_caps(h)
    return True

def _embedded_write(target):
    path=control_interface()
    if path is None:raise OSError('The supported Ally gamepad interface was not found.')
    with _handle(path,0xC0000000) as h:
        _validated_caps(h)
        hid=c.WinDLL('hid',use_last_error=True)
        send=_api(hid,'HidD_SetFeature',(w.HANDLE,c.c_void_p,w.ULONG),w.BOOL)
        data=(c.c_ubyte*64)(0x5a,0xd1,0x0b,0x01,0x01 if target else 0x02)
        if not send(h,c.byref(data),len(data)):raise c.WinError(c.get_last_error())

def set_enabled(target,*,read=enabled,write=_embedded_write,sleep=time.sleep):
    initial=read()
    if initial is None:raise OSError('Built-in gamepad control is unavailable.')
    if initial==target:return
    write(target)
    for _ in range(16):
        sleep(.25)
        try:
            if read()==target:return
        except OSError:
            continue  # Windows may briefly rebuild the gamepad device.
    if not target:
        # Avoid leaving the only built-in gamepad in an unverified state.
        try:write(True)
        except OSError:pass
    raise RuntimeError('Windows did not confirm the gamepad change. Check the Embedded Controller setting in G-Helper or Armoury Crate.')

from types import SimpleNamespace
embedded_gamepad=SimpleNamespace(supported_model=supported_model,enabled=enabled,probe=probe,set_enabled=set_enabled)

if __name__=='__main__':
    try:
        launcher=Path(__file__).resolve().parent.parent/'Ally Companion.exe'
        path=Path(os.environ['APPDATA'])/'GHelper'/'config.json'
        if not launcher.is_file():raise RuntimeError('The installed Ally Companion launcher was not found.')
        if sys.argv[1:]==['--ghelper-probe']:
            print(_gh_probe(path,launcher))
        elif len(sys.argv)==4 and sys.argv[1]=='--ghelper-bind' and sys.argv[3] in ('replace','new'):
            print(_gh_bind(path,launcher,sys.argv[2],sys.argv[3]=='replace'))
        elif sys.argv[1:]==['--ghelper-restore-probe']:
            print('restore:'+_gh_restore_info(path,launcher)[3])
        elif len(sys.argv)==3 and sys.argv[1]=='--ghelper-restore':
            print(_gh_restore(path,launcher,sys.argv[2]))
        else:raise RuntimeError('Unknown installer operation.')
    except (OSError,RuntimeError,ValueError) as ex:
        print(str(ex))
        sys.exit(1)
