
import json, os, pathlib, re, subprocess, sys, time, threading, queue, tkinter as tk
from datetime import datetime
import display_modes as displays
import audio_modes as audio
import companion_setup as setup
from companion_setup import embedded_gamepad as built_in_pad
import companion_ui as theme
import companion_apps as mode_apps
import companion_update as updater

HERE=pathlib.Path(__file__).resolve().parent
ROOT=HERE.parent
PROFILE=HERE/'Desk layout.json'
SETUP=HERE/'Setup.json'
APPLIED_MODE=HERE/'Current mode.json'
DESK_CONNECTION=HERE/'Desk connection.json'
SCREEN_POSITIONS=HERE/'Screen positions.json'
CREATE_NO_WINDOW=0x08000000
MODES=('Handheld','PC','Console','TV')
def configuration():
 data=optional_json(SETUP)
 return data if isinstance(data,dict) else {}
def safe_restore(s):
 p,m=displays.restore(s)
 displays.activate(p,m,True)
def capture():
 with mode_lock():
  return setup.capture(PROFILE,None)

def mode_for_layout(active, endpoint, endpoints, saved=None, desk=None):
 externals=sorted(k for k,v in active.items() if not displays.is_panel(v))
 panel=any(displays.is_panel(v) for v in active.values())
 if saved and saved.get('mode') in MODES and endpoint and not (saved['mode']=='Handheld' and not panel):
  if saved.get('external')==externals and saved.get('audio')==endpoint:return saved['mode']
 if not externals and panel and endpoint==configuration().get('handheld_audio'):
  return 'Handheld'
 if desk and endpoint and endpoint==desk.get('dock_audio'):
  expected=sorted(d['key'] for d in desk['devices'] if not displays.is_panel(d))
  if expected and externals==expected:return 'PC'
 return None

def current_mode():
 try:
  active=displays.devices(displays.query()[0])
  endpoints,roles=audio.inspect()
  saved=json.loads(APPLIED_MODE.read_text(encoding='utf-8')) if APPLIED_MODE.is_file() else None
  desk=json.loads(PROFILE.read_text(encoding='utf-8')) if PROFILE.is_file() else None
  return mode_for_layout(active,roles[1],endpoints,saved,desk)
 except (OSError,ValueError,KeyError,RuntimeError):return None

def remember_applied_mode(mode):
 try:
  active=displays.devices(displays.query()[0])
  _,roles=audio.inspect()
  applied={'mode':mode,'external':sorted(k for k,v in active.items() if not displays.is_panel(v)),'audio':roles[1]}
  temp=APPLIED_MODE.with_suffix('.new')
  temp.write_text(json.dumps(applied),encoding='utf-8')
  os.replace(temp,APPLIED_MODE)
 except (OSError,ValueError,RuntimeError):
  pass  # A cosmetic indicator must not turn a successful mode switch into an error.

def read_screen_positions():
 if not SCREEN_POSITIONS.exists():return {}
 data=json.loads(SCREEN_POSITIONS.read_text(encoding='utf-8'))
 if not isinstance(data,dict):raise RuntimeError('Saved screen positions could not be read.')
 return data

def topology_id(keys):
 return json.dumps(sorted(keys),separators=(',',':'))

def remember_positions(snapshot):
 devices=snapshot['devices']
 if not any(displays.is_panel(x) for x in devices) or not any(not displays.is_panel(x) for x in devices):return
 if displays.pair_is_duplicated(displays.restore(snapshot)[0]):return
 positions=read_screen_positions()
 positions[topology_id(x['key'] for x in devices)]=snapshot
 tmp=SCREEN_POSITIONS.with_suffix('.new')
 tmp.write_text(json.dumps(positions),encoding='utf-8')
 os.replace(tmp,SCREEN_POSITIONS)

def recall_positions(keys,desk=None):
 saved=read_screen_positions().get(topology_id(keys))
 if saved is None and desk and set(keys)=={x['key'] for x in desk['devices']}:saved=desk
 return displays.restore(saved) if saved else None


UNDO=HERE/'Last switch.json'
AUTO=HERE/'Auto switch.json'
PREFERENCES=HERE/'Companion settings.json'

def write_json(path,data):
 tmp=path.with_suffix('.new')
 tmp.write_text(json.dumps(data),encoding='utf-8')
 os.replace(tmp,path)

def optional_json(path):
 return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None

def save_console_gamepad(device):
 # Preserve the completed setup and unrelated preferences.
 with mode_lock():
  config=optional_json(SETUP)
  if not isinstance(config,dict) or not config.get('handheld_audio'):
   raise RuntimeError('Complete First-time setup before changing the Console gamepad.')
  if device:
   if device.get('embedded'):raise ValueError('Choose an external controller for the Console check.')
   config.update(controller_id=device['id'],controller_name=device['name'])
  else:
   config.pop('controller_id',None)
   config.pop('controller_name',None)
  setup.write(SETUP,config)


def save_console_builtin(enabled):
 with mode_lock():
  config=configuration()
  if not config.get('handheld_audio'):
   raise RuntimeError('Complete First-time setup before changing Console gamepads.')
  setup.write(SETUP,{**config,'console_builtin_gamepad':bool(enabled)})

def console_builtin_status(mode,config):
 if mode!='Console' or config.get('console_builtin_gamepad') is not True:return ''
 try:
  if not built_in_pad.supported_model():
   return 'Ally gamepad control unavailable on this model.'
  if built_in_pad.enabled() is not True:built_in_pad.set_enabled(True)
  return 'Ally gamepad on'
 except (OSError,RuntimeError,ValueError):
  return 'Could not confirm the Ally gamepad is on.'

def desk_settings():
 return optional_json(PROFILE) or {'devices':[],'baseline_audio_ids':[]}

def remember_desk_connection(signature,mode):
 try:
  record={'displays':sorted(signature[0]),'audio':signature[1],'mode':mode} if signature else {}
  if optional_json(DESK_CONNECTION)!=record:write_json(DESK_CONNECTION,record)
 except (OSError,ValueError):pass


def prior_desk_connection(signature):
 try:
  record=optional_json(DESK_CONNECTION)
  if isinstance(record,dict):
   if record.get('displays')==sorted(signature[0]) and record.get('audio')==signature[1]:
    mode=record.get('mode')
    return mode if mode in ('PC','Handheld') else None
   return None
  if record is not None:return None
  # Migrate older builds that have an applied mode, but no history yet.
  applied=optional_json(APPLIED_MODE)
  if (isinstance(applied,dict) and applied.get('mode')=='PC' and
      applied.get('external')==sorted(signature[0]) and applied.get('audio')==signature[1]):
   return 'PC'
  if (isinstance(applied,dict) and applied.get('mode')=='Handheld' and applied.get('external')==[]):
   # If Windows itself has already lit up the exact saved desk screens,
   # this is a return to the desk, not a deliberate panel-only desktop.
   active=displays.devices(displays.query()[0])
   if {k for k,d in active.items() if not displays.is_panel(d)}==signature[0]:
    return 'Handheld'
 except (OSError,ValueError,RuntimeError):pass
 return None


def desk_auto_observation():
 if not SETUP.is_file() or not PROFILE.is_file():return None,None
 from companion_auto import desk_connection
 desk=desk_settings()
 known=frozenset(d['key'] for d in desk['devices'] if not displays.is_panel(d))
 dock=desk.get('dock_audio')
 if not known or not dock or not configuration().get('handheld_audio'):return None,None
 signature=(known,dock)
 saved=optional_json(APPLIED_MODE)
 if isinstance(saved,dict) and saved.get('mode') in ('Console','TV'):
  return signature,'other'
 available_paths,_=displays.query(1)
 active_paths,_=displays.query()
 def scan(paths):
  found={}
  for p in paths:
   if not p.target.available:continue
   device=displays.identify(p)
   if device is None:raise RuntimeError('A connected display could not be identified.')
   found[device['key']]=device
  return found
 available=scan(available_paths)
 active=scan(active_paths)
 if not active or not active.keys()<=available.keys():return signature,None
 connected=frozenset(k for k,d in available.items() if not displays.is_panel(d))
 panel_only=len(active)==1 and displays.is_panel(next(iter(active.values())))
 if not any(displays.is_panel(d) for d in available.values()):return signature,None
 dock_ready=connected==known and dock in audio.inspect()[0]
 return signature,desk_connection(known,connected,panel_only,dock_ready)


def power_notice():
 class Status(c.Structure):
  _fields_=[('ac',c.c_ubyte),('flag',c.c_ubyte),('percent',c.c_ubyte),('reserved',c.c_ubyte),('seconds',c.c_uint32),('full',c.c_uint32)]
 state=Status()
 api=c.WinDLL('kernel32').GetSystemPowerStatus
 api.argtypes=(c.POINTER(Status),);api.restype=wt.BOOL
 if not api(c.byref(state)) or state.ac==255:return 'check','Could not check'
 return ('connected','Connected') if state.ac==1 else ('missing','Not connected (optional)')

def ready_to_play():
 desk=desk_settings()
 candidates=displays.wired_candidates(desk)
 if len(candidates)==1:
  name=candidates[0]['name']
  heading='Display found for Console Mode.'
  rows=[('Display','connected',name)]
  endpoints,_=audio.inspect()
  endpoint=audio.display_audio(endpoints,desk['baseline_audio_ids'],name)
  rows.append(('Audio','connected',endpoints[endpoint]) if endpoint else
              ('Audio','check','No display audio found. Keep the current output if available.'))
 elif candidates:
  heading='Choose a display when you switch to Console Mode.'
  rows=[('Display','check',', '.join(x['name'] for x in candidates))]
 else:
  heading='Connect a TV or monitor that is not part of your saved desktop layout.'
  rows=[('Display','missing','Not detected')]
 try:
  config=configuration()
  name=config.get('controller_name')
  if name:
   connected=setup.controller_present(config['controller_id'])
   rows.append(('Controller','connected' if connected else 'missing',
                ('Connected' if connected else 'Not connected')+' ('+name+')'))
  else:rows.append(('Controller','optional','None selected (optional)'))
 except (KeyError,OSError,RuntimeError,ValueError,subprocess.SubprocessError):
  rows.append(('Controller','check','Could not check'))
 rows.append(('Power',*power_notice()))
 return heading,rows

def display_signature(snapshot):
 live=displays.restore(snapshot)
 geometry=displays.geometry(live)
 paths=displays.active_by_key(live[0])
 return {k:[list(v),paths[k].target.refresh.num,paths[k].target.refresh.den,paths[k].target.rotation] for k,v in geometry.items()}

def save_undo(previous,roles,previous_mode):
 now=displays.pack(*displays.query())
 if not all(roles):raise RuntimeError('Windows did not report all previous audio outputs.')
 write_json(UNDO,{'previous':previous,'roles':roles,'mode':previous_mode,'current':display_signature(now),
                  'current_roles':audio.inspect()[1]})

def restore_audio_roles(roles):
 for _ in range(15):
  current,_=audio.inspect()
  if all(not e or e in current for e in roles):
   audio.set_roles(roles);return
  time.sleep(.25)
 raise RuntimeError('A previous audio output did not come back online.')

def override_audio(endpoint):
 with mode_lock():
  active,before=audio.inspect()
  if endpoint not in active:raise RuntimeError('That output disconnected. Reopen the audio picker.')
  if before==[endpoint]*3:return 'Audio already set: '+active[endpoint]
  mode=current_mode()
  undo=None
  try:
   data=optional_json(UNDO)
   if data and before==data.get('current_roles') and display_signature(displays.pack(*displays.query()))==data.get('current'):
    undo=data
  except (OSError,RuntimeError,ValueError,KeyError):pass
  try:audio.set_roles([endpoint]*3)
  except Exception:
   try:audio.set_roles(before)
   except Exception as ex:raise RuntimeError('Audio change failed and Windows could not restore every prior output.') from ex
   raise
  if mode:remember_applied_mode(mode)
  detail='Audio output: '+active[endpoint]
  if undo is not None:
   try:write_json(UNDO,{**undo,'current_roles':[endpoint]*3})
   except OSError:detail+=' / Undo still protects the previous audio snapshot.'
  return detail


def undo_switch():
 with mode_lock():
  data=optional_json(UNDO)
  if not data:raise RuntimeError('No mode switch to undo yet.')
  old=displays.pack(*displays.query())
  _,roles=audio.inspect()
  if display_signature(old)!=data['current'] or roles!=data['current_roles']:
   raise RuntimeError('Display or audio settings changed after the switch. Undo left them alone.')
  previous=data['previous'];p,m=displays.restore(previous)
  expected={d['key'] for d in previous['devices']}
  if set(displays.devices(p))!=expected:
   raise RuntimeError('Reconnect the previous displays before undoing.')
  displays.activate(p,m)
  switched=False
  try:
   displays.activate(p,m,True);switched=True
   for _ in range(12):
    live=displays.query()
    if set(displays.devices(live[0]))==expected and displays.matches_positions(displays.geometry((p,m)),displays.geometry(live)):break
    time.sleep(.25)
   else:raise RuntimeError('Windows did not restore the previous screen positions.')
   restore_audio_roles(data['roles'])
   UNDO.unlink()
  except Exception as err:
   failed=[]
   if switched:
    try:safe_restore(old)
    except Exception:failed.append('display')
    try:restore_audio_roles(roles)
    except Exception:failed.append('audio')
   raise RuntimeError(str(err)+(' Could not restore: '+', '.join(failed)+'.' if failed else ' Current settings restored.')) from err
  remember_applied_mode(data['mode'])
  return 'Previous display and audio settings restored. Apps left open.'

def launch_after_mode(mode):
 try:
  from companion_apps import launch_for
  warning=launch_for(mode)
  if isinstance(warning,str):return warning
  return '; '.join(warning or ())
 except Exception as ex:
  return 'Startup apps could not be opened: '+str(ex)


def switch(mode,check=False,*,display_key=None,auto_approved=None,automatic=False,app_answer=None,desk_transition=None):
 with mode_lock():
  if desk_transition is not None and desk_auto_observation()!=(desk_transition,mode):
   raise RuntimeError('The desk connection changed again; nothing applied.')
  def before_apply():
   if automatic or auto_approved is not None:return
   outgoing=current_mode()
   if outgoing is None:
    # An audio override can clear the visual mode indicator.
    try:
     saved=optional_json(APPLIED_MODE)
     outgoing=saved.get('mode') if isinstance(saved,dict) else None
    except (OSError,ValueError):pass
   mode_apps.before_switch(outgoing,mode,app_answer)
  result=switch_inner(mode,check,display_key=display_key,auto_approved=auto_approved,before_apply=before_apply)
  if not check:
   remember_applied_mode(mode)
   if desk_transition is None:
    warning=launch_after_mode(mode)
    if warning:result+='\n'+warning
  return result
def switch_inner(mode,check=False,*,display_key=None,auto_approved=None,before_apply=None):
 if mode not in MODES:raise ValueError('Unknown mode')
 tv_display=mode in ('Console','TV')
 if mode=='PC' and not PROFILE.exists():raise RuntimeError('While docked in your usual layout, click Save layout for PC Mode once.')
 if not SETUP.is_file():raise RuntimeError('Complete First-time setup before switching modes.')
 desk=desk_settings()
 config=configuration()
 selected=config.get('controller_id')
 if mode=='Console' and selected and not setup.controller_present(selected):
  raise RuntimeError('Connect your selected Console gamepad or change it in the Gamepads menu.')
 before_audio,roles=audio.inspect()
 p,m,expected,target=(displays.tv_plan(desk,recall_positions,key=display_key,auto_approved=auto_approved)
                      if tv_display else displays.get_plan(mode,desk))
 if tv_display:display_key=target['key']
 old=displays.pack(*displays.query())
 if mode=='Handheld':
  endpoint=configuration().get('handheld_audio')
  if endpoint not in before_audio:raise RuntimeError('Choose an available handheld audio output in First-time setup.')
 elif mode=='PC':
  endpoint=desk['dock_audio']
  if endpoint not in before_audio: raise RuntimeError('Reconnect your saved desk audio device or update First-time setup.')
 else:endpoint=None
 if check:return 'Validated '+mode+'; no settings changed.'
 if before_apply:before_apply()
 previous_mode=current_mode()
 remember_positions(old)
 if tv_display:
  # Revalidate the exact selection before applying.
  p,m,expected,target=displays.tv_plan(desk,recall_positions,key=display_key,auto_approved=auto_approved)
 def complete():
  summary=mode_summary(mode,target,audio_summary,builtin_summary)
  try:save_undo(old,roles,previous_mode)
  except Exception:
   try:UNDO.unlink(missing_ok=True)
   except OSError:pass
   summary+=' / Undo unavailable for this switch.'
  return summary
 audio_summary=None
 display_touched=audio_touched=False
 try:
  if set(expected)!={x['key'] for x in old['devices']} or mode=='PC' or tv_display:
   displays.activate(p,m,True,allow=tv_display);display_touched=True
  for _ in range(12):
   current=set(displays.devices(displays.query()[0]))
   if current==set(expected):break
   time.sleep(.25)
  else:raise RuntimeError('The intended monitors did not become active.')
  if tv_display:
   for _ in range(6):
    now,now_roles=audio.inspect()
    endpoint=audio.display_audio(now,desk['baseline_audio_ids'],target['name'])
    if endpoint:break
    time.sleep(.25)
   if endpoint:audio_summary='Display audio: '+now[endpoint]
   else:
    wanted=[prior if prior in now else current for prior,current in zip(roles,now_roles)]
    if wanted!=now_roles:
     audio_touched=True
     audio.set_roles(wanted)
    audio_summary=('Existing audio kept' if all(not prior or prior in now for prior in roles)
                   else 'Original audio unavailable; Windows audio fallback')
  if endpoint:
   audio_touched=True
   audio.set_roles([endpoint]*3)
 except Exception as err:
  failed=[]
  if display_touched:
   try:safe_restore(old)
   except Exception:failed.append('display')
  if audio_touched or display_touched:
   try:
    for _ in range(6):
     if all(not a or a in audio.inspect()[0] for a in roles):break
     time.sleep(.3)
    audio.set_roles(roles)
   except Exception:failed.append('audio')
  raise RuntimeError(str(err)+(' Could not restore: '+', '.join(failed)+'.' if failed else ' Previous settings restored.')) from err
 builtin_summary=console_builtin_status(mode,config)
 return complete()

def mode_summary(mode,target=None,audio_summary=None,builtin_summary=''):
 if mode=='PC':return 'Saved desk layout  /  saved audio output'
 if mode=='Handheld':return 'Built-in display  /  saved audio output'
 if mode in ('Console','TV'):
  controls=builtin_summary or 'controller state unchanged'
  return target['name']+' + Ally screen  /  '+(audio_summary or 'Display audio if available')+'  /  '+controls
 raise ValueError('Unknown mode')
def preview_console_projection(duplicate):
 with mode_lock():
  if current_mode()!='Console':raise RuntimeError('Switch to Console Mode first.')
  live=displays.query()
  keys=displays.console_pair(displays.devices(live[0]))
  if not keys:raise RuntimeError('Turn on the Ally screen with one external display active.')
  if displays.pair_is_duplicated(live[0])==duplicate:raise RuntimeError('The layout already changed. Try again.')
  old=displays.pack(*live)
  _,previous_roles=audio.inspect()
  if duplicate:
   remember_positions(old)
   p,m=displays.duplicate_plan(keys,live)
  else:
   saved=recall_positions(keys)
   if saved and set(displays.devices(saved[0]))==set(keys) and not displays.pair_is_duplicated(saved[0]):
    try:displays.activate(*saved);p,m=saved
    except OSError:p,m=displays.layout(keys,live,allow=True,primary=keys[0],unclone=True)
   else:p,m=displays.layout(keys,live,allow=True,primary=keys[0],unclone=True)
  applied=False
  try:
   displays.activate(p,m,True,allow=duplicate);applied=True
   for _ in range(12):
    observed=displays.query()
    if set(displays.devices(observed[0]))==set(keys) and displays.pair_is_duplicated(observed[0])==duplicate:
     if audio.inspect()[1]!=previous_roles:restore_audio_roles(previous_roles)
     return old,display_signature(displays.pack(*observed))
    time.sleep(.15)
   raise RuntimeError('Windows did not confirm the requested layout.')
  except Exception:
   if applied:
    try:
     if set(displays.devices(displays.query(1)[0]))>=set(keys):safe_restore(old)
    finally:
     if audio.inspect()[1]!=previous_roles:restore_audio_roles(previous_roles)
   raise

def panel_toggle(check=False):
 with mode_lock():
  live=displays.query()
  old=displays.pack(*live)
  desk=json.loads(PROFILE.read_text(encoding='utf-8')) if PROFILE.exists() else None
  p,m,expected,on=displays.panel_toggle_plan(live,lambda keys:recall_positions(keys,desk))
  wanted=displays.geometry((p,m))
  if set(wanted)!=set(expected):raise RuntimeError('Could not verify the planned screen positions.')
  if check:return 'Validated '+('turning on' if on else 'turning off')+' the Ally screen; no settings changed.'
  active_audio,roles=audio.inspect()
  if not on:remember_positions(old)
  try:
   displays.activate(p,m,True,allow=on)
   for _ in range(12):
    observed=displays.geometry(displays.query())
    if set(observed)==set(expected) and displays.matches_positions(wanted,observed):break
    time.sleep(.25)
   else:raise RuntimeError('Windows did not confirm the requested screen positions.')
   now,newroles=audio.inspect()
   if roles!=newroles and all(not endpoint or endpoint in now for endpoint in roles):audio.set_roles(roles)
  except Exception as ex:
   try:
    safe_restore(old)
    audio.set_roles(roles)
   except Exception as restore_ex:
    raise RuntimeError(f'{ex} Could not fully restore the previous layout: {restore_ex}') from ex
   raise RuntimeError(str(ex)+' Previous layout restored.') from ex
  return 'Ally screen '+('on' if on else 'off')+'; external displays kept active.'

def mode_icon(root,mode,size=24):
 path=HERE/'Icons'/f'{mode}-{size}.png'
 return tk.PhotoImage(master=root,file=str(path)) if path.is_file() else None

def format_timing(mode):
 w,h,hz=mode.timing()
 return f'{w} x {h}   |   {hz} Hz'

def display_picker(win,choices,*,approval=False,outputs=False,test=False):
 title='Audio output' if outputs else ('Approve wired display' if approval else 'Choose external display')
 dialog=theme.dialog_for(win,title)
 if not win.winfo_viewable():dialog.transient('')
 prompt=('Choose the Windows playback device. Your mode defaults stay unchanged.' if outputs else
         'Choose a display to use once or remember for future auto-switches.' if approval else
         'Select the TV or monitor to make primary.')
 theme.label(dialog,prompt,wraplength=345).pack(fill='x',pady=(0,8))
 row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x')
 listing=tk.Listbox(row,width=38,height=min(7,len(choices)),exportselection=False,font=(theme.FACE,10),
                    bg=theme.TILE,fg=theme.FG,selectbackground=theme.SELECTION,selectforeground=theme.FG)
 scroll=tk.Scrollbar(row,orient='vertical',command=listing.yview);listing.configure(yscrollcommand=scroll.set)
 theme.rounded(listing)
 listing.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
 for i,x in enumerate(choices,1):
  if outputs:listing.insert('end',x['name']+(' (current)' if x.get('current') else ''))
  else:
   port=displays.WIRED_OUTPUTS.get(x['tech'],'Wired')
   listing.insert('end',f"{i}. {x['name']} ({port}, port {x['connector']})")
 result=None
 def choose(remember=False):
  nonlocal result
  selected=listing.curselection()
  if selected:
   picked=choices[selected[0]]
   result=(picked,remember) if approval else picked['key']
   dialog.destroy()
 buttons=tk.Frame(dialog,bg=theme.BG);buttons.pack(fill='x',pady=(8,0))
 use=theme.button(buttons,'Use output' if outputs else 'Use once' if approval else 'Use display',
                  choose,primary=True,state='disabled')
 remember_button=theme.button(buttons,'Use & remember',lambda:choose(True),state='disabled') if approval else None
 use.pack(side='right')
 if remember_button:remember_button.pack(side='right',padx=(0,6))
 theme.button(buttons,'Cancel',dialog.destroy).pack(side='right',padx=(0,6))
 def refresh_choice(_):
  for button in (use,remember_button):
   if button:button.configure(state='normal' if listing.curselection() else 'disabled')
 listing.bind('<<ListboxSelect>>',refresh_choice)
 listing.bind('<Double-Button-1>',lambda _:choose())
 listing.bind('<Return>',lambda _:choose())
 dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
 theme.open_dialog(dialog);listing.focus_set()
 if test:
  assert listing.size()==len(choices)
  dialog.after_idle(lambda:(listing.selection_set(min(1,len(choices)-1)),choose(approval)))
 win.wait_window(dialog)
 return result


GHELPER_NOTE='G-Helper is optional but highly recommended as a lighter alternative to Armoury Crate SE that lets you map the Command Center Button to launch Ally Companion.'

def ghelper_detected():
 config_dir=os.environ.get('APPDATA')
 if config_dir and (pathlib.Path(config_dir)/'GHelper'/'config.json').is_file():return True
 try:return setup._ghelper_running()
 except OSError:return False

def ghelper_settings(parent,root):
 frame=tk.Frame(parent,bg=theme.BG)
 detected=ghelper_detected()
 theme.label(frame,'G-Helper Users' if detected else 'Pairs best with G-Helper',font=(theme.FACE,11,'bold')).pack(fill='x')
 status=theme.label(frame,'',muted=True,wraplength=344)
 def download():
  import webbrowser
  if not webbrowser.open('https://github.com/seerge/g-helper/releases/latest'):
   status.configure(text='Could not open the browser. See github.com/seerge/g-helper/releases.')
 if not detected:
  theme.button(frame,'Download G-Helper',download,anchor='w').pack(fill='x',pady=(4,4))
  status.configure(text=GHELPER_NOTE)
 else:
  launcher=root/'Ally Companion.exe'
  hint='Assigning backs up the current binding. G-Helper may briefly restart.'
  theme.label(frame,'Command Center Button').pack(fill='x',pady=(4,0))
  row=tk.Frame(frame,bg=theme.BG)
  row.pack(fill='x',pady=(3,4))
  def refresh():
   assign.configure(state='disabled')
   restore.configure(state='disabled')
   try:
    path=pathlib.Path(os.environ['APPDATA'])/'GHelper'/'config.json'
    already=setup._gh_probe(path,launcher).startswith('already:')
   except (KeyError,OSError,ValueError,RuntimeError):
    return 'Could not read the current assignment. Start G-Helper and reopen Settings.'
   if not already:
    assign.configure(state='normal')
    return hint
   try:setup._gh_restore_info(path,launcher)
   except (OSError,ValueError,RuntimeError):pass
   else:restore.configure(state='normal')
   return 'Already assigned to Ally Companion.'
  def action(revert):
   assign.configure(state='disabled');restore.configure(state='disabled')
   status.configure(text='Updating the Command Center Button...')
   try:
    proc=subprocess.Popen([str(launcher),'--ghelper-restore' if revert else '--ghelper-setup'],
                          cwd=root,creationflags=CREATE_NO_WINDOW)
   except OSError as ex:
    status.configure(text='Could not open Command Center setup: '+str(ex))
    refresh()
    return
   def poll():
    code=proc.poll()
    if code is None:frame.after(200,poll);return
    message=refresh()
    status.configure(text=message if code==0 else 'Setup could not start. Run G-Helper and try again.')
   frame.after(200,poll)
  assign=theme.button(row,'Assign to Ally Companion',lambda:action(False),padx=6)
  restore=theme.button(row,'Restore previous assignment',lambda:action(True),padx=6)
  assign.pack(side='left',fill='x',expand=True,padx=(0,4))
  restore.pack(side='left',fill='x',expand=True)
  status.configure(text=refresh())
 status.pack(fill='x')
 return frame

def app(selftest=False, toggle_poll=None, start_hidden=False, test_settings=False):
 try:preferences=optional_json(PREFERENCES) or {}
 except (OSError,ValueError):preferences={}
 if not isinstance(preferences,dict):preferences={}
 if start_hidden and preferences.get('tray') is not True:return
 theme.set_scheme(preferences.get('theme','Dark'))
 win=tk.Tk();win.withdraw();win.title('Ally Companion Beta')
 bg,tile,border,fg,muted,selected=theme.BG,theme.TILE,theme.EDGE,theme.FG,theme.MUTED,theme.RED
 accent=fg
 win.configure(bg=bg);win.resizable(False,False);win.minsize(365,1);win.geometry(f'{theme.WIDTH}x410')
 shell=tk.Frame(win,bg=bg,padx=15,pady=8);shell.pack(fill='both',expand=True)
 footer=tk.Frame(shell,bg=bg);footer.pack(side='bottom',fill='x',pady=(6,0))
 header=tk.Frame(shell,bg=bg);header.pack(fill='x')
 def set_title_icon():
  variant='Day' if theme.SCHEME=='Day' else 'Dark'
  try:win.iconbitmap(str(HERE/'Icons'/('Companion Tray '+variant+'.ico')))
  except tk.TclError:pass
 set_title_icon()
 heading=theme.heading(header,'Mode','mode',11)
 heading.pack(side='left',fill='x',expand=True)
 grid=tk.Frame(shell,bg=bg);grid.pack(fill='x',pady=(4,0))
 grid.columnconfigure(0,weight=1,uniform='mode');grid.columnconfigure(1,weight=1,uniform='mode')
 from tkinter import messagebox
 from companion_auto import TvArrivalDetector,DeskModeDetector,arrival_action
 from companion_apps import show_settings
 jobs=queue.Queue();probes=queue.Queue();buttons=[];tiles={}
 busy=probe_pending=False
 tray=tray_menu=None
 detector=TvArrivalDetector()
 desk_detector=DeskModeDetector()
 desk_results=queue.Queue()
 desk_pending=False
 desk_bootstrap=True
 auto_mode=None
 approved={}
 def load_auto():
  try:
   data=optional_json(AUTO) or {}
   mode=data.get('mode')
   entries=data.get('approved',{})
   if not isinstance(entries,dict):entries={}
   return mode if mode in ('TV','Console') else None,{k:v for k,v in entries.items() if isinstance(v,str)}
  except (OSError,ValueError,AttributeError):return None,{}
 def edit_auto(parent=win):
  nonlocal auto_mode,detector,approved
  dialog=theme.dialog_for(parent,'Display auto-switch')
  theme.label(dialog,'When a wired display connects',font=(theme.FACE,11,'bold')).pack(fill='x')
  theme.label(dialog,'Runs only while the Ally Companion panel is visible.',muted=True).pack(fill='x',pady=(0,8))
  choice=tk.StringVar(dialog,value=auto_mode or 'Off')
  theme.options(dialog,[('Off','Off'),('TV','TV Mode'),('Console','Console Mode')],choice).pack(fill='x')
  theme.label(dialog,'HDMI is automatic. Other wired displays ask first. The saved PC setup and connections already present when you enable this are ignored.',
              muted=True,wraplength=344).pack(fill='x',pady=(8,10))
  restoring=False
  theme.label(dialog,'Remembered non-HDMI displays',font=(theme.FACE,10,'bold')).pack(fill='x')
  row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x',pady=(3,8))
  names=tk.Listbox(row,width=28,height=3,exportselection=False,bg=theme.TILE,fg=theme.FG,
                   selectbackground=theme.SELECTION,selectforeground=theme.FG)
  theme.rounded(names)
  names.pack(side='left',fill='x',expand=True)
  def repaint_list():
   names.delete(0,'end')
   for name in approved.values():names.insert('end',name)
   if not approved:names.insert('end','None')
  def commit_auto(mode,remembered):
   nonlocal auto_mode,detector,approved
   try:write_json(AUTO,{'mode':mode,'approved':remembered})
   except OSError as ex:
    messagebox.showerror('Display auto-switch','Could not save this change: '+str(ex),parent=dialog)
    return False
   auto_mode=mode if mode in ('TV','Console') else None
   approved=remembered
   detector=TvArrivalDetector()
   return True
  def forget():
   indices=names.curselection()
   if approved and indices:
    updated=dict(approved);updated.pop(list(updated)[indices[0]])
    if commit_auto(auto_mode or 'Off',updated):repaint_list()
  def change_mode(*_):
   nonlocal restoring
   if restoring or choice.get()==(auto_mode or 'Off'):return
   if not commit_auto(choice.get(),dict(approved)):
    restoring=True
    try:choice.set(auto_mode or 'Off')
    finally:restoring=False
  repaint_list()
  theme.button(row,'Forget',forget).pack(side='right',padx=(6,0))
  choice.trace_add('write',change_mode)
  dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
  return theme.open_dialog(dialog)

 def watch_tv():
  nonlocal probe_pending,approved
  try:
   token,devices=probes.get_nowait();probe_pending=False
   if token is detector and not busy and win.winfo_viewable() and not win.grab_current() and auto_mode:
    arrived=detector.arrivals(None if devices is None else (x['key'] for x in devices))
    key,choices=arrival_action(devices,arrived,approved)
    if key:setmode(auto_mode,display_key=key,auto_approved=frozenset(approved),automatic=True)
    elif choices:
     selection=display_picker(win,choices,approval=True)
     if selection:
      picked,remember=selection
      if remember:
       revised={**approved,picked['key']:picked['name']}
       try:write_json(AUTO,{'mode':auto_mode,'approved':revised})
       except OSError as ex:messagebox.showwarning('Ally Companion','Could not remember this display: '+str(ex),parent=win)
       else:approved=revised
      setmode(auto_mode,display_key=picked['key'],automatic=True)
  except queue.Empty:pass
  if auto_mode and win.winfo_viewable() and not busy and not probe_pending and not win.grab_current():
   token=detector;probe_pending=True
   def probe():
    try:devices=displays.wired_candidates(desk_settings())
    except Exception:devices=None
    probes.put((token,devices))
   threading.Thread(target=probe,daemon=True).start()
  win.after(950,watch_tv)
 def watch_desk():
  nonlocal desk_pending,desk_bootstrap
  enabled=preferences.get('desk_auto',True) is True
  visible=win.winfo_viewable()
  ready=enabled and not busy and not win.grab_current()
  if visible and not enabled:desk_bootstrap=False
  try:
   token,signature,observed=desk_results.get_nowait()
   desk_pending=False
   if ready and token is desk_detector:
    seeded=False
    if visible and desk_bootstrap and signature is not None and observed is not None:
     desk_bootstrap=False
     if observed in ('PC','Handheld'):
      desk_detector.seed(signature,prior_desk_connection(signature))
      seeded=True
    previous=desk_detector.settled
    target=desk_detector.observe(signature,observed)
    if target:
     setmode(target,automatic=True,desk_transition=signature)
    elif observed=='other' and (visible or not desk_bootstrap):
     remember_desk_connection(None,None)
    elif (visible or not desk_bootstrap) and desk_detector.settled and (seeded or desk_detector.settled!=previous):
     remember_desk_connection(signature,desk_detector.settled)
  except queue.Empty:pass
  if not ready:desk_detector.observe()
  if ready and not busy and not desk_pending:
   token=desk_detector
   desk_pending=True
   def probe():
    try:signature,observed=desk_auto_observation()
    except (OSError,ValueError,KeyError,RuntimeError,TypeError,AttributeError):signature=observed=None
    desk_results.put((token,signature,observed))
   threading.Thread(target=probe,daemon=True).start()
  win.after(950,watch_desk)
 def paint_selection(mode):
  for name,frame in tiles.items():
   frame.selected=name==mode;frame.repaint()
 details={'Handheld':'Built-in display and audio','PC':'Desk displays and dock audio','Console':'External display for gaming','TV':'External display for media'}
 def load_mode_icons():
  return {mode:(mode_icon(win,mode) if theme.SCHEME=='Day' else mode_icon(win,mode+' Menu',24)) or mode_icon(win,mode) for mode in MODES}
 icons=load_mode_icons()
 def apply_scheme(name):
  nonlocal bg,tile,border,fg,muted,selected,accent,icons
  old=theme.PALETTES[theme.SCHEME]
  theme.set_scheme(name)
  theme.recolor(win,old)
  bg,tile,border,fg,muted,selected=theme.BG,theme.TILE,theme.EDGE,theme.FG,theme.MUTED,theme.RED
  accent=fg
  replacements=load_mode_icons()
  for idx,mode in enumerate(MODES):
   fill,hover=theme.mode_colors(mode)
   buttons[idx].configure(bg=fill,activebackground=hover)
   mode_hints[mode].configure(bg=fill)
   if replacements[mode]:buttons[idx].configure(image=replacements[mode])
  icons=replacements
  for frame in tiles.values():frame.repaint()
  set_title_icon()
  if tray is not None:
   try:tray.set_icon(tray_icon_path())
   except (OSError,RuntimeError) as ex:status.set('Tray icon did not update: '+str(ex))
  theme.dark_titlebar(win)
  fit_menu()
 status=tk.StringVar(value='Choose a mode to switch.')
 label=tk.Label(shell,textvariable=status,wraplength=380,justify='left',fg=muted,bg=bg,font=('Segoe UI',9),anchor='w')
 def setmode(mode,*,display_key=None,auto_approved=None,audio_key=None,automatic=False,app_answer=None,desk_transition=None,gamepad_enabled=None):
  nonlocal busy,desk_detector
  if busy:return
  if desk_transition is None and mode in (*MODES,'Capture','Undo'):
   desk_detector=DeskModeDetector()
  busy=True
  cancel_reflow()
  for button in buttons:button.config(state='disabled')
  status.set({'Capture':'Saving desk layout...','Panel':'Switching the Ally screen...',
              'Ready':'Checking Console setup...','Audio':'Switching audio output...','Gamepad':'Changing the built-in gamepad...','Undo':'Restoring the previous setup...'}.get(mode,'Applying '+mode+' Mode...'))
  label.configure(fg=muted)
  def work():
   try:
    action={'Capture':lambda: 'Desk layout saved: '+', '.join(x['name'] for x in capture()['devices']),
            'Panel':panel_toggle,'Ready':ready_to_play,'Undo':undo_switch,'Audio':lambda:override_audio(audio_key),
            'Gamepad':lambda:change_builtin_gamepad(gamepad_enabled)}
    result=action[mode]() if mode in action else switch(mode,display_key=display_key,auto_approved=auto_approved,automatic=automatic,app_answer=app_answer,desk_transition=desk_transition)
    jobs.put((mode,True,result))
   except (displays.DisplayChoiceRequired,mode_apps.StartupAppsOpen) as ex:
    jobs.put((mode,False,(ex,display_key,auto_approved,automatic,app_answer)))
   except Exception as ex:jobs.put((mode,False,str(ex)))
  threading.Thread(target=work,daemon=False).start()
 def check():
  nonlocal busy,detector
  try:
   mode,ok,msg=jobs.get_nowait()
   busy=False
   if mode not in ('Ready','Audio','Gamepad'):detector=TvArrivalDetector()
   pending=None
   if not ok and isinstance(msg,tuple):
    pending,key,automatic_approved,automatic,app_answer=msg
    msg='Choose an external display.' if isinstance(pending,displays.DisplayChoiceRequired) else 'Startup apps are still open.' 
   status.set(('Console setup checked.' if ok else 'Could not check setup.') if mode=='Ready' else (msg if ok else 'Not applied: '+msg))
   label.configure(fg=accent if ok else theme.WARNING)
   if ok and preferences.get('desk_auto',True) is True and mode==desk_detector.settled:
    remember_desk_connection(desk_detector.signature,mode)
   paint_selection(mode if ok and mode in tiles else current_mode())
   for button in buttons:button.config(state='normal')
   refresh_audio_dropdown()
   refresh_builtin_gamepad()
   if mode=='Gamepad':scan_gamepads(force=True)
   refresh_extra_controls(mode if ok and mode in tiles else current_mode())
   undo_button.configure(state='normal' if UNDO.is_file() else 'disabled')
   if mode in (*MODES,'Panel','Undo'):schedule_reflow()
   else:fit_menu()
   if isinstance(pending,displays.DisplayChoiceRequired):
    key=display_picker(win,pending.choices)
    if key:setmode(mode,display_key=key,auto_approved=automatic_approved,automatic=automatic,app_answer=app_answer)
    else:status.set('Display selection cancelled.');fit_menu()
   elif isinstance(pending,mode_apps.StartupAppsOpen):
    answer=mode_apps.switch_prompt(win,mode,pending)
    if answer:setmode(mode,display_key=key,app_answer=answer)
    else:status.set('Mode switch cancelled.');fit_menu()
   elif mode=='Ready':
    if ok:theme.readiness_notice(win,*msg)
    else:theme.notice(win,'Console Readiness Check',msg,False)
  except queue.Empty:pass
  win.after(100,check)
 mode_hints={}
 for i,n in enumerate(MODES):
  fill,hover=theme.mode_colors(n)
  frame=theme.ModeTile(grid,n)
  frame.grid(row=i//2,column=i%2,sticky='nsew',padx=(0,3) if i%2==0 else (3,0),pady=(0,5))
  tiles[n]=frame
  button=tk.Button(frame,text=n,command=lambda z=n:setmode(z),font=('Segoe UI',11),bg=fill,fg=fg,activebackground=hover,activeforeground=fg,disabledforeground=muted,highlightthickness=0,relief='flat',cursor='hand2',padx=4,pady=2,bd=0,takefocus=True)
  if icons[n]:button.configure(image=icons[n],compound='left')
  button.pack(fill='x',padx=9,pady=(4,0));buttons.append(button)
  frame.outline.bind('<Button-1>',lambda _,b=button:b.invoke())
  hint=tk.Label(frame,text=details[n],font=('Segoe UI',8),fg=muted,bg=fill)
  mode_hints[n]=hint
  hint.pack(fill='x',padx=9,pady=(0,4))
  hint.bind('<Button-1>',lambda _,b=button:b.invoke())

  button.bind('<Return>',lambda _,b=button:b.invoke())
 def control_section(title,icon):
  section=tk.Frame(shell,bg=bg)
  tk.Frame(section,bg=border,height=1).pack(fill='x')
  theme.heading(section,title,icon).pack(fill='x',pady=(6,4))
  return section
 controls=control_section('Display controls','display')
 save=tk.Button(controls,text='Save layout for PC Mode',command=lambda:setmode('Capture'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 theme.rounded(save)
 buttons.append(save)
 save.bind('<Return>',lambda _:save.invoke())
 panel_button=tk.Button(controls,text='Ally screen',command=lambda:setmode('Panel'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 theme.rounded(panel_button)
 buttons.append(panel_button)
 panel_button.bind('<Return>',lambda _:panel_button.invoke())
 def resolution_dialog():
  run_mode=current_mode()
  try:targets=displays.timing_targets(run_mode)
  except (OSError,RuntimeError):targets=[]
  if not targets:
   status.set('No active display can be adjusted in this mode.');return
  from tkinter import ttk
  dialog=theme.dialog_for(win,'Resolution & refresh rate')
  target=targets[0];previous=None;choices=[];pending=None;timer=None;deadline=0
  text_=tk.StringVar(dialog)
  picker=None
  if len(targets)>1:
   names=[t[2] for t in targets]
   labels=[name+f' (display {i+1})' if names.count(name)>1 else name for i,name in enumerate(names)]
   picker=ttk.Combobox(dialog,values=labels,state='readonly',height=8)
   theme.rounded(picker);picker.current(0);picker.pack(fill='x',pady=(0,6))
  theme.label(dialog,textvariable=text_,wraplength=328).pack(fill='x',pady=(0,8))
  options=tk.Frame(dialog,bg=bg);options.pack(fill='both',expand=True)
  listing=tk.Listbox(options,exportselection=False,height=7,width=34,font=(theme.FACE,10),
                     bg=tile,fg=fg,selectbackground=theme.SELECTION,selectforeground=fg,
                     bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=selected)
  theme.rounded(listing)
  scroll=tk.Scrollbar(options,orient='vertical',command=listing.yview)
  listing.configure(yscrollcommand=scroll.set)
  scroll.pack(side='right',fill='y');listing.pack(side='left',fill='both',expand=True)
  row=tk.Frame(dialog,bg=bg);row.pack(fill='x',pady=(8,0))
  def live_target():
   if current_mode()!=run_mode:return None
   return next((t for t in displays.timing_targets(run_mode) if t[0]==target[0] and t[3]==target[3]),None)
  def finish(message):
   nonlocal timer
   if timer is not None:dialog.after_cancel(timer);timer=None
   status.set(message);dialog.destroy()
   refresh_extra_controls(current_mode())
   schedule_reflow()
  def revert():
   if pending is None:dialog.destroy();return
   snapshot,signature,_=pending
   try:
    with mode_lock():
     if display_signature(displays.pack(*displays.query()))!=signature:
      finish('Display changed elsewhere; left the current settings alone.');return
     safe_restore(snapshot)
     active=live_target()
     observed=displays.enum_mode(active[1],0xffffffff) if active else None
     if not observed or observed.timing()!=previous.timing():
      raise RuntimeError('Windows did not confirm the previous settings.')
    finish('Previous resolution and refresh rate restored.')
   except (OSError,RuntimeError) as ex:finish('Could not restore the previous display settings: '+str(ex))
  def tick():
   nonlocal timer
   remaining=max(0,int(deadline-time.monotonic()+.999))
   if not remaining:timer=None;revert();return
   text_.set(f'Keep {format_timing(pending[2])}? Reverting in {remaining} s.')
   timer=dialog.after(200,tick)
  def preview(_=None):
   nonlocal pending,deadline
   pick=listing.curselection()
   if pending is not None or not pick or previous is None:return
   choice=choices[pick[0]]
   try:
    with mode_lock():
     active=live_target()
     if not active:raise RuntimeError('Display or projection layout changed. Reopen this control.')
     name=active[1]
     now=displays.enum_mode(name,0xffffffff)
     if not now or now.timing()!=previous.timing():raise RuntimeError('Display timing changed elsewhere. Reopen this control.')
     live=displays.query();snapshot=displays.pack(*live)
     topology=displays.timing_topology(live)
     displays.change_mode(name,choice,True)
     displays.change_mode(name,choice)
     try:
      after=displays.query()
      observed=live_target()
      actual=displays.enum_mode(observed[1],0xffffffff) if observed else None
      if displays.timing_topology(after)!=topology or not actual or actual.timing()!=choice.timing():
       raise RuntimeError('Windows did not confirm the requested display timing.')
      pending=(snapshot,display_signature(displays.pack(*after)),actual)
     except (OSError,RuntimeError):
      safe_restore(snapshot);raise
   except (OSError,RuntimeError) as ex:
    finish(str(ex));return
   deadline=time.monotonic()+15
   listing.configure(state='disabled')
   if picker:picker.configure(state='disabled')
   preview_button.pack_forget();keep_button.pack(side='left')
   cancel_button.configure(text='Revert')
   tick()
  def load(_=None):
   nonlocal target,previous,choices
   target=targets[picker.current() if picker else 0]
   listing.delete(0,'end');choices=[]
   try:previous,choices=displays.resolution_choices(target[1])
   except (OSError,RuntimeError) as ex:text_.set(str(ex))
   else:
    text_.set(target[2]+'  |  '+format_timing(previous))
    for choice in choices:listing.insert('end',format_timing(choice))
    if not choices:text_.set(target[2]+'  |  '+format_timing(previous)+'\nNo other supported settings.')
   preview_button.configure(state='normal' if choices else 'disabled')
   if choices:listing.selection_set(0)
  preview_button=theme.button(row,'Preview',preview,primary=True);preview_button.pack(side='left')
  keep_button=theme.button(row,'Keep',lambda:finish('Display settings kept: '+format_timing(pending[2])) if pending else None,primary=True)
  cancel_button=theme.button(row,'Cancel',revert);cancel_button.pack(side='right')
  listing.bind('<Return>',preview);listing.bind('<Double-Button-1>',preview)
  if picker:picker.bind('<<ComboboxSelected>>',load)
  dialog.protocol('WM_DELETE_WINDOW',revert)
  dialog.bind('<Escape>',lambda _:revert())
  load()
  theme.open_dialog(dialog)
  return dialog,revert

 resolution_window=None
 def show_resolution():
  nonlocal resolution_window
  if resolution_window and resolution_window[0].winfo_exists():
   resolution_window[0].lift();return
  resolution_window=resolution_dialog()
 def show_projection():
  nonlocal resolution_window
  if busy or win.grab_current() or current_mode()!='Console':return
  dialog=theme.dialog_for(win,'Console display layout')
  counter=tk.StringVar(dialog)
  theme.label(dialog,textvariable=counter,wraplength=300).pack(fill='x',pady=(0,8))
  row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x')
  timer=None
  def end(message):
   nonlocal timer
   if timer is not None:dialog.after_cancel(timer);timer=None
   dialog.destroy()
   status.set(message)
   refresh_extra_controls(current_mode())
   schedule_reflow()
  def revert():
   try:
    with mode_lock():
     now=displays.pack(*displays.query())
     if display_signature(now)==applied:safe_restore(old)
     else:
      end('Display changed elsewhere; left it alone.');return
    end('Previous display layout restored.')
   except (OSError,RuntimeError) as ex:end('Could not restore the layout: '+str(ex))
  def tick():
   nonlocal timer
   remaining=max(0,int(deadline-time.monotonic()+.999))
   if not remaining:timer=None;revert();return
   counter.set(f'Keep {name}? Reverting in {remaining} s.')
   timer=dialog.after(200,tick)
  theme.button(row,'Keep',lambda:end(name+' kept.'),primary=True).pack(side='left',fill='x',expand=True,padx=(0,4))
  theme.button(row,'Revert',revert).pack(side='left',fill='x',expand=True)
  try:
   target=not displays.pair_is_duplicated(displays.query()[0])
   old,applied=preview_console_projection(target)
  except (OSError,RuntimeError,ValueError) as ex:
   dialog.destroy();status.set(str(ex));fit_menu();return
  name='Duplicate' if target else 'Extend'
  deadline=time.monotonic()+15
  dialog.protocol('WM_DELETE_WINDOW',revert)
  dialog.bind('<Escape>',lambda _:revert())
  resolution_window=(dialog,revert)
  tick()
  theme.open_dialog(dialog)
 def quit_menu():
  nonlocal tray
  if resolution_window and resolution_window[0].winfo_exists():resolution_window[1]()
  if tray is not None:
   tray.close();tray=None
  win.destroy()

 def close_menu():
  nonlocal detector
  if resolution_window and resolution_window[0].winfo_exists():resolution_window[1]()
  if tray is None:quit_menu();return
  grabbed=win.grab_current()
  if grabbed is not None and grabbed is not win:
   grabbed.lift();return
  detector=TvArrivalDetector()
  if tray_menu is not None:tray_menu.unpost()
  win.withdraw()

 def show_compact_menu():
  # Fit before mapping so Windows never gets the previous maximized bounds.
  fit_menu()
  close_only_caption()
  win.state('normal')
  fit_menu()
  close_only_caption()
  schedule_reflow()

 def open_from_tray():
  if not busy and not win.grab_current():
   observed=current_mode()
   paint_selection(observed)
   refresh_audio_dropdown()
   scan_gamepads(force=True)
   refresh_builtin_gamepad()
   refresh_extra_controls(observed)
   status.set(observed+' Mode active.' if observed else 'Choose a mode to switch.')
   label.configure(fg=muted)
  show_compact_menu()
  win.lift()

 def tray_command(action):
  open_from_tray()
  win.after_idle(action)

 def show_tray_menu(x,y):
  nonlocal tray_menu
  grabbed=win.grab_current()
  if grabbed is not None and grabbed is not tray_menu:
   open_from_tray();grabbed.lift();return
  if tray_menu is not None:
   tray_menu.unpost();tray_menu.destroy()
  tray_menu=tk.Menu(win,tearoff=False,bg=bg,fg=fg,activebackground=theme.HOVER,
                    activeforeground=fg,disabledforeground=muted,bd=1,font=(theme.FACE,10))
  marked=tk.StringVar(win,value=current_mode() or '')
  tray_menu._mode=marked
  tray_menu.add_command(label='Open Ally Companion',command=open_from_tray)
  tray_menu.add_separator()
  for name in MODES:
   tray_menu.add_radiobutton(label=name+' Mode',variable=marked,value=name,
       state='disabled' if busy else 'normal',command=lambda m=name:tray_command(lambda:setmode(m)))
  tray_menu.add_separator()
  tray_menu.add_command(label='Console Readiness Check',state='disabled' if busy else 'normal',
                        command=lambda:tray_command(lambda:setmode('Ready')))
  tray_menu.add_command(label='Undo last switch',state='normal' if UNDO.is_file() and not busy else 'disabled',
                        command=lambda:tray_command(lambda:setmode('Undo')))
  tray_menu.add_command(label='Settings',state='disabled' if busy else 'normal',command=lambda:tray_command(edit_settings))
  tray_menu.add_separator()
  tray_menu.add_command(label='Quit',state='disabled' if busy else 'normal',command=quit_menu)
  try:tray_menu.tk_popup(x,y)
  finally:tray_menu.grab_release()

 def tray_icon_path():
  return HERE/'Icons'/('Companion Tray Day.ico' if theme.SCHEME=='Day' else 'Companion Tray Dark.ico')

 def set_tray(enabled):
  nonlocal tray
  if enabled and tray is None:
   from companion_tray import Tray
   tray=Tray(win,tray_icon_path(),open_from_tray,show_tray_menu)
  elif not enabled and tray is not None:
   tray.close();tray=None

 def edit_settings():
  dialog=theme.dialog_for(win,'Companion settings')
  from companion_startup import startup_setting
  launcher=ROOT/'Ally Companion.exe'
  try:prior_start=startup_setting(launcher)
  except (OSError,RuntimeError,subprocess.SubprocessError):prior_start=None
  dark=tk.BooleanVar(dialog,value=theme.SCHEME=='Dark')
  enabled=tk.BooleanVar(dialog,value=tray is not None)
  start=tk.BooleanVar(dialog,value=bool(prior_start))
  beta_updates=tk.BooleanVar(dialog,value=preferences.get('beta_updates') is True)
  theme.checkbox(dialog,'Use dark appearance',dark).pack(fill='x',pady=(0,3))
  theme.checkbox(dialog,'Show Windows tray icon',enabled).pack(fill='x',pady=(0,3))
  theme.checkbox(dialog,'Start with Windows',start,enabled=prior_start is not None).pack(fill='x',pady=(0,4))
  if prior_start is None:
   theme.label(dialog,'Windows Startup is unavailable.',muted=True,wraplength=344).pack(fill='x',pady=(0,4))
  theme.label(dialog,'Starts quietly in the tray without switching modes or opening apps.',
              muted=True,wraplength=344).pack(fill='x',pady=(0,10))
  if updater.configured():
   beta_check=theme.checkbox(dialog,'Include beta updates',beta_updates)
   beta_check.pack(fill='x',pady=(0,3))
   theme.tooltip(beta_check,'On: Check for stable and beta releases.\nOff: Check for stable releases only.\nYou always choose whether to install.')
  desk_auto=tk.BooleanVar(dialog,value=preferences.get('desk_auto',True) is True)
  desk_check=theme.checkbox(dialog,'Auto-switch between PC and Handheld (ex: KVM Switch)',desk_auto)
  desk_check.pack(fill='x',pady=(0,3))
  theme.tooltip(desk_check,'Sharing monitors with another PC through a KVM?\n\n1. Switch the KVM to the other PC. When Windows sees all your saved desk monitors disconnect, the Ally enters Handheld Mode.\n2. Switch the KVM back to the Ally. When those monitors and dock audio return, the Ally restores PC Mode.\n\nLeave Ally Companion in the tray for live switching, or reopen it to catch up.',wraplength=330)
  saving=False
  def save_preferences(changed):
   nonlocal prior_start,saving,desk_detector,desk_bootstrap
   if saving:return
   saving=True
   prior_tray=tray is not None
   prior_scheme=theme.SCHEME
   prior_beta=preferences.get('beta_updates') is True
   prior_desk=preferences.get('desk_auto',True) is True
   start_attempted=False
   try:
    if changed=='start' and start.get() and not enabled.get():enabled.set(True)
    if changed=='tray' and not enabled.get() and start.get():start.set(False)
    next_scheme='Dark' if dark.get() else 'Day'
    set_tray(enabled.get())
    if prior_start is not None and start.get()!=prior_start:
     start_attempted=True
     result=startup_setting(launcher,start.get())
     if result!=start.get():raise RuntimeError('Windows did not confirm the startup setting.')
    saved={**preferences,'tray':tray is not None,'theme':next_scheme,'beta_updates':beta_updates.get(),'desk_auto':desk_auto.get()}
    saved.pop('native_cc',None)
    write_json(PREFERENCES,saved)
   except Exception as ex:
    errors=[str(ex)]
    if start_attempted:
     try:
      if startup_setting(launcher,prior_start)!=prior_start:raise RuntimeError()
     except Exception:
      errors.append('Could not restore the previous startup setting.')
      try:prior_start=startup_setting(launcher)
      except Exception:prior_start=None
    try:set_tray(prior_tray)
    except Exception:errors.append('Could not restore the previous tray setting.')
    dark.set(prior_scheme=='Dark');enabled.set(tray is not None)
    start.set(bool(prior_start));beta_updates.set(prior_beta);desk_auto.set(prior_desk)
    messagebox.showerror('Companion settings','Could not save this change. '+' '.join(errors),parent=dialog)
   else:
    if start_attempted:prior_start=start.get()
    preferences.clear();preferences.update(saved)
    if prior_desk!=desk_auto.get():
     desk_detector=DeskModeDetector()
     desk_bootstrap=False
     remember_desk_connection(None,None)
    if next_scheme!=theme.SCHEME:
     apply_scheme(next_scheme)
     theme.dark_titlebar(dialog)
   finally:saving=False
  for key,var in [('theme',dark),('tray',enabled),('start',start),('beta',beta_updates),('desk_auto',desk_auto)]:
   var.trace_add('write',lambda *_,name=key:save_preferences(name))
  tk.Frame(dialog,bg=theme.EDGE,height=1).pack(fill='x',pady=(0,8))
  ghelper_settings(dialog,ROOT).pack(fill='x',pady=(0,10))
  tk.Frame(dialog,bg=theme.EDGE,height=1).pack(fill='x',pady=(0,8))
  theme.label(dialog,'Automation',font=(theme.FACE,11,'bold')).pack(fill='x')
  def open_child(open_dialog):
   child=open_dialog()
   if child is None:return
   def restore(event):
    if event.widget is child and dialog.winfo_exists():
     dialog.after_idle(lambda: dialog.grab_set() if dialog.winfo_exists() and dialog.winfo_viewable() and not dialog.grab_current() else None)
   child.bind('<Destroy>',restore,add='+')
  def open_auto():
   child=edit_auto(dialog)
   def refresh(event):
    if event.widget is child and dialog.winfo_exists():
     auto_settings.configure(text='Display auto-switch: '+(auto_mode or 'Off'))
   child.bind('<Destroy>',refresh,add='+')
   return child
  theme.button(dialog,'First-time setup...',lambda:open_child(lambda:setup.open_setup(dialog,SETUP,PROFILE)),anchor='w').pack(fill='x',pady=(4,2))
  section=tk.Frame(dialog,bg=theme.BG);section.pack(fill='x',pady=(5,10))
  theme.button(section,'Startup apps...',lambda:open_child(lambda:show_settings(dialog,MODES))).pack(side='left',fill='x',expand=True,padx=(0,3))
  auto_settings=theme.button(section,'Display auto-switch: '+(auto_mode or 'Off'),lambda:open_child(open_auto))
  auto_settings.pack(side='left',fill='x',expand=True,padx=(3,0))
  dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
  return theme.open_dialog(dialog)

 settings_button=theme.button(header,'\u2699',edit_settings,font=('Segoe UI Symbol',12),padx=6,pady=1,plain=True)
 theme.tooltip(settings_button,'Settings')
 def open_settings_key(_):
  if not win.grab_current():settings_button.invoke()
  return 'break'
 win.bind('<Alt-s>',open_settings_key)
 settings_button.pack(side='right')
 buttons.append(settings_button)
 projection_row=tk.Frame(controls,bg=bg)
 projection_button=theme.button(projection_row,'Duplicate displays',show_projection,anchor='w',padx=7)
 buttons.append(projection_button)
 theme.tooltip(projection_button,'Mirror the Console display on the Ally screen, or return to Extend.')
 resolution=tk.Button(projection_row,text='Resolution & refresh rate',command=show_resolution,font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',bd=0,highlightthickness=1,highlightbackground=border,padx=10,pady=5)
 theme.rounded(resolution)
 theme.tooltip(resolution,'Change resolution and refresh rate. A preview reverts unless you keep it within 15 seconds.')
 buttons.append(resolution)
 audio_controls=control_section('Audio output','audio')
 audio_caption=tk.StringVar(value='Choose output')
 audio_selected=tk.StringVar()
 audio_dropdown=tk.Menubutton(audio_controls,textvariable=audio_caption,indicatoron=True,anchor='w',
                              bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,
                              disabledforeground=muted,relief='flat',bd=0,highlightthickness=1,
                              highlightbackground=border,highlightcolor=selected,padx=7,pady=4,
                              font=(theme.FACE,10),takefocus=True,width=1,cursor='hand2')
 theme.rounded(audio_dropdown)
 audio_dropdown.pack(fill='x');buttons.append(audio_dropdown)
 audio_menu=tk.Menu(audio_dropdown,tearoff=False)
 audio_dropdown.configure(menu=audio_menu)

 def refresh_audio_dropdown():
  try:endpoints,roles=audio.inspect()
  except (OSError,RuntimeError):endpoints,roles={},[None,None,None]
  current=roles[1]
  name=endpoints.get(current,'Choose output' if endpoints else 'No playback devices')
  audio_caption.set(name if len(name)<=31 else name[:28]+'...')
  audio_selected.set(current or '')
  audio_menu.configure(bg=theme.TILE,fg=theme.FG,activebackground=theme.HOVER,activeforeground=theme.FG)
  audio_menu.delete(0,'end')
  for key,name in sorted(endpoints.items(),key=lambda pair:(pair[1].casefold(),pair[0])):
   audio_menu.add_radiobutton(label=name,value=key,variable=audio_selected,
                             command=lambda endpoint=key:setmode('Audio',audio_key=endpoint))
  if not endpoints:audio_menu.add_command(label='No playback devices available',state='disabled')
 audio_menu.configure(postcommand=refresh_audio_dropdown)
 def open_audio_dropdown(_):
  if not busy:audio_menu.tk_popup(audio_dropdown.winfo_rootx(),audio_dropdown.winfo_rooty()+audio_dropdown.winfo_height())
  return 'break'
 audio_dropdown.bind('<Return>',open_audio_dropdown)
 audio_dropdown.bind('<space>',open_audio_dropdown)
 audio_dropdown.bind('<Alt-Down>',open_audio_dropdown)

 pad_controls=control_section('Gamepads','gamepad')
 pads_caption=tk.StringVar(value='Checking...')
 pads_dropdown=tk.Menubutton(pad_controls,textvariable=pads_caption,indicatoron=True,anchor='w',
                              bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,
                              disabledforeground=muted,relief='flat',bd=0,highlightthickness=1,
                              highlightbackground=border,highlightcolor=selected,padx=7,pady=4,
                              font=(theme.FACE,10),takefocus=True,width=1,cursor='hand2')
 theme.rounded(pads_dropdown)
 pads_dropdown.pack(fill='x');buttons.append(pads_dropdown)
 menu_style=dict(tearoff=False,font=(theme.FACE,10),bg=tile,fg=fg,
                 disabledforeground=muted,activebackground=theme.HOVER,activeforeground=fg)
 pads_menu=tk.Menu(pads_dropdown,**menu_style)
 console_pad_menu=tk.Menu(pads_menu,**menu_style)
 console_pad_choice=tk.StringVar(win)
 console_builtin_choice=tk.BooleanVar(win)
 pads_dropdown.configure(menu=pads_menu)
 theme.tooltip(pads_dropdown,'See connected gamepads or change the controller Console Mode checks for.\n'
                            'For two players, enable the Ally gamepad alongside your external controller.\n'
                            'The game or emulator assigns players and screens.')
 pads_results=queue.Queue()
 pads_pending=False
 pads_last=0
 pads_devices=None
 pads_failed=False
 def set_console_pad(device):
  try:save_console_gamepad(device)
  except (OSError,ValueError,RuntimeError) as ex:
   status.set('Gamepad choice not saved: '+str(ex))
  else:
   status.set(('Console gamepad: '+device['name']) if device else 'Console Mode will not require a gamepad.')
  fit_menu()
 def set_console_builtin():
  try:save_console_builtin(console_builtin_choice.get())
  except (OSError,ValueError,RuntimeError) as ex:
   status.set('Console gamepad setting not saved: '+str(ex))
  else:
   status.set('Ally gamepad will turn on when you enter Console Mode.' if console_builtin_choice.get()
              else 'Console Mode will leave the Ally gamepad as it is.')
  fit_menu()
 def open_windows_gamepads():
  try:
   control=pathlib.Path(os.environ['SystemRoot'])/'System32'/'control.exe'
   subprocess.Popen([str(control),'joy.cpl'],creationflags=CREATE_NO_WINDOW)
  except (KeyError,OSError) as ex:
   status.set('Could not open Windows Game Controllers: '+str(ex));fit_menu()
 def paint_gamepads():
  if pads_failed:name='Could not check gamepads'
  elif pads_devices is None:name='Checking...'
  elif not pads_devices:name='None connected'
  elif len(pads_devices)==1:name=pads_devices[0]['name']
  else:name=f'{len(pads_devices)} connected'
  pads_caption.set(name if len(name)<=30 else name[:27]+'...')
 def scan_gamepads(force=False):
  nonlocal pads_pending,pads_last,pads_devices,pads_failed
  try:
   items=pads_results.get_nowait()
   pads_pending=False
   pads_failed=items is None
   unique={}
   for device in items or ():
    key='embedded' if device.get('embedded') else device['id'].casefold()
    unique.setdefault(key,device)
   pads_devices=sorted(unique.values(),key=lambda d:(not d.get('embedded'),d['name'].casefold(),d['id']))
   paint_gamepads()
  except queue.Empty:pass
  if selftest or busy or pads_pending or (not force and (not win.winfo_viewable() or time.monotonic()-pads_last<7)):
   return
  pads_pending=True;pads_last=time.monotonic()
  def probe():
   try:pads_results.put(setup.enumerate_controllers(include_embedded=True))
   except Exception:pads_results.put(None)
  threading.Thread(target=probe,daemon=True).start()
 def watch_gamepads():
  scan_gamepads()
  if not busy and win.winfo_viewable():refresh_builtin_gamepad()
  win.after(600,watch_gamepads)
 def rebuild_gamepad_menu():
  scan_gamepads()
  pads_menu.delete(0,'end')
  console_pad_menu.delete(0,'end')
  pads_menu.add_command(label='Connected gamepads',state='disabled')
  for device in pads_devices or ():
   pads_menu.add_command(label=device['name'],state='disabled')
  if not pads_devices:pads_menu.add_command(label=pads_caption.get(),state='disabled')
  pads_menu.add_separator()
  config=setup.read(SETUP)
  if config.get('handheld_audio'):
   saved_id=config.get('controller_id') or ''
   console_pad_choice.set(saved_id)
   external=[d for d in pads_devices or () if not d.get('embedded')]
   if saved_id and not any(d['id']==saved_id for d in external):
    console_pad_menu.add_radiobutton(label=(config.get('controller_name') or 'Saved gamepad')+' (not connected)',
                                   value=saved_id,variable=console_pad_choice,state='disabled')
   for device in external:
    console_pad_menu.add_radiobutton(label=device['name'],value=device['id'],variable=console_pad_choice,
                                   command=lambda d=device:set_console_pad(d))
   if external or saved_id:console_pad_menu.add_separator()
   console_pad_menu.add_radiobutton(label='No gamepad required',value='',variable=console_pad_choice,
                                   command=lambda:set_console_pad(None))
   pads_menu.add_cascade(label='Console Mode gamepad check',menu=console_pad_menu)
   if built_in_pad.supported_model():
    console_builtin_choice.set(config.get('console_builtin_gamepad') is True)
    pads_menu.add_checkbutton(label='Enable Ally gamepad in Console Mode',variable=console_builtin_choice,
                             command=set_console_builtin)
   pads_menu.add_separator()
  pads_menu.add_command(label='Windows Game Controllers...',command=open_windows_gamepads)
  pads_menu.add_command(label='Refresh connected gamepads',command=lambda:scan_gamepads(force=True))
 pads_menu.configure(postcommand=rebuild_gamepad_menu)
 def open_pads_dropdown(_):
  if not busy:pads_menu.tk_popup(pads_dropdown.winfo_rootx(),pads_dropdown.winfo_rooty()+pads_dropdown.winfo_height())
  return 'break'
 for key in ('<Return>','<space>','<Alt-Down>'):pads_dropdown.bind(key,open_pads_dropdown)

 def change_builtin_gamepad(target):
  if not isinstance(target,bool):raise ValueError('Choose whether to turn the gamepad on or off.')
  with mode_lock():
   if not target and not any(displays.is_panel(d) for d in displays.devices(displays.query()[0]).values()):
    if not setup.enumerate_controllers():
     raise RuntimeError('Connect an external gamepad or turn the Ally screen on before turning off the built-in gamepad.')
   built_in_pad.set_enabled(target)
  return 'Built-in gamepad '+('on.' if target else 'off. Open your game after switching.')
 builtin_checked=tk.BooleanVar(win,value=False)
 def toggle_builtin_gamepad():
  requested=builtin_checked.get()
  try:enabled=built_in_pad.enabled()
  except OSError:enabled=None
  builtin_checked.set(enabled is True)
  if enabled is None:refresh_builtin_gamepad();return
  if requested!=enabled:setmode('Gamepad',gamepad_enabled=requested)
 builtin_button=theme.checkbox(pad_controls,'Ally built-in gamepad',builtin_checked)
 builtin_button.configure(command=toggle_builtin_gamepad)
 buttons.append(builtin_button)
 theme.tooltip(builtin_button,'Affects only the Ally gamepad. Toggle it before launching a game.')
 def refresh_builtin_gamepad():
  if not built_in_pad.supported_model():return
  try:enabled=built_in_pad.enabled()
  except OSError:enabled=None
  if not builtin_button.winfo_manager():builtin_button.pack(fill='x',pady=(4,0))
  builtin_checked.set(enabled is True)
  builtin_button.configure(text=' Ally built-in gamepad' if enabled is not None else ' Ally gamepad unavailable',
                          state='disabled' if enabled is None or busy else 'normal')

 extras=tk.Frame(shell,bg=bg);extras.pack(fill='x',pady=(9,0))
 for i in range(2):extras.columnconfigure(i,weight=1,uniform='extra')
 def extra(title,row,col,command):
  b=theme.button(extras,title,command,anchor='w')
  b.grid(row=row,column=col,sticky='ew',padx=(0,3) if col==0 else (3,0),pady=(0,5));buttons.append(b);return b
 ready_button=extra('Console Readiness Check',0,0,lambda:setmode('Ready'))
 undo_button=extra('Undo last switch',0,1,lambda:setmode('Undo'))
 undo_button.configure(state='normal' if UNDO.is_file() else 'disabled')
 auto_mode,approved=load_auto()

 def refresh_extra_controls(mode,active=None,duplicated=False):
  if active is None:
   try:
    paths,_=displays.query()
    active=displays.devices(paths)
    duplicated=displays.pair_is_duplicated(paths)
   except (OSError,RuntimeError):active={}
  panel_on=any(displays.is_panel(x) for x in active.values())
  ext_on=any(not displays.is_panel(x) for x in active.values())
  desk_ready=panel_on and ext_on
  show_timing=bool(active) and mode in MODES
  label_timing='Resolution & refresh rate'
  if show_timing and not selftest:
   try:
    targets=displays.timing_targets(mode)
    show_timing=bool(targets)
    if len(targets)==1:
     timing=displays.enum_mode(targets[0][1],0xffffffff)
     if timing:label_timing=format_timing(timing)+'  ...'
   except (OSError,RuntimeError):show_timing=False
  show_projection=mode=='Console' and bool(displays.console_pair(active))
  show_save=mode=='PC' or (mode is None and not PROFILE.exists() and desk_ready)
  show_panel=ext_on and mode in ('PC','TV','Console')
  for widget in (save,panel_button,resolution,projection_button,projection_row):widget.pack_forget()
  if show_save:
   save.configure(state='normal' if desk_ready else 'disabled');save.pack(fill='x')
  if show_panel and not (mode=='Console' and duplicated):
   panel_button.configure(text='Turn Ally screen off' if panel_on else 'Turn Ally screen on',state='normal')
   panel_button.pack(fill='x',pady=(6,0) if show_save else (0,0))
  if show_timing or show_projection:
   projection_row.pack(fill='x',pady=(4,0) if panel_button.winfo_manager() or save.winfo_manager() else (0,0))
   if show_timing:
    resolution.configure(text=label_timing,state='normal')
    resolution.pack(side='left',fill='x',expand=True)
   if show_projection:
    projection_button.configure(text='Extend displays' if duplicated else 'Duplicate displays',state='normal')
    projection_button.pack(side='right',fill='x',expand=True,padx=(4,0) if show_timing else 0)
  if show_save or show_panel or show_timing or show_projection:controls.pack(fill='x',before=audio_controls,pady=(5,0))
  else:controls.pack_forget()
 def close_only_caption():
  # Keep the regular caption and close action, but remove both sizing buttons.
  user32=displays.u
  user32.GetParent.argtypes=(wt.HWND,);user32.GetParent.restype=wt.HWND
  user32.GetWindowLongW.argtypes=(wt.HWND,c.c_int);user32.GetWindowLongW.restype=wt.LONG
  user32.SetWindowLongW.argtypes=(wt.HWND,c.c_int,wt.LONG);user32.SetWindowLongW.restype=wt.LONG
  hwnd=user32.GetParent(win.winfo_id()) or win.winfo_id()
  style=user32.GetWindowLongW(hwnd,-16)
  sizing_buttons=0x00030000  # WS_MINIMIZEBOX | WS_MAXIMIZEBOX
  if style & sizing_buttons:
   user32.SetWindowLongW(hwnd,-16,style & ~sizing_buttons)
   user32.SetWindowPos.argtypes=(wt.HWND,wt.HWND,c.c_int,c.c_int,c.c_int,c.c_int,wt.UINT)
   user32.SetWindowPos.restype=wt.BOOL
   user32.SetWindowPos(hwnd,None,0,0,0,0,0x0037)  # FRAMECHANGED, without moving or activating

 def fit_menu():
  # Read requested content height, not the live dimensions Windows may
  # temporarily report while moving between different monitor scale settings.
  if win.state()=='zoomed':win.state('normal')
  desired=max(320,shell.winfo_reqheight()+5)
  hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
  usable=displays.menu_client_height(hwnd) if win.winfo_viewable() else None
  win.geometry(f'{theme.WIDTH}x{min(desired,usable) if usable else desired}')
  win.update_idletasks()

 reflow_token=0
 def cancel_reflow():
  nonlocal reflow_token
  reflow_token+=1

 def reflow_menu(token):
  if token!=reflow_token or not win.winfo_viewable():return
  if resolution_window and resolution_window[0].winfo_exists():return
  try:
   hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
   # Move into the destination monitor's scaling context before remeasuring.
   displays.put_menu_on_panel(hwnd)
   win.update_idletasks()
   fit_menu()
   fit_menu()  # The status label can wrap differently after the first fit.
   close_only_caption()
   displays.put_menu_on_panel(hwnd)
   redraw=displays.u.RedrawWindow
   redraw.argtypes=(wt.HWND,c.c_void_p,wt.HANDLE,wt.UINT)
   redraw.restype=wt.BOOL
   redraw(hwnd,None,None,0x0585)
  except (OSError,tk.TclError):pass

 def schedule_reflow():
  cancel_reflow()
  token=reflow_token
  win.after_idle(lambda:reflow_menu(token))
  # The shell may finish relocating/rescaling windows after our switch returns.
  for delay in (180,650):
   win.after(delay,lambda t=token:reflow_menu(t))
 mode=current_mode()
 paint_selection(mode)
 if mode:status.set(mode+' Mode active.')
 audio_controls.pack(fill='x',pady=(5,0))
 pad_controls.pack(fill='x',pady=(5,0))
 refresh_audio_dropdown()
 if not selftest:refresh_builtin_gamepad()
 label.pack(fill='x',pady=(9,0));label.bind('<Configure>',lambda e:label.configure(wraplength=max(290,e.width-2)))
 tk.Frame(footer,bg=border,height=1).pack(fill='x',pady=(0,6))
 def start_update():
  if busy or win.grab_current():return
  open_updater(win,ROOT,quit_menu,preferences.get('beta_updates') is True,on_check=badge.record_manual)
 update_button=theme.button(footer,'Update',start_update if updater.configured() else None,
                            state='normal' if updater.configured() else 'disabled',
                            font=(theme.FACE,9),padx=7,pady=3,
                            cursor='hand2' if updater.configured() else 'arrow',takefocus=updater.configured())
 update_button.pack(side='right')
 from companion_update_ui import BadgeMonitor,open_updater
 def paint_update_badge(available):
  update_button.configure(text='\u25cf Update available' if available else 'Update',
                          highlightbackground=theme.RED if available else theme.EDGE)
 badge=BadgeMonitor(paint_update_badge)
 def poll_update_badge():
  badge.tick(preferences.get('beta_updates') is True,
             win.winfo_viewable() and not busy and not win.grab_current())
  win.after(1000,poll_update_badge)
 if not selftest and updater.configured():win.after(3000,poll_update_badge)
 project_url='https://github.com/iveli77/AllyCompanion'
 def open_project():
  import webbrowser
  if not webbrowser.open(project_url):messagebox.showinfo('Ally Companion',project_url,parent=win)
 project_link=theme.button(footer,'Beta '+updater.VERSION,open_project,font=(theme.FACE,9,'underline'),plain=True,bg=bg,
                          highlightthickness=1,highlightbackground=bg,padx=3,pady=2)
 project_link.pack(side='left')
 refresh_extra_controls(mode)
 win.update_idletasks()
 fit_menu()
 win.protocol('WM_DELETE_WINDOW',close_menu)
 win.bind('<Escape>',lambda _:close_menu())
 win.update_idletasks()
 theme.dark_titlebar(win)
 if selftest:
  assert win.title()=='Ally Companion Beta' and heading.cget('text').strip()=='Mode'
  assert list(tiles)==list(MODES) and len(buttons)==14 and all(icons.values()) and heading.cget('image')
  fake={'panel':{'tech':11,'name':'Panel'},'tv':{'tech':5,'name':'TV'}}
  for test_mode,wanted in [('Handheld',(resolution,)),('PC',(save,panel_button,resolution)),('TV',(panel_button,resolution)),('Console',(panel_button,resolution))]:
   refresh_extra_controls(test_mode,fake)
   assert tuple(widget for widget in (save,panel_button,resolution) if widget.winfo_manager()=='pack')==wanted
  refresh_extra_controls('Console',fake,duplicated=True)
  assert projection_button.winfo_manager()=='pack' and projection_button.cget('text')=='Extend displays'
  assert resolution.winfo_manager()=='pack' and not panel_button.winfo_manager()
  refresh_extra_controls('Console',fake)
  assert projection_button.winfo_manager()=='pack' and projection_button.cget('text')=='Duplicate displays'
  assert settings_button.pack_info()['side']=='right'
  assert [next(w for w in section.winfo_children() if hasattr(w,'section_icon_key')).section_icon_key
          for section in (controls,audio_controls,pad_controls)]==['display','audio','gamepad']
  from unittest.mock import patch
  assert not displays.console_pair({**fake,'extra':fake['tv']})
  assert displays.console_pair(fake)==('tv','panel')
  panel_native=displays.Path();panel_native.source.id=0;panel_native.target.id=1;panel_native.target.available=1
  tv_native=displays.Path();tv_native.source.id=1;tv_native.target.id=2;tv_native.target.available=1
  panel_on_tv_source=displays.Path.from_buffer_copy(bytes(panel_native));panel_on_tv_source.source.id=1
  with patch.object(displays,'query',return_value=([panel_native,tv_native,panel_on_tv_source],[])), \
       patch.object(displays,'identify',side_effect=lambda p:dict(key='panel' if p.target.id==1 else 'tv')), \
       patch.object(displays,'activate') as dry_apply:
   paths,modes=displays.duplicate_plan(('tv','panel'),([tv_native,panel_native],[]))
   assert displays.pair_is_duplicated(paths) and modes==[]
   assert all(p.source.index==p.target.index==0xffffffff for p in paths)
   assert [p.target.id for p in paths]==[2,1]
   dry_apply.assert_called_once_with(paths,allow=True)
  class Timing:
   def __init__(self,t):self.t=t
   def timing(self):return self.t
   def get(self,offset):return 32 if offset==168 else 0
  test_timings=[Timing((1920,1080,60)),Timing((1920,1080,120)),Timing((1920,1080,120)),
                Timing((1280,720,120)),Timing((3840,2160,60))]
  def fake_enum(name,i):return test_timings[0] if i==0xffffffff else test_timings[i] if i<len(test_timings) else None
  def fake_validate(name,timing,check):
   assert check
   if timing.timing()==(3840,2160,60):raise OSError('unsupported')
  with patch.object(displays,'enum_mode',side_effect=fake_enum),patch.object(displays,'change_mode',side_effect=fake_validate):
   current,alternatives=displays.resolution_choices('test')
   assert current.timing()==(1920,1080,60)
   assert [t.timing() for t in alternatives]==[(1920,1080,120),(1280,720,120)]
  # An artificially narrow native resize must not become the new menu width.
  win.geometry('365x320');win.update_idletasks()
  fit_menu()
  assert win.geometry().split('x')[0]==str(theme.WIDTH),win.geometry()
  assert not any(win.resizable())
  show_compact_menu()
  win.update_idletasks()
  hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
  displays.u.IsZoomed.argtypes=(wt.HWND,)
  displays.u.IsZoomed.restype=wt.BOOL
  try:
   assert win.state()=='normal' and not displays.u.IsZoomed(hwnd)
   g=c.WinDLL('gdi32')
   g.CreateRectRgn.argtypes=(c.c_int,)*4;g.CreateRectRgn.restype=wt.HANDLE
   g.PtInRegion.argtypes=(wt.HANDLE,c.c_int,c.c_int);g.DeleteObject.argtypes=(wt.HANDLE,)
   displays.u.GetWindowRgn.argtypes=(wt.HWND,wt.HANDLE)
   win.update()
   region=g.CreateRectRgn(0,0,0,0)
   try:
    assert displays.u.GetWindowRgn(audio_dropdown.winfo_id(),region)>0,(audio_dropdown.winfo_id(),audio_dropdown.winfo_width(),audio_dropdown.winfo_height())
    assert not g.PtInRegion(region,0,0) and g.PtInRegion(region,12,audio_dropdown.winfo_height()//2)
   finally:g.DeleteObject(region)
   style=displays.u.GetWindowLongW(hwnd,-16)
   assert not (style & 0x00030000) and style & 0x00080000,hex(style)
   assert win.winfo_width()==theme.WIDTH and win.winfo_height()==min(max(320,shell.winfo_reqheight()+5),displays.menu_client_height(hwnd) or 100000),win.geometry()
  finally:
   win.withdraw()
   cancel_reflow()
  paint_selection('Console')
  assert tiles['Console'].outline.itemcget(tiles['Console'].shape,'outline')==selected
  assert theme.ModeTile.path(170,50)[:4]==(16,1,153,1)
  assert settings_button.cget('bg')==settings_button.cget('activebackground')==theme.BG
  assert settings_button.cget('highlightbackground')==theme.BG
  assert not settings_button.bind('<Configure>')
  assert update_button.bind('<Configure>') and audio_dropdown.bind('<Configure>')
  assert all(v.outline.itemcget(v.shape,'outline')==border for n,v in tiles.items() if n!='Console')
  paint_selection(None)
  assert all(v.outline.itemcget(v.shape,'outline')==border for v in tiles.values())
  assert all(b.cget('compound')=='left' for b in buttons[:4])
  for title,open_test in (('Companion settings',edit_settings),('Display auto-switch',edit_auto),('Optional app launch',lambda:show_settings(win,MODES)),
                          ('Console Readiness Check',lambda:theme.readiness_notice(win,'Connect a TV or monitor.',[('Display','missing','Not detected')]))):
   dialog=open_test();dialog.update_idletasks()
   assert dialog.title()==title and dialog.cget('bg')==theme.BG
   if title=='Companion settings':
    assert not any(isinstance(c,tk.Button) and c.cget('text') in ('Save','Done') for c in dialog.winfo_children())
    checks=[c for c in dialog.winfo_children() if isinstance(c,tk.Checkbutton)]
    if test_settings:
     checks[0].invoke()
     assert optional_json(PREFERENCES)['theme']==theme.SCHEME
     checks[0].invoke()
     assert optional_json(PREFERENCES)['theme']==theme.SCHEME
    expected=['Use dark appearance','Show Windows tray icon','Start with Windows']
    if updater.configured():expected.append('Include beta updates')
    expected.append('Auto-switch between PC and Handheld (ex: KVM Switch)')
    assert [c.cget('text').strip() for c in checks]==expected
    assert all(c.cget('image') and c.cget('selectimage') for c in checks)
    for checkbox in checks:
     if checkbox.cget('text').strip() in ('Include beta updates','Auto-switch between PC and Handheld (ex: KVM Switch)'):
      assert checkbox.bind('<Enter>') and checkbox.bind('<Leave>')
    if test_settings and checks[2].cget('state')=='normal':
     vars_=[c.cget('variable') for c in checks]
     if int(dialog.getvar(vars_[2])):checks[2].invoke()
     if int(dialog.getvar(vars_[1])):checks[1].invoke()
     checks[2].invoke()
     assert int(dialog.getvar(vars_[1]))==1
     checks[1].invoke()
     assert int(dialog.getvar(vars_[2]))==0
    widgets=[c for row in dialog.winfo_children() for c in row.winfo_children() if isinstance(c,tk.Button)]
    assert any(c.cget('text')=='Startup apps...' for c in widgets)
    assert any(c.cget('text').startswith('Display auto-switch:') for c in widgets)
    for prefix,child_title in [('Startup apps','Optional app launch'),('Display auto-switch','Display auto-switch')]:
     next(c for c in widgets if c.cget('text').startswith(prefix)).invoke()
     child=next(c for c in dialog.winfo_children() if isinstance(c,tk.Toplevel))
     assert child.title()==child_title and dialog.grab_current()==child
     child.destroy()
     dialog.update_idletasks()
     if dialog.winfo_viewable():assert dialog.grab_current()==dialog
   if test_settings and title=='Display auto-switch':
    tv=next(c for row in dialog.winfo_children() for c in row.winfo_children()
            if isinstance(c,tk.Button) and c.cget('text')=='TV Mode')
    tv.invoke()
    assert optional_json(AUTO)['mode']=='TV'
    win.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
    assert not dialog.winfo_exists() and optional_json(AUTO)['mode']=='TV'
    continue
   assert int(dialog.geometry().split('x')[0])<=theme.WIDTH+16,dialog.geometry()
   dialog.destroy()
  assert display_picker(win,[dict(name='Test monitor',tech=10,connector=1,key='dp'),
                             dict(name='Test TV',tech=5,connector=2,key='hdmi')],test=True)=='hdmi'
  assert audio_dropdown.winfo_class()=='Menubutton' and audio_dropdown.cget('menu')==str(audio_menu)
  from unittest.mock import patch
  with patch.object(audio,'inspect',return_value=({'A':'Speakers','B':'Headphones'},['A']*3)):
   refresh_audio_dropdown()
   assert audio_caption.get()=='Speakers' and audio_selected.get()=='A'
   assert [audio_menu.entrycget(i,'label') for i in range(2)]==['Headphones','Speakers']
  refresh_audio_dropdown()
  pads_results.put([dict(id='internal',name='Ally built-in gamepad',embedded=True),
                    dict(id='test',name='Test gamepad',embedded=False)])
  with patch.object(setup,'read',return_value={'handheld_audio':'test output'}):
   rebuild_gamepad_menu()
   assert pads_caption.get()=='2 connected'
   gamepad_items=[pads_menu.entrycget(i,'label') for i in range(pads_menu.index('end')+1)
                  if pads_menu.type(i)!='separator']
   assert gamepad_items[:4]==['Connected gamepads','Ally built-in gamepad','Test gamepad','Console Mode gamepad check']
   assert [console_pad_menu.entrycget(i,'label') for i in (0,2)]==['Test gamepad','No gamepad required']
   assert console_pad_menu.type(0)=='radiobutton'
   assert win.winfo_rgb(pads_menu.cget('disabledforeground'))==win.winfo_rgb(theme.MUTED)
   assert 'Windows Game Controllers...' in gamepad_items
   assert shell.pack_slaves().index(audio_controls)<shell.pack_slaves().index(pad_controls)
   assert str(builtin_button.winfo_parent())==str(pad_controls)
  with patch.object(setup,'read',return_value={'handheld_audio':'test','controller_id':'offline','controller_name':'Saved pad'}):
   rebuild_gamepad_menu()
   assert console_pad_choice.get()=='offline'
   assert console_pad_menu.entrycget(0,'label')=='Saved pad (not connected)'
  with patch.object(setup,'read',return_value={'handheld_audio':'test','console_builtin_gamepad':True,'controller_id':'test'}), \
       patch.object(built_in_pad,'supported_model',return_value=True), \
       patch.object(built_in_pad,'enabled',return_value=False),patch.object(built_in_pad,'set_enabled') as enable_pad:
   rebuild_gamepad_menu()
   assert console_builtin_choice.get()
   assert any(pads_menu.type(i)=='checkbutton' and pads_menu.entrycget(i,'label')==
              'Enable Ally gamepad in Console Mode' for i in range(pads_menu.index('end')+1))
   assert console_builtin_status('TV',{'console_builtin_gamepad':True})==''
   assert console_builtin_status('Console',{})==''
   enable_pad.assert_not_called()
   assert console_builtin_status('Console',{'console_builtin_gamepad':True})=='Ally gamepad on'
   enable_pad.assert_called_once_with(True)
   enable_pad.side_effect=RuntimeError('test unavailable')
   assert console_builtin_status('Console',{'console_builtin_gamepad':True}).startswith('Could not confirm')
  with patch(__name__+'.configuration',return_value={'handheld_audio':'test','controller_id':'test'}), \
       patch.object(setup,'write') as save_pad:
   save_console_builtin(True)
   save_pad.assert_called_once_with(SETUP,{'handheld_audio':'test','controller_id':'test','console_builtin_gamepad':True})
  with patch.object(built_in_pad,'supported_model',return_value=True),patch.object(built_in_pad,'enabled',return_value=True):
   refresh_builtin_gamepad()
   assert isinstance(builtin_button,tk.Checkbutton) and builtin_checked.get()
   assert builtin_button.cget('text').strip()=='Ally built-in gamepad'
  with patch.object(built_in_pad,'supported_model',return_value=True),patch.object(built_in_pad,'enabled',return_value=False):
   refresh_builtin_gamepad()
   assert not builtin_checked.get() and builtin_button.cget('state')=='normal'
  with patch.object(built_in_pad,'supported_model',return_value=True),patch.object(built_in_pad,'enabled',return_value=None):
   refresh_builtin_gamepad()
   assert builtin_button.cget('state')=='disabled'
  approved_choice=display_picker(win,[dict(key='dp',name='DP monitor',tech=10,connector=1)],approval=True,test=True)
  assert approved_choice[0]['key']=='dp' and approved_choice[1] is True
  native_icon=displays.u.SendMessageW
  native_icon.argtypes=(wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
  native_icon.restype=c.c_ssize_t
  native_handles=[]
  for scheme in ('Day','Dark'):
   apply_scheme(scheme)
   hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
   native_handles.append(native_icon(hwnd,0x007f,0,0))
   assert win.cget('bg')==theme.BG and heading.cget('fg')==theme.FG
   assert all(icons.values())
   for i,name in enumerate(MODES):
    fill,hover=theme.mode_colors(name)
    assert buttons[i].cget('bg')==mode_hints[name].cget('bg')==fill
    assert buttons[i].cget('activebackground')==hover
    assert buttons[i].cget('fg')==buttons[i].cget('activeforeground')==theme.FG
   assert footer.pack_info()['side']=='bottom' and update_button.winfo_manager()=='pack'
   assert project_link.cget('text')=='Beta '+updater.VERSION and project_link in footer.pack_slaves()
   import webbrowser
   from unittest.mock import patch
   with patch.object(webbrowser,'open',return_value=True) as browser:
    project_link.invoke()
    browser.assert_called_once_with('https://github.com/iveli77/AllyCompanion')
   assert update_button.cget('text')=='Update' and update_button.cget('state')==('normal' if updater.configured() else 'disabled')
   assert bool(update_button.cget('command'))==updater.configured() and update_button not in buttons
   assert update_button.cget('bg')==theme.TILE and update_button.cget('disabledforeground')==theme.DISABLED
   badge.record_manual(False,{'tag':'v99.0.0'})
   assert update_button.cget('text')=='\u25cf Update available'
   assert update_button.cget('highlightbackground')==theme.RED
   badge.record_manual(False,None)
   assert update_button.cget('text')=='Update' 
   paint_selection('PC')
   assert tiles['PC'].outline.itemcget(tiles['PC'].shape,'outline')==theme.RED
   assert tiles['PC'].outline.itemcget(tiles['PC'].shape,'fill')==theme.mode_colors('PC')[0]
   dialog=edit_settings();assert dialog.cget('bg')==theme.BG
   text_items=[child.cget('text') for child in dialog.winfo_children() if 'text' in child.keys()]
   desk_check=next(c for c in dialog.winfo_children() if isinstance(c,tk.Checkbutton) and c.cget('text').strip()=='Auto-switch between PC and Handheld (ex: KVM Switch)')
   assert bool(int(dialog.getvar(desk_check.cget('variable'))))==(preferences.get('desk_auto',True) is True)
   assert 'First-time setup...' in text_items and not any('Standalone' in x for x in text_items)
   assert any(c.cget('text')==('G-Helper Users' if ghelper_detected() else 'Pairs best with G-Helper') for row in dialog.winfo_children() for c in row.winfo_children() if 'text' in c.keys())
   dialog.destroy()
   apps_dialog=show_settings(win,MODES);assert apps_dialog.cget('bg')==theme.BG;apps_dialog.destroy()
  assert all(native_handles) and native_handles[0]!=native_handles[1],native_handles
  win.destroy();print('Verified live Day/Dark repaint, compact tiles and tray settings');return
 if not start_hidden:show_compact_menu()
 if not start_hidden and not SETUP.is_file():win.after(250,lambda:setup.open_setup(win,SETUP,PROFILE) if not win.grab_current() else None)
 try:
  if preferences.get('tray') is True:set_tray(True)
 except Exception as ex:
  if start_hidden:win.destroy();return
  status.set('Tray icon unavailable: '+str(ex))
 win.after(100,check)
 win.after(950,watch_tv)
 win.after(950,watch_desk)
 win.after(100,watch_gamepads)
 if toggle_poll is not None:
  def watch_toggle():
   if toggle_poll():
    if win.winfo_viewable():close_menu()
    else:open_from_tray()
   try:win.after(80,watch_toggle)
   except tk.TclError:pass
  win.after(80,watch_toggle)
 if not start_hidden:
  def report_update_ready():
   if win.winfo_viewable():updater.mark_ready(ROOT)
  win.after(750,report_update_ready)
 win.mainloop()

import ctypes as c
from ctypes import wintypes as wt
from contextlib import contextmanager
@contextmanager
def mode_lock():
 k=c.WinDLL('kernel32',use_last_error=True)
 k.CreateMutexW.argtypes=(c.c_void_p,wt.BOOL,wt.LPCWSTR);k.CreateMutexW.restype=wt.HANDLE
 k.CloseHandle.argtypes=(wt.HANDLE,);k.CloseHandle.restype=wt.BOOL
 lock=k.CreateMutexW(None,False,'Local\\AllyCompanion.Beta.Switch')
 err=c.get_last_error()
 if not lock:raise RuntimeError('Could not start the mode switch.')
 try:
  if err==183:raise RuntimeError('Another mode switch is already running.')
  yield
 finally:k.CloseHandle(lock)

def toast(root, title, detail, good=True, test=False, mode=None):
 root.overrideredirect(True)
 root.configure(bg='#111826')
 root.attributes('-topmost',True)
 root.attributes('-alpha',0.96)
 body=tk.Frame(root,bg='#111826',highlightthickness=2,
               highlightbackground='#5de7ac' if good else '#efac61',padx=23,pady=12)
 body.pack(fill='both',expand=True)
 root.mode_image=mode_icon(root,mode,32) if mode else None
 heading=tk.Label(body,text=title,font=('Segoe UI',19,'bold'),bg='#111826',fg='#f4f8ff',anchor='w')
 if root.mode_image:heading.configure(image=root.mode_image,compound='left',padx=2)
 heading.pack(fill='x')
 tk.Label(body,text=detail,wraplength=460,justify='left',font=('Segoe UI',10),bg='#111826',fg='#c5d8ed',anchor='w').pack(fill='x',pady=(2,0))
 root.update_idletasks()
 sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
 rw,rh=root.winfo_reqwidth(),root.winfo_reqheight()
 root.geometry(f'{rw}x{rh}+{max(0,(sw-rw)//2)}+{max(0,int(sh*.80)-rh//2)}')
 displays.u.GetParent.argtypes=(wt.HWND,);displays.u.GetParent.restype=wt.HWND
 displays.u.GetWindowLongW.argtypes=(wt.HWND,c.c_int);displays.u.GetWindowLongW.restype=wt.LONG
 displays.u.SetWindowLongW.argtypes=(wt.HWND,c.c_int,wt.LONG);displays.u.SetWindowLongW.restype=wt.LONG
 hwnd=displays.u.GetParent(root.winfo_id())
 if hwnd:
  flags=displays.u.GetWindowLongW(hwnd,-20)
  displays.u.SetWindowLongW(hwnd,-20,flags|0x08000000|0x80)
 if test:return
 root.deiconify()
 root.after(2350 if good else 5600,root.destroy)
 root.mainloop()

def invoke(mode,test=False):
 if test:
  root=tk.Tk();root.withdraw()
  toast(root,mode+' Mode','Display, sound and controls applied.',True,True,mode);assert root.mode_image;root.update_idletasks();root.destroy()
  print('On-screen mode banner validated');return
 root=tk.Tk();root.withdraw()
 try:
  prefs=optional_json(PREFERENCES)
  theme.set_scheme(prefs.get('theme','Dark') if isinstance(prefs,dict) else 'Dark')
 except (OSError,ValueError):theme.set_scheme('Dark')
 try:
  selected=answer=None
  while True:
   try:
    detail=switch(mode,display_key=selected,app_answer=answer)
    break
   except displays.DisplayChoiceRequired as ex:
    selected=display_picker(root,ex.choices)
    if not selected:root.destroy();return
   except mode_apps.StartupAppsOpen as ex:
    answer=mode_apps.switch_prompt(root,mode,ex)
    if not answer:root.destroy();return
  ok=True
 except Exception as e:detail=str(e);ok=False
 toast(root,mode+' Mode'+('' if ok else ' not applied'),detail,ok,mode=mode)

def toggle_app(start_hidden=False):
 # One event per Windows session; no process scan or force-close.
 k=c.WinDLL('kernel32',use_last_error=True)
 k.CreateEventW.argtypes=(c.c_void_p,wt.BOOL,wt.BOOL,wt.LPCWSTR)
 k.CreateEventW.restype=wt.HANDLE
 k.SetEvent.argtypes=(wt.HANDLE,)
 k.SetEvent.restype=wt.BOOL
 k.WaitForSingleObject.argtypes=(wt.HANDLE,wt.DWORD)
 k.WaitForSingleObject.restype=wt.DWORD
 k.CloseHandle.argtypes=(wt.HANDLE,)
 k.CloseHandle.restype=wt.BOOL
 c.set_last_error(0)
 handle=k.CreateEventW(None,False,False,'Local\\AllyCompanion.Beta.MenuToggle')
 err=c.get_last_error()
 if not handle:raise c.WinError(err)
 try:
  if err==183:
   if not start_hidden and not k.SetEvent(handle):raise c.WinError(c.get_last_error())
  else:
   app(toggle_poll=lambda:k.WaitForSingleObject(handle,0)==0,start_hidden=start_hidden)
 finally:
  k.CloseHandle(handle)

if __name__=='__main__':
 if len(sys.argv)==3 and sys.argv[1] in ('Apply','TestOverlay') and sys.argv[2] in MODES:
  invoke(sys.argv[2],sys.argv[1]=='TestOverlay')
 elif len(sys.argv)==2 and sys.argv[1]=='Capture':
  d=capture();print('Captured: '+', '.join(x['name'] for x in d['devices']))
 elif len(sys.argv)==3 and sys.argv[1]=='Check':
  try: print(switch(sys.argv[2],True))
  except Exception as ex:print('Unavailable: '+str(ex));sys.exit(2)
 elif len(sys.argv)==2 and sys.argv[1]=='CheckPanel':
  print(panel_toggle(True))
 elif len(sys.argv)==2 and sys.argv[1]=='TestGui':app(True)
 elif len(sys.argv)==2 and sys.argv[1]=='Inspect':
  print('Use Console Readiness Check for connected-device status.')
 elif sys.argv[1:]==['TrayStartup']:toggle_app(start_hidden=True)
 else:toggle_app()


