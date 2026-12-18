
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
VR_MODES=MODES
PROJECTION_MODES=('Console','TV')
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

def panel_snapshot():
 """Read a single set of live device details off the GUI thread."""
 live=displays.query()
 paths,_=live
 active=displays.devices(paths)
 try:outputs=audio.inspect()
 except (OSError,RuntimeError):outputs=None
 saved=optional_json(APPLIED_MODE)
 desk=optional_json(PROFILE)
 mode=mode_for_layout(active,outputs[1][1],outputs[0],saved,desk) if outputs else None
 timing='Resolution & refresh rate'
 targets=[]
 if active:
  try:
   targets=displays.timing_targets(mode,live)
   if len(targets)==1:
    hz=displays.enum_mode(targets[0][1],0xffffffff)
    if hz:timing=format_timing(hz)+'  ...'
  except (OSError,RuntimeError):targets=[]
 return mode,active,displays.pair_is_duplicated(paths),outputs,(bool(targets),timing)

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


def projection_record(mode,key):
 if mode not in PROJECTION_MODES:return None
 available=displays.devices(displays.query(1)[0])
 target=available.get(key)
 if not target or displays.is_panel(target) or target.get('is_hmd'):return None
 screen=displays.monitor_profile_id(target,available)
 return mode+':'+screen

def read_projection_profile(mode,key):
 try:
  record=projection_record(mode,key)
  saved=read_screen_positions().get('projection_profiles',{})
  return saved.get(record,{}) if isinstance(saved,dict) else {}
 except (OSError,ValueError,RuntimeError):return {}

def write_projection_profile(mode,key,live,*,timing=None,panel_timing=None):
 if displays.pair_is_duplicated(live[0]):return False  # Extend is the mode-entry default.
 active=displays.devices(live[0])
 pair=displays.console_pair(active)
 if not pair or pair[0]!=key:return False
 record=projection_record(mode,key)
 if record is None:return False
 data=read_screen_positions()
 profiles=data.setdefault('projection_profiles',{})
 if not isinstance(profiles,dict):profiles={};data['projection_profiles']=profiles
 entry=profiles.setdefault(record,{})
 if not isinstance(entry,dict):entry={};profiles[record]=entry
 entry['layout']=displays.pack(*live)
 if timing is not None:entry['timing']=list(timing)
 if panel_timing is not None:entry['panel_timing']=list(panel_timing)
 write_json(SCREEN_POSITIONS,data)
 return True

def capture_console_layout():
 with mode_lock():
  if current_mode()!='Console':raise RuntimeError('Enter Console Mode before saving its layout.')
  live=displays.query()
  active=displays.devices(live[0])
  keys=displays.console_pair(active)
  if not keys or displays.pair_is_duplicated(live[0]):
   raise RuntimeError('Extend the TV and turn on the Ally screen first.')
  modes={}
  for key,device,_,shared in displays.timing_targets('TV',live):
   timing=displays.enum_mode(device,0xffffffff)
   if len(shared)==1 and timing:modes[key]=timing.timing()
  if any(k not in modes for k in keys):raise RuntimeError('Windows could not read both display settings.')
  if not write_projection_profile('Console',keys[0],live,timing=modes[keys[0]],panel_timing=modes[keys[1]]):
   raise RuntimeError('The TV connection changed; no layout saved.')
  return 'Console layout saved for '+active[keys[0]]['name']+'.'

def stored_timing(profile,field):
 value=profile.get(field) if isinstance(profile,dict) else None
 return tuple(value) if isinstance(value,list) and len(value)==3 and all(type(x) is int for x in value) else None

def projection_reference(mode,keys):
 entry=read_projection_profile(mode,keys[0])
 if isinstance(entry,dict) and isinstance(entry.get('layout'),dict):
  try:
   proposed=displays.restore(entry['layout'])
   if set(displays.geometry(proposed))==set(keys):return proposed
  except (KeyError,TypeError,ValueError,OSError,RuntimeError):pass
 return recall_positions(keys)

def confirmed_projection_timing(mode,target,timing):
 if mode not in PROJECTION_MODES or len(target[3])!=1:return False
 with mode_lock():
  if current_mode()!=mode:raise RuntimeError('The mode changed before the setting could be remembered.')
  live=displays.query()
  current=next((t for t in displays.timing_targets(mode,live) if t[0]==target[0] and t[3]==target[3]),None)
  now=displays.enum_mode(current[1],0xffffffff) if current else None
  if not now or now.timing()!=timing:raise RuntimeError('The display changed before the setting could be remembered.')
  return write_projection_profile(mode,target[0],live,timing=timing)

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

def launch_after_mode(mode, *, once=None, loading=None):
 try:
  from companion_apps import launch_for
  opts={}
  if once is not None:opts['once']=once
  if loading is not None:opts['before_launch']=loading
  warning=launch_for(mode,**opts)
  if isinstance(warning,str):return warning
  return '; '.join(warning or ())
 except Exception as ex:
  return 'Startup apps could not be opened: '+str(ex)


def switch(mode,check=False,*,display_key=None,auto_approved=None,automatic=False,app_answer=None,desk_transition=None,console_once=False,loading=None):
 with mode_lock():
  once=None
  if console_once and not check:
   if mode=='Console':once=mode_apps.console_once_target(console_once)
   elif mode=='TV':once=mode_apps.tv_once_target(console_once)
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
    if loading is not None and mode=='Console':warning=launch_after_mode(mode,once=once,loading=loading)
    else:warning=launch_after_mode(mode,once=once) if once is not None else launch_after_mode(mode)
    if once is not None and not warning:result+="\nOpening "+mode_apps.console_alternate_name(once)+" for this session."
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
 p,m,expected,target=(displays.tv_plan(desk,lambda keys:projection_reference(mode,keys),key=display_key,auto_approved=auto_approved,ally_primary=mode=='Console')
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
 if previous_mode in PROJECTION_MODES:
  pair=displays.console_pair({d['key']:d for d in old['devices']})
  if pair:
   try:write_projection_profile(previous_mode,pair[0],displays.restore(old))
   except (OSError,ValueError,RuntimeError):pass
 if tv_display:
  # Revalidate the exact selection before applying.
  p,m,expected,target=displays.tv_plan(desk,lambda keys:projection_reference(mode,keys),key=display_key,auto_approved=auto_approved,ally_primary=mode=='Console')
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
   live=displays.query()
   current=set(displays.devices(live[0]))
   if current==set(expected) and (not tv_display or not displays.pair_is_duplicated(live[0])):break
   time.sleep(.25)
  else:raise RuntimeError('The intended monitors did not become active.')
  if tv_display:
   profile=read_projection_profile(mode,display_key)
   displays.apply_projection_timing(display_key,stored_timing(profile,'timing'),live)
   if mode=='Console':
    panel_timing=stored_timing(profile,'panel_timing')
    if panel_timing:displays.apply_projection_timing(expected[1],panel_timing,displays.query())
    displays.ensure_console_stack(expected,displays.query())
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
  mode=current_mode()
  if mode not in PROJECTION_MODES:raise RuntimeError('Switch to Console or TV Mode first.')
  live=displays.query()
  keys=displays.console_pair(displays.devices(live[0]))
  if not keys:raise RuntimeError('Turn on the Ally screen with one external display active.')
  if displays.pair_is_duplicated(live[0])==duplicate:raise RuntimeError('The layout already changed. Try again.')
  old=displays.pack(*live)
  _,previous_roles=audio.inspect()
  if duplicate:
   remember_positions(old)
   p,m=displays.duplicate_plan(keys,live)
  elif mode=='Console':p,m=displays.console_stack_plan(keys,live)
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
    if (set(displays.devices(observed[0]))==set(keys) and displays.pair_is_duplicated(observed[0])==duplicate
         and (duplicate or mode!='Console' or displays.is_console_stack(observed,keys))):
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
  p,m,expected,on=displays.panel_toggle_plan(live,lambda keys:recall_positions(keys,desk),ally_primary=current_mode()=='Console')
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

def set_windows_app_id():
 """Identify this window as Ally Companion, not its Python runtime."""
 if os.name!='nt':return
 api=c.WinDLL('shell32').SetCurrentProcessExplicitAppUserModelID
 api.argtypes=(wt.LPCWSTR,);api.restype=c.c_long
 api('Owly.AllyCompanion')

def set_windows_relaunch(win,icon):
 """Keep taskbar pin/relaunch pointed at the launcher instead of pythonw.exe."""
 if os.name!='nt':return
 launcher=ROOT/'Ally Companion.exe'
 if not launcher.is_file():return
 from uuid import UUID
 class Key(c.Structure):
  _fields_=[('guid',c.c_ubyte*16),('pid',wt.DWORD)]
 class Value(c.Structure):
  _fields_=[('vt',c.c_ushort),('reserved',c.c_ushort*3),('data',c.c_void_p*2)]
 hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
 iid=(c.c_ubyte*16).from_buffer_copy(UUID('886d8eeb-8cf2-4446-8d02-cdba1dbdcf99').bytes_le)
 fmt=(c.c_ubyte*16).from_buffer_copy(UUID('9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3').bytes_le)
 api=c.WinDLL('shell32').SHGetPropertyStoreForWindow
 api.argtypes=(wt.HWND,c.c_void_p,c.POINTER(c.c_void_p));api.restype=c.c_long
 store=c.c_void_p()
 if api(hwnd,iid,c.byref(store))<0:return
 vtable=c.cast(store,c.POINTER(c.POINTER(c.c_void_p)))[0]
 put=c.WINFUNCTYPE(c.c_long,c.c_void_p,c.POINTER(Key),c.POINTER(Value))(vtable[6])
 release=c.WINFUNCTYPE(c.c_ulong,c.c_void_p)(vtable[2])
 try:
  # Set the relaunch properties before the ID so Explorer reads them together.
  for pid,setting in ((2,f'"{launcher}"'),(3,f'{icon},0'),(4,'Ally Companion Beta'),(5,'Owly.AllyCompanion')):
   key=Key(fmt,pid)
   data=c.create_unicode_buffer(setting)
   value=Value(31)
   value.data[0]=c.addressof(data)
   if put(store,c.byref(key),c.byref(value))<0:break
 finally:release(store)

def app(selftest=False, toggle_poll=None, start_hidden=False, test_settings=False, test_display_auto=False):
 try:preferences=optional_json(PREFERENCES) or {}
 except (OSError,ValueError):preferences={}
 if not isinstance(preferences,dict):preferences={}
 if start_hidden and preferences.get('tray') is not True:return
 theme.set_scheme(preferences.get('theme','Dark'))
 set_windows_app_id()
 win=tk.Tk();win.withdraw();win.title('Ally Companion Beta')
 theme.set_tooltips_enabled(win,preferences.get('tooltips',True) is not False)
 settings_host=None
 bg,tile,border,fg,muted,selected=theme.BG,theme.TILE,theme.EDGE,theme.FG,theme.MUTED,theme.RED
 accent=fg
 win.configure(bg=bg);win.resizable(False,False);win.minsize(365,1);win.geometry(f'{theme.WIDTH}x{theme.PANEL_HEIGHT}')
 panel=tk.Frame(win,bg=bg,padx=15,pady=3);panel.pack(fill='both',expand=True)
 footer_gap=3
 footer=tk.Frame(panel,bg=bg);footer.pack(side='bottom',fill='x',pady=(footer_gap,0))
 header=tk.Frame(panel,bg=bg);header.pack(fill='x')
 viewport=tk.Frame(panel,bg=bg);viewport.pack(fill='both',expand=True)
 body=tk.Canvas(viewport,bg=bg,highlightthickness=0,borderwidth=0,height=1,yscrollincrement=12)
 body.pack(side='left',fill='both',expand=True)
 scroll=tk.Scrollbar(viewport,orient='vertical',command=body.yview,width=11,takefocus=False)
 body.configure(yscrollcommand=scroll.set)
 shell=tk.Frame(body,bg=bg)
 body_item=body.create_window(0,0,anchor='nw',window=shell)
 applying_panel_fit=False
 panel_target_height=0
 balance_section_spacing=None
 def scroll_metrics(_=None):
  body.itemconfigure(body_item,width=max(1,body.winfo_width()))
  needed=shell.winfo_reqheight()
  available=body.winfo_height()
  if (needed>available and not applying_panel_fit and settings_host is None and
      body.winfo_viewable() and available>1 and balance_section_spacing is not None and
      win.winfo_height()==panel_target_height and balance_section_spacing(available-needed)):
   return
  overflow=needed>available
  body.configure(scrollregion=(0,0,body.winfo_width(),needed if overflow else body.winfo_height()))
  if overflow and not scroll.winfo_manager():scroll.pack(side='right',fill='y')
  elif not overflow:
   if scroll.winfo_manager():scroll.pack_forget()
   body.yview_moveto(0)
 body.bind('<Configure>',scroll_metrics)
 shell.bind('<Configure>',scroll_metrics)
 def in_body(widget):
  while widget is not None:
   if widget is shell:return True
   widget=getattr(widget,'master',None)
  return False
 def wheel_body(event):
  if settings_host is not None:
   return settings_host._settings_stack.wheel(event)
  if scroll.winfo_manager() and (event.widget in (body,scroll) or in_body(event.widget)):
   body.yview_scroll((-3 if event.delta>0 else 3),'units')
   return 'break'
 def focus_body(event):
  if scroll.winfo_manager() and in_body(event.widget):
   y=event.widget.winfo_rooty()-body.winfo_rooty()
   aperture=body.winfo_height()
   offset=body.canvasy(0)
   height=shell.winfo_reqheight()
   if y<0:body.yview_moveto(max(0,(offset+y-4)/height))
   elif y+event.widget.winfo_height()>aperture:
    body.yview_moveto((offset+y+event.widget.winfo_height()-aperture+4)/height)
 win.bind('<MouseWheel>',wheel_body,add='+')
 win.bind('<FocusIn>',focus_body,add='+')
 icon=HERE/'Icons'/'Ally Companion App.ico'
 try:
  win.iconbitmap(default=str(icon))
  win.iconbitmap(str(icon))
  win.update_idletasks()
  set_windows_relaunch(win,icon)
 except (OSError,tk.TclError):pass
 heading=theme.heading(header,'Mode','mode',11)
 heading.pack(side='left',fill='x',expand=True)
 grid=tk.Frame(shell,bg=bg);grid.pack(fill='x',pady=(2,0))
 grid.columnconfigure(0,weight=1,uniform='mode');grid.columnconfigure(1,weight=1,uniform='mode')
 from tkinter import messagebox
 from companion_auto import (TvArrivalDetector,DeskModeDetector,arrival_action,
                             DISPLAY_MODES,remembered_routes,arrival_mode,approved_keys)
 from companion_apps import show_settings
 jobs=queue.Queue();probes=queue.Queue();buttons=[];tiles={}
 vr_events=queue.Queue()
 vr_session=mode_apps.VRSession(vr_events.put)
 covers=queue.Queue()
 active_cover=None
 def loading_options():
  v=preferences.get('console_loading')
  return v if isinstance(v,dict) else {}
 def close_cover(focus=None):
  nonlocal active_cover
  if active_cover is None:return
  window=active_cover
  active_cover=None
  intro=getattr(window,'_console_intro',None)
  intro_alpha=intro.handoff() if intro else 0.
  def fade(step):
   if not window.winfo_exists():return
   if step==0:
    if intro:intro.dispose()
    window.destroy()
    if focus:
     try:
      f=mode_apps._bind(displays.u,'SetForegroundWindow',wt.BOOL,wt.HWND)
      f(focus)
     except OSError:pass
    return
   try:window.attributes('-alpha',0. if intro_alpha>=.99 else step/6)
   except tk.TclError:pass
   if intro:intro.handoff_alpha(intro_alpha*step/6)
   window.after(25,lambda:fade(step-1))
  try:can_fade=bool(focus and mode_apps.launcher_fills_screen(focus,window._launch_bounds))
  except (OSError,ValueError):can_fade=False
  fade(6 if can_fade else 0)
 def queue_loading(app_path,options):
  ready=threading.Event()
  bounds=displays.loading_screen_bounds(external=True)
  if bounds is None:return
  token=object()
  opts=theme.LoadingScreens.options(options)
  style=theme.LoadingScreens.for_app(opts,app_path,HERE)
  intro=theme.LoadingScreens.intro_for(opts,app_path)
  if intro and 'folder' in intro:
   intro=dict(intro,_launcher=theme.LoadingScreens.key(app_path),_rotation_file=HERE/'Intro rotation.json')
  covers.put(('show',token,(bounds,style,ready,intro)))
  if not ready.wait(.8):return
  def watch():
   try:targets=mode_apps.loading_window_targets(app_path)
   except (OSError,ValueError):targets=set()
   end=time.monotonic()+(18 if targets else 4)
   stable=0;prior=None
   while time.monotonic()<end and targets:
    try:hwnd=mode_apps.ready_launcher_window(targets,bounds)
    except (OSError,subprocess.SubprocessError,ValueError):hwnd=None
    stable=stable+1 if hwnd and hwnd==prior else int(bool(hwnd))
    prior=hwnd
    if stable>=3:
     covers.put(('close',token,hwnd));return
    time.sleep(.4)
   covers.put(('close',token,None))
  threading.Thread(target=watch,daemon=True,name='Console loading handoff').start()
 def service_cover():
  nonlocal active_cover
  try:
   while True:
    cmd,token,data=covers.get_nowait()
    if cmd=='show':
     bounds,(logo,accent,background,background_image),ready,intro=data
     try:
      close_cover()
      active_cover=theme.console_cover(win,bounds,logo,accent=accent,background=background,
                                       background_image=background_image,blank_for_intro=bool(intro))
      active_cover._launch_token=token
      active_cover._launch_bounds=bounds
      if intro:
       window=active_cover
       def start_intro(window=window,bounds=bounds,intro=intro):
        if active_cover is not window or not window.winfo_exists():return
        try:window._console_intro=theme.ConsoleIntro(window,bounds,intro)
        except (OSError,ValueError,tk.TclError):window._show_loading_fallback()
       window.after(1,start_intro)
      active_cover.bind('<Escape>',lambda _:close_cover())
      active_cover.after(22000,lambda t=token:close_cover() if active_cover is not None and active_cover._launch_token is t else None)
     except (OSError,tk.TclError,ValueError):pass
     finally:ready.set()
    elif active_cover is not None and active_cover._launch_token is token:
     close_cover(data)
  except queue.Empty:pass
 busy=probe_pending=False
 refresh_generation=0
 refresh_inflight=False
 refresh_due=False
 panel_results=queue.Queue()
 def request_panel_refresh():
  nonlocal refresh_inflight,refresh_due
  if refresh_inflight:
   refresh_due=True
   return
  if busy or win.grab_current() or not win.winfo_viewable():return
  refresh_inflight=True
  token=refresh_generation
  original_status=status.get()
  def work():
   try:result=panel_snapshot()
   except Exception:result=None
   panel_results.put((token,original_status,result))
  threading.Thread(target=work,daemon=True,name='Panel device status').start()

 def service_panel_refresh():
  nonlocal refresh_inflight,refresh_due
  try:token,original_status,result=panel_results.get_nowait()
  except queue.Empty:return
  refresh_inflight=False
  if result and token==refresh_generation and not busy and not win.grab_current() and win.winfo_viewable():
   observed,active,duplicated,outputs,timing=result
   if outputs is not None:
    paint_selection(observed)
    refresh_audio_dropdown(outputs)
   refresh_extra_controls(observed,active,duplicated,timing)
   if status.get()==original_status and outputs is not None:
    status.set(observed+' Mode active.' if observed else 'No mode active.')
    label.configure(fg=muted)
   fit_menu()
  if refresh_due:
   refresh_due=False
   request_panel_refresh()

 vr_enabled=mode_apps.vr_enabled()
 tray=tray_menu=None
 detector=TvArrivalDetector()
 desk_detector=DeskModeDetector()
 desk_results=queue.Queue()
 desk_pending=False
 desk_bootstrap=True
 auto_mode=None
 approved={}
 routes=remembered_routes(None)
 def load_auto():
  try:
   data=optional_json(AUTO) or {}
   mode=data.get('mode')
   entries=data.get('approved',{})
   if not isinstance(entries,dict):entries={}
   return (mode if mode in DISPLAY_MODES else None,
           {k:v for k,v in entries.items() if isinstance(v,str)},remembered_routes(data.get('routes')))
  except (OSError,ValueError,AttributeError):return None,{},remembered_routes(None)
 def save_auto(mode,legacy,saved):
  write_json(AUTO,{'mode':mode,'approved':legacy,'routes':saved})
 def edit_auto(parent=win):
  nonlocal auto_mode,detector,approved,routes
  dialog=theme.dialog_for(parent,'Display auto-switch')
  theme.label(dialog,'Default when a wired display connects',font=(theme.FACE,11,'bold')).pack(fill='x')
  theme.label(dialog,'Runs only while the Ally Companion panel is visible.',muted=True).pack(fill='x',pady=(0,8))
  choice=tk.StringVar(dialog,value=auto_mode or 'Off')
  theme.options(dialog,[('Off','Off'),('TV','TV Mode'),('Console','Console Mode')],choice).pack(fill='x')
  theme.label(dialog,'HDMI can switch automatically. Other wired displays ask first. Saved displays can pick a mode; if saved for both, the default above wins. PC setup displays are ignored.',
              muted=True,wraplength=344).pack(fill='x',pady=(8,10))
  restoring=False
  theme.label(dialog,'Remembered displays',font=(theme.FACE,10,'bold')).pack(fill='x')
  row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x',pady=(3,8))
  names=tk.Listbox(row,width=28,height=3,exportselection=False,bg=theme.TILE,fg=theme.FG,
                   selectbackground=theme.SELECTION,selectforeground=theme.FG)
  theme.rounded(names)
  names.pack(side='left',fill='x',expand=True)
  rows=[]
  def repaint_list():
   names.delete(0,'end')
   rows[:]=[(mode,key,name) for mode in DISPLAY_MODES for key,name in routes[mode].items()]
   rows.extend((None,key,name) for key,name in approved.items())
   for mode,key,name in rows:names.insert('end',f"{(mode+' Mode') if mode else 'Default'}: {name}")
   if not rows:names.insert('end','None')
  def commit_auto(mode,remembered,saved):
   nonlocal auto_mode,detector,approved,routes
   try:save_auto(mode,remembered,saved)
   except OSError as ex:
    messagebox.showerror('Display auto-switch','Could not save this change: '+str(ex),parent=dialog)
    return False
   auto_mode=mode if mode in DISPLAY_MODES else None
   approved,routes=remembered,saved
   detector=TvArrivalDetector()
   return True
  def forget():
   indices=names.curselection()
   if rows and indices:
    mode,key,_=rows[indices[0]]
    updated,saved=dict(approved),remembered_routes(routes)
    (saved[mode] if mode else updated).pop(key)
    if commit_auto(auto_mode or 'Off',updated,saved):repaint_list()
  def remember_display(mode):
   try:choices=displays.wired_candidates(desk_settings())
   except (OSError,ValueError,RuntimeError) as ex:
    messagebox.showerror('Display auto-switch','Could not check displays: '+str(ex),parent=dialog)
    return
   if not choices:
    messagebox.showinfo('Display auto-switch','Connect a wired display outside your saved PC setup first.',parent=dialog)
    return
   try:key=display_picker(dialog,choices)
   finally:
    if dialog.winfo_exists():dialog.grab_set()
   if key is None:return
   saved=remembered_routes(routes)
   saved[mode][key]=next(x['name'] for x in choices if x['key']==key)
   if commit_auto(auto_mode or 'Off',dict(approved),saved):repaint_list()
  def change_mode(*_):
   nonlocal restoring
   if restoring or choice.get()==(auto_mode or 'Off'):return
   if not commit_auto(choice.get(),dict(approved),remembered_routes(routes)):
    restoring=True
    try:choice.set(auto_mode or 'Off')
    finally:restoring=False
  repaint_list()
  theme.button(row,'Forget',forget).pack(side='right',padx=(6,0))
  actions=tk.Frame(dialog,bg=theme.BG);actions.pack(fill='x')
  for mode in DISPLAY_MODES:
   theme.button(actions,'Remember for '+mode,lambda mode=mode:remember_display(mode),padx=6).pack(side='left',padx=(0,6))
  choice.trace_add('write',change_mode)
  dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
  return theme.open_dialog(dialog)

 def watch_tv():
  nonlocal probe_pending,routes
  try:
   token,devices=probes.get_nowait();probe_pending=False
   if token is detector and not busy and win.winfo_viewable() and not win.grab_current() and auto_mode:
    arrived=detector.arrivals(None if devices is None else (x['key'] for x in devices))
    trusted=approved_keys(approved,routes)
    key,choices=arrival_action(devices,arrived,trusted)
    if key:setmode(arrival_mode(auto_mode,routes,key),display_key=key,auto_approved=frozenset(trusted),automatic=True)
    elif choices:
     selection=display_picker(win,choices,approval=True)
     if selection:
      picked,remember=selection
      if remember:
       saved=remembered_routes(routes)
       saved[auto_mode][picked['key']]=picked['name']
       try:save_auto(auto_mode,approved,saved)
       except OSError as ex:messagebox.showwarning('Ally Companion','Could not remember this display: '+str(ex),parent=win)
       else:routes=saved
      setmode(auto_mode,display_key=picked['key'],automatic=True)
  except queue.Empty:pass
  if auto_mode and win.winfo_viewable() and not busy and not probe_pending and not win.grab_current() and console_drawer is None:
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
  ready=enabled and not busy and not win.grab_current() and console_drawer is None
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
 details={'Handheld':'Built-in display and audio','PC':'Desk displays and dock audio','Console':'Gaming on TV','TV':'External display for media'}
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
   tiles[mode].set_face_icon(replacements[mode])
  icons=replacements
  for arrow_mode,arrow in launch_arrows.items():
   fill,hover=theme.mode_colors(arrow_mode)
   arrow.configure(bg=hover,activebackground=fill,highlightbackground=hover)
  for frame in tiles.values():frame.repaint()
  theme.settings_gear(settings_button,gear_side)
  if tray is not None:
   try:tray.set_icon(tray_icon_path())
   except (OSError,RuntimeError) as ex:status.set('Tray icon did not update: '+str(ex))
  theme.dark_titlebar(win)
  fit_menu()
 status=tk.StringVar(value='Choose a mode to switch.')
 label=tk.Label(footer,textvariable=status,wraplength=150,justify='left',fg=muted,bg=bg,font=('Segoe UI',9),anchor='w')
 def setmode(mode,*,display_key=None,auto_approved=None,audio_key=None,automatic=False,app_answer=None,desk_transition=None,gamepad_enabled=None,console_once=False):
  nonlocal busy,desk_detector,refresh_generation
  if busy or (mode in ('VR','VRCheck') and not vr_enabled):return
  close_console_drawer()
  refresh_generation+=1
  opts=loading_options()
  loading=(lambda app:queue_loading(app,opts)) if mode=='Console' and opts.get('enabled') is True else None
  if desk_transition is None and mode in (*MODES,'Capture','Undo'):
   desk_detector=DeskModeDetector()
  busy=True
  cancel_reflow()
  for button in buttons:button.config(state='disabled')
  status.set({'Capture':'Saving desk layout...','CaptureConsole':'Saving Console layout...','Panel':'Switching the Ally screen...',
              'Ready':'Checking Console setup...','VR':'Starting VR apps...','VRCheck':'Checking VR setup...','Audio':'Switching audio output...','Gamepad':'Changing the built-in gamepad...','Undo':'Restoring the previous setup...'}.get(mode,'Applying '+mode+' Mode...'))
  label.configure(fg=muted)
  def work():
   try:
    action={'Capture':lambda: 'Desk layout saved: '+', '.join(x['name'] for x in capture()['devices']),
            'CaptureConsole':capture_console_layout,'Panel':panel_toggle,'Ready':ready_to_play,'Undo':undo_switch,'Audio':lambda:override_audio(audio_key),
            'Gamepad':lambda:change_builtin_gamepad(gamepad_enabled),
            'VR':vr_session.prepare,'VRCheck':mode_apps.vr_readiness}
    result=action[mode]() if mode in action else switch(mode,display_key=display_key,auto_approved=auto_approved,automatic=automatic,app_answer=app_answer,desk_transition=desk_transition,console_once=console_once,loading=loading)
    jobs.put((mode,True,result))
   except (displays.DisplayChoiceRequired,mode_apps.StartupAppsOpen) as ex:
    jobs.put((mode,False,(ex,display_key,auto_approved,automatic,app_answer,console_once)))
   except Exception as ex:jobs.put((mode,False,str(ex)))
  threading.Thread(target=work,daemon=False).start()
 def check():
  nonlocal busy,detector
  service_cover()
  service_panel_refresh()
  try:
   mode,ok,msg=jobs.get_nowait()
   busy=False
   if mode=='Console' and (not ok or (isinstance(msg,str) and 'could not be opened' in msg)):
    close_cover()
   if mode not in ('Ready','Audio','Gamepad','VR','VRCheck'):detector=TvArrivalDetector()
   pending=None
   if not ok and isinstance(msg,tuple):
    pending,key,automatic_approved,automatic,app_answer,console_once=msg
    msg='Choose an external display.' if isinstance(pending,displays.DisplayChoiceRequired) else 'Startup apps are still open.' 
   status.set(('Console setup checked.' if ok else 'Could not check setup.') if mode=='Ready' else (('VR setup checked.' if ok else 'Could not check VR setup.') if mode=='VRCheck' else (msg if ok else 'Not applied: '+msg)))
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
    if key:setmode(mode,display_key=key,auto_approved=automatic_approved,automatic=automatic,app_answer=app_answer,console_once=console_once)
    else:status.set('Display selection cancelled.');fit_menu()
   elif isinstance(pending,mode_apps.StartupAppsOpen):
    answer=mode_apps.switch_prompt(win,mode,pending)
    if answer:setmode(mode,display_key=key,app_answer=answer,console_once=console_once)
    else:status.set('Mode switch cancelled.');fit_menu()
   elif mode=='Ready':
    if ok:theme.readiness_notice(win,*msg)
    else:theme.notice(win,'Console Readiness Check',msg,False)
   elif mode=='VRCheck':
    if ok:theme.readiness_notice(win,*msg,title='VR Readiness Check')
    else:theme.notice(win,'VR Readiness Check',msg,False)
   elif mode=='VR':
    if not ok:theme.notice(win,'Prepare VR',msg,False)
    elif msg.startswith('SteamVR is taking longer'):label.configure(fg=theme.WARNING)
  except queue.Empty:pass
  win.after(100,check)
 launch_arrows={}
 console_drawer=None

 def close_console_drawer(*,return_focus=False):
  nonlocal console_drawer
  if console_drawer is None:return False
  panel=console_drawer
  console_drawer=None
  if win.grab_current() is panel:panel.grab_release()
  arrow=panel._launch_arrow
  panel.destroy()
  arrow.configure(text='\u25be')
  if return_focus and arrow.winfo_ismapped():arrow.focus_set()
  return True

 def open_console_menu(event=None,mode='Console'):
  nonlocal console_drawer
  if close_console_drawer(return_focus=True):return 'break'
  if busy or win.grab_current():return 'break'
  console_arrow=launch_arrows[mode]
  targets=mode_apps.console_alternate_paths() if mode=='Console' else mode_apps.tv_alternate_paths()
  if not targets:return 'break'
  pane=tk.Frame(panel,bg=theme.TILE,padx=8,pady=5,highlightthickness=1,highlightbackground=theme.EDGE)
  console_drawer=pane
  pane._launch_arrow=console_arrow
  def place_menu():
   if console_drawer is not pane:return
   pane.update_idletasks()
   if console_drawer is not pane:return
   width=min(252,panel.winfo_width()-16)
   height=pane.winfo_reqheight()
   x=console_arrow.winfo_rootx()+console_arrow.winfo_width()-panel.winfo_rootx()-width
   top=console_arrow.winfo_rooty()-panel.winfo_rooty()
   below=top+console_arrow.winfo_height()+3
   above=top-height-3
   bottom=panel.winfo_height()-8
   y=below if below+height<=bottom else above if above>=8 else max(8,bottom-height)
   pane.place(x=max(8,min(x,panel.winfo_width()-width-8)),y=y,width=width,bordermode='outside')
   pane.lift()
  def outside_press(event):
   x=event.x_root-pane.winfo_rootx()
   y=event.y_root-pane.winfo_rooty()
   if not (0<=x<pane.winfo_width() and 0<=y<pane.winfo_height()):
    close_console_drawer(return_focus=True)
    return 'break'
  pane.bind('<ButtonPress-1>',outside_press)
  pane.bind('<ButtonPress-3>',outside_press)
  head=tk.Frame(pane,bg=theme.TILE);head.pack(fill='x',pady=(0,3))
  theme.label(head,'Launch this time',bg=theme.TILE,font=(theme.FACE,10,'bold')).pack(side='left')
  dismiss=theme.button(head,'Close',lambda:close_console_drawer(return_focus=True),padx=7,pady=2)
  dismiss.pack(side='right')
  launcher_rows=tk.Frame(pane,bg=theme.TILE);launcher_rows.pack(fill='x')
  page_size=3 if panel.winfo_height()>=300 else 2 if panel.winfo_height()>=235 else 1
  pages=(len(targets)+page_size-1)//page_size
  nav=None
  def cycle_focus(event,step):
   controls=[row for row in launcher_rows.winfo_children() if row.cget('state')=='normal']
   if nav is not None:controls.extend(b for b in (prior,more) if b.cget('state')=='normal')
   controls.append(dismiss)
   current=controls.index(event.widget) if event.widget in controls else (-1 if step>0 else 0)
   controls[(current+step)%len(controls)].focus_set()
   return 'break'
  def bind_navigation(widget):
   for event,step in (('<Tab>',1),('<Shift-Tab>',-1),('<Down>',1),('<Up>',-1)):
    widget.bind(event,lambda e,d=step:cycle_focus(e,d))
  bind_navigation(dismiss)
  def choose(target):
   close_console_drawer()
   setmode(mode,console_once=str(target))
  def page(index,focus=True):
   for w in launcher_rows.winfo_children():w.destroy()
   first=None
   for target in targets[index*page_size:(index+1)*page_size]:
    name=mode_apps.console_alternate_name(target)
    available=target.is_file()
    play=theme.button(launcher_rows,name[:28]+(' this time' if available else ' (not found)'),
                      lambda t=target:choose(t),anchor='w',primary=available,padx=12,pady=13,
                      state='normal' if available else 'disabled',takefocus=available)
    play.pack(fill='x',pady=(0,4))
    bind_navigation(play)
    if available and first is None:first=play
   if pages>1:
    prior.configure(state='normal' if index else 'disabled',command=lambda:page(index-1))
    more.configure(state='normal' if index+1<pages else 'disabled',command=lambda:page(index+1))
    caption.configure(text=f'{index+1} / {pages}')
   if focus:
    place_menu()
    (first or dismiss).focus_set()
   return first
  if pages>1:
   nav=tk.Frame(pane,bg=theme.TILE);nav.pack(fill='x',pady=(1,0))
   prior=theme.button(nav,'Previous',lambda:None,padx=7,pady=5);prior.pack(side='left')
   more=theme.button(nav,'Next',lambda:None,padx=8,pady=5);more.pack(side='right')
   caption=theme.label(nav,'',anchor='center',bg=theme.TILE);caption.pack(fill='x',expand=True)
   for widget in (prior,more):bind_navigation(widget)
  first=page(0,focus=False)
  place_menu()
  win.update_idletasks()
  if console_drawer is pane and pane.winfo_viewable():
   pane.grab_set()
   console_arrow.configure(text='\u25b4')
   (first or dismiss).focus_set()
  else:close_console_drawer()
  return 'break'

 for i,n in enumerate(MODES):
  fill,hover=theme.mode_colors(n)
  frame=theme.ModeTile(grid,n)
  frame.grid(row=i//2,column=i%2,sticky='nsew',padx=(0,3) if i%2==0 else (3,0),pady=(0,5))
  tiles[n]=frame
  button=tk.Button(frame,text=n,command=lambda z=n:setmode(z),font=('Segoe UI',11),bg=fill,fg=fg,activebackground=hover,activeforeground=fg,disabledforeground=muted,highlightthickness=0,relief='flat',cursor='hand2',padx=4,pady=2,bd=0,takefocus=True)
  if icons[n]:button.configure(image=icons[n],compound='left')
  split=bool(mode_apps.console_alternate_paths()) if n=='Console' else n=='TV' and bool(mode_apps.tv_alternate_paths())
  frame.configure(height=49)
  frame.pack_propagate(False)
  button.pack(fill='both',expand=True,padx=(5,57) if split else 5,pady=3);buttons.append(button)
  frame.attach_face(button,icons[n])
  theme.tooltip(button,details[n])
  if n in ('Console','TV'):
   arrow=tk.Button(frame,text='\u25be',font=('Segoe UI Symbol',14),bg=hover,fg=fg,
      activebackground=fill,activeforeground=fg,disabledforeground=muted,
      relief='flat',bd=0,highlightthickness=1,highlightbackground=hover,padx=1,pady=0,
      cursor='hand2',takefocus=True)
   launch_arrows[n]=arrow
   if split:arrow.place(relx=1.0,x=-5,y=4,anchor='ne',width=48,relheight=1.0,height=-8)
   theme.rounded(arrow,8)
   menu=lambda event=None,mode=n:open_console_menu(event,mode)
   arrow.configure(command=menu)
   arrow.bind('<Return>',menu)
   button.bind('<Button-3>',menu)
   theme.tooltip(arrow,f'Choose a different launcher for this session. Your usual {n} startup apps stay unchanged.')
  frame.outline.bind('<Button-1>',lambda _,b=button:b.invoke())
  button.bind('<Return>',lambda _,b=button:b.invoke())
 console_arrow=launch_arrows['Console']
 def refresh_console_arrow(mode='Console'):
  arrow=launch_arrows[mode]
  visible=bool(mode_apps.console_alternate_paths() if mode=='Console' else mode_apps.tv_alternate_paths())
  if visible:arrow.place(relx=1.0,x=-5,y=4,anchor='ne',width=48,relheight=1.0,height=-8)
  else:
   if console_drawer is not None and console_drawer._launch_arrow is arrow:close_console_drawer()
   arrow.place_forget()
  buttons[MODES.index(mode)].pack_configure(padx=(5,57) if visible else 5)
  fit_menu()
 def control_section(title,icon,parent):
  section=tk.Frame(parent,bg=bg)
  tk.Frame(section,bg=border,height=1).pack(fill='x')
  theme.heading(section,title,icon).pack(fill='x',pady=(2,1))
  return section
 device_stack=tk.Frame(shell,bg=bg)
 controls=control_section('Display controls','display',device_stack)
 display_actions=tk.Frame(controls,bg=bg)
 save=tk.Button(display_actions,text='Save layout for PC Mode',command=lambda:setmode('Capture'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 theme.rounded(save)
 buttons.append(save)
 theme.tooltip(save,'Save this mode’s display setup without switching. Console layouts are remembered separately for each TV.')
 save.bind('<Return>',lambda _:save.invoke())
 panel_button=tk.Button(display_actions,text='Ally screen',command=lambda:setmode('Panel'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 theme.rounded(panel_button)
 buttons.append(panel_button)
 panel_button.bind('<Return>',lambda _:panel_button.invoke())
 def resolution_dialog():
  run_mode=current_mode()
  try:targets=displays.timing_targets(run_mode)
  except (OSError,RuntimeError):targets=[]
  if not targets:
   status.set('No active display can be adjusted.');return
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
      if run_mode=='Console' and len(target[3])==1:
       pair=displays.console_pair(displays.devices(after[0]))
       if pair:
        displays.ensure_console_stack(pair,after)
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
   preview_button.pack_forget();remember_button.pack_forget();keep_button.pack(side='left')
   cancel_button.configure(text='Revert')
   tick()
  def keep_timing(use_preview=False):
   applied=pending[2] if use_preview and pending else previous
   if applied is None:return
   timing=applied.timing()
   message='Display settings kept: '+format_timing(applied)
   try:
    if confirmed_projection_timing(run_mode,target,timing):
     message='Remembered for this screen in '+run_mode+' Mode: '+format_timing(applied)
   except (OSError,ValueError,RuntimeError) as ex:
    message+=' / Not remembered: '+str(ex)
   finish(message)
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
   try:
    if run_mode=='Console' and len(target[3])==1:
     pair=displays.console_pair(displays.devices(displays.query()[0]))
     detected=(pair[0],) if pair else None
    else:detected=displays.primary_external() if run_mode=='TV' and len(target[3])==1 else None
    can_remember=bool(detected and target[0]==detected[0] and previous is not None)
   except (OSError,RuntimeError):can_remember=False
   if can_remember:
    if not remember_button.winfo_manager():remember_button.pack(side='left',padx=(5,0))
   else:remember_button.pack_forget()
   if choices:listing.selection_set(0)
  preview_button=theme.button(row,'Preview',preview,primary=True);preview_button.pack(side='left')
  keep_button=theme.button(row,'Keep',lambda:keep_timing(True),primary=True)
  remember_button=theme.button(row,'Remember current',keep_timing)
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
  if busy or win.grab_current() or current_mode() not in PROJECTION_MODES:return
  dialog=theme.dialog_for(win,'Display layout')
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
  win._app_closing=True
  if resolution_window and resolution_window[0].winfo_exists():resolution_window[1]()
  if tray is not None:
   tray.close();tray=None
  win.destroy()

 def close_menu():
  nonlocal detector
  grabbed=win.grab_current()
  if grabbed is not None and grabbed not in (win,console_drawer,tray_menu):
   if not resolution_window or grabbed is not resolution_window[0]:
    grabbed.lift();return
  # Remove the outer window first, then reset the views underneath it.
  win.withdraw()
  cancel_reflow()
  close_console_drawer()
  if settings_host is not None:
   win._hiding_app=True
   try:settings_host.destroy()
   finally:win._hiding_app=False
  if resolution_window and resolution_window[0].winfo_exists():resolution_window[1]()
  if tray is None and not vr_session.active:
   quit_menu();return
  detector=TvArrivalDetector()
  if tray_menu is not None:tray_menu.unpost()

 def show_compact_menu():
  # Place and size the hidden window on its target display before showing it.
  # Delayed repositioning is only needed after an actual display change.
  cancel_reflow()
  close_only_caption()
  anchor=displays.menu_left_anchor()
  if anchor is not None:
   # An explicit Tk position survives first map; a native-only move can
   # be overridden by Windows' default window placement.
   win.positionfrom('user')
   win.geometry(f'+{anchor[0]}+{anchor[1]}')
   win.update_idletasks()
  fit_menu()
  if tray is None:
   win.state('normal')
   win.after_idle(lambda:fit_menu() if win.winfo_viewable() and settings_host is None else None)
   return
  # Tk recreates the visible surface when a resident tray window maps again.
  # Keep that first native frame hidden until the themed surface has painted,
  # then reveal it in one step. This is not an opening animation.
  win.attributes('-alpha',0.)
  try:
   theme.disable_window_animation(win)
   theme.dark_titlebar(win)
   win.state('normal')
   win.update_idletasks()
   fit_menu()
   theme.flush_window_paint(win)
  finally:
   win.attributes('-alpha',1.)

 def open_from_tray():
  if not win.winfo_viewable():show_compact_menu()
  win.lift()
  focused=win.grab_current()
  if focused is not None:
   focused.winfo_toplevel().lift()
   focused.focus_force()
  else:win.focus_force()
  # The panel is already mapped when these checks run.
  win.after(25,request_panel_refresh)
  win.after(25,lambda:scan_gamepads(force=True))

 # Treat a visible panel behind another app as closed from the user's
 # perspective. Only the frontmost panel should respond by hiding.
 last_menu_press=float('-inf')
 def handle_menu_press(now=None):
  nonlocal last_menu_press
  now=time.monotonic() if now is None else now
  if now-last_menu_press<.35:return
  last_menu_press=now
  user32=displays.u
  user32.GetForegroundWindow.restype=wt.HWND
  hwnd=user32.GetParent(win.winfo_id()) or win.winfo_id()
  if win.winfo_viewable() and user32.GetForegroundWindow()==hwnd:
   close_menu()
  else:
   open_from_tray()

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
  return icon

 def set_tray(enabled):
  nonlocal tray
  if enabled and tray is None:
   from companion_tray import Tray
   tray=Tray(win,tray_icon_path(),open_from_tray,show_tray_menu)
  elif not enabled and tray is not None:
   tray.close();tray=None

 def edit_settings():
  nonlocal settings_host
  if settings_host is not None:return settings_host
  if win.grab_current() is not None:return None
  close_console_drawer()
  def return_to_modes():
   nonlocal settings_host
   settings_host=None
   panel.pack(fill='both',expand=True)
   if win.winfo_exists():
    fit_menu()
    if win.winfo_viewable():settings_button.focus_set()
  dialog=theme.SettingsMount(win,return_to_modes,preferred_menu_height())
  settings_host=dialog
  def remember_settings_section(name):
   if preferences.get('settings_section')==name:return
   preferences['settings_section']=name
   try:write_json(PREFERENCES,preferences)
   except OSError:pass  # This convenience preference must not block navigation.
  stack=theme.SettingsStack(dialog,initial_section=preferences.get('settings_section'),
                            on_section=remember_settings_section)
  general,display,launchers,devices=(stack.groups[k] for k in ('General','Displays','Launchers','Devices'))
  def section(parent,title):
   theme.label(parent,title.upper(),muted=True,font=(theme.FACE,9,'bold')).pack(fill='x',pady=(7,4))
  def row_button(parent,title,action,tip=None):
   btn=theme.button(parent,title,action,anchor='w',pady=7)
   btn.pack(fill='x',pady=(0,5))
   if tip:theme.tooltip(btn,tip)
   return btn
  from companion_startup import startup_setting
  launcher=ROOT/'Ally Companion.exe'
  try:prior_start=startup_setting(launcher)
  except (OSError,RuntimeError,subprocess.SubprocessError):prior_start=None
  dark=tk.BooleanVar(dialog,value=theme.SCHEME=='Dark')
  enabled=tk.BooleanVar(dialog,value=tray is not None)
  start=tk.BooleanVar(dialog,value=bool(prior_start))
  beta_updates=tk.BooleanVar(dialog,value=preferences.get('beta_updates') is True)
  section(general,'Appearance')
  theme.checkbox(general,'Use dark appearance',dark).pack(fill='x',pady=(0,3))
  show_tips=tk.BooleanVar(dialog,value=preferences.get('tooltips',True) is not False)
  saving_tips=False
  def save_tips():
   nonlocal saving_tips
   if saving_tips:return
   value=show_tips.get()
   try:write_json(PREFERENCES,{**preferences,'tooltips':value})
   except OSError as ex:
    saving_tips=True
    try:show_tips.set(preferences.get('tooltips',True) is not False)
    finally:saving_tips=False
    messagebox.showerror('Companion settings','Could not save tooltip setting: '+str(ex),parent=dialog)
    return
   preferences['tooltips']=value
   theme.set_tooltips_enabled(win,value)
  tip_check=theme.checkbox(general,'Show tooltips',show_tips)
  tip_check.pack(fill='x',pady=(0,3))
  theme.tooltip(tip_check,'Show brief explanations when you hover over or tab to a control.')
  show_tips.trace_add('write',lambda *_:save_tips())
  section(general,'Windows')
  tray_check=theme.checkbox(general,'Show Windows tray icon',enabled)
  tray_check.pack(fill='x',pady=(0,3))
  theme.tooltip(tray_check,'Keep Ally Companion within reach from the notification area when its panel is closed.')
  theme.checkbox(general,'Start with Windows',start,enabled=prior_start is not None).pack(fill='x',pady=(0,4))
  if prior_start is None:
   theme.label(general,'Windows Startup is unavailable.',muted=True,wraplength=344).pack(fill='x',pady=(0,4))
  theme.label(general,'Starts quietly in the tray without switching modes or opening apps.',
              muted=True,wraplength=344).pack(fill='x',pady=(0,10))
  if updater.configured():
   section(general,'Updates')
   beta_check=theme.checkbox(general,'Include beta updates',beta_updates)
   beta_check.pack(fill='x',pady=(0,3))
   theme.tooltip(beta_check,'On: Check for stable and beta releases.\nOff: Check for stable releases only.\nYou always choose whether to install.')
  about_title='Ally Companion  |  Beta '+updater.VERSION
  about_purpose=('I wanted my ROG Ally to feel like a console on the big screen, then switch back '
                 'to handheld or my PC setup without hunting through Windows settings. '
                 'Ally Companion makes that a one-click switch for displays, audio, and controls.')
  about_invitation=("If you'd like to improve Ally Companion or bring any of its features into your own project, "
                    "I'd love to see what you build.")
  about_beta='Independent beta. Tested on the original ROG Ally Z1 Extreme. G-Helper is optional.'
  about_credits='Ivan Linares: concept and testing. Owly: development.'
  ghelper_release='https://github.com/seerge/g-helper/releases/latest'
  def open_ghelper_release():
   import webbrowser
   if not webbrowser.open(ghelper_release):
    messagebox.showinfo('G-Helper',ghelper_release,parent=win)
  def open_about():
   page=theme.dialog_for(dialog,'About Ally Companion')
   body_font=(theme.FACE,12)
   detail_font=(theme.FACE,11)
   wrap=354  # Leave room for the settings scrollbar on short screens.
   theme.label(page,about_title,font=(theme.FACE,14,'bold'),wraplength=wrap).pack(fill='x',pady=(0,10))
   theme.label(page,about_purpose,font=body_font,wraplength=wrap).pack(fill='x',pady=(0,10))
   theme.label(page,about_invitation,font=body_font,wraplength=wrap).pack(fill='x',pady=(0,10))
   theme.label(page,about_beta,font=detail_font,muted=True,wraplength=wrap).pack(fill='x',pady=(0,12))
   theme.label(page,'Credits',font=(theme.FACE,12,'bold')).pack(fill='x')
   theme.label(page,about_credits,font=detail_font,muted=True,wraplength=wrap).pack(fill='x',pady=(3,4))
   thanks=tk.Frame(page,bg=theme.BG);thanks.pack(fill='x',pady=(0,12))
   theme.label(thanks,'Thanks to ',font=detail_font,muted=True).pack(side='left')
   helper_link=theme.button(thanks,'G-Helper',open_ghelper_release,font=(theme.FACE,11,'underline'),
                            plain=True,padx=0,pady=0)
   helper_link.pack(side='left')
   theme.label(thanks,' and its contributors.',font=detail_font,muted=True).pack(side='left')
   theme.tooltip(helper_link,'Latest G-Helper release on GitHub',above=True)
   theme.button(page,'View project on GitHub',open_project,anchor='w',font=detail_font).pack(fill='x')
   return theme.open_dialog(page)
  about_link=row_button(general,'About Ally Companion',open_about)
  theme.tooltip(about_link,'\n\n'.join((about_title,about_purpose,about_invitation,about_beta,about_credits+' Thanks to the G-Helper contributors.',
                                         'Select About to open the GitHub link.')),
                wraplength=310,above=True)
  desk_auto=tk.BooleanVar(dialog,value=preferences.get('desk_auto',True) is True)
  section(display,'PC and Handheld')
  desk_check=theme.checkbox(display,'Auto-mode switch (ex: KVM switch)',desk_auto)
  desk_check.pack(fill='x',pady=(0,3))
  theme.tooltip(desk_check,'Automatically switches between PC and Handheld when your saved desktop setup disconnects or reconnects.\n\nFor example, if you share displays with another computer through a KVM switch, switching away from the Ally enters Handheld when all saved displays disconnect. Switching back restores PC Mode when the displays and dock audio return.\n\nKeep Ally Companion in the tray to switch live, or reopen it to catch up.',wraplength=330)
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
     theme.dark_titlebar(win)
     stack.render()
   finally:saving=False
  for key,var in [('theme',dark),('tray',enabled),('start',start),('beta',beta_updates),('desk_auto',desk_auto)]:
   var.trace_add('write',lambda *_,name=key:save_preferences(name))
  def open_child(open_dialog):
   return open_dialog()
  def open_auto():
   child=edit_auto(dialog)
   def refresh(event):
    if event.widget is child and dialog.winfo_exists():
     auto_settings.configure(text='Display auto-switch: '+(auto_mode or 'Off'))
   child.bind('<Destroy>',refresh,add='+')
   return child
  section(display,'External displays')
  auto_settings=row_button(display,'Display auto-switch: '+(auto_mode or 'Off'),open_auto,
                           'Choose whether connecting an external display switches to TV or Console Mode.')
  theme.label(display,'Choose what happens when a TV or monitor connects.',muted=True,
              wraplength=365).pack(fill='x',pady=(0,5))
  section(launchers,'Startup')
  row_button(launchers,'Startup apps...',lambda:show_settings(dialog,MODES),
             'Choose which apps open automatically when you enter each mode.')
  row_button(launchers,'Console arrow (alt. launcher setups)',lambda:mode_apps.edit_console_arrow(dialog,refresh_console_arrow),
             'Add alternate launchers to the arrow beside Console. Pick one for a single session without changing your usual startup apps.')
  row_button(launchers,'TV arrow (alt. launcher setups)',
             lambda:mode_apps.edit_console_arrow(dialog,lambda:refresh_console_arrow('TV'),mode='TV'),
             'Add one-time launchers to TV Mode without changing the usual TV startup apps.')
  section(launchers,'Console mode')
  section(devices,'Setup')
  row_button(devices,'First-time setup...',lambda:setup.open_setup(dialog,SETUP,PROFILE),
             'Set up PC Mode for a dock with an audio output and one or more external displays. You can also choose audio devices and a Console gamepad.')
  ghelper_settings(devices,ROOT).pack(fill='x',pady=(7,10))
  section(devices,'Virtual reality')
  def edit_loading():
   from tkinter import filedialog,colorchooser,simpledialog,ttk
   child=theme.dialog_for(dialog,'Console loading screens')
   opts=theme.LoadingScreens.options(loading_options())
   enabled=tk.BooleanVar(child,value=opts['enabled'])
   screen=tk.StringVar(child,value=theme.LoadingScreens.FALLBACK)
   artwork=tk.StringVar(child)
   mappings=tk.StringVar(child)
   def commit():
    saved={**preferences,'console_loading':theme.LoadingScreens.options({**opts,'enabled':enabled.get()})}
    try:write_json(PREFERENCES,saved)
    except OSError as ex:
     messagebox.showerror('Console loading screens',str(ex),parent=child);return False
    preferences.clear();preferences.update(saved)
    return True
   theme.checkbox(child,'Show while a Console app opens',enabled).pack(fill='x',pady=(0,6))
   theme.label(child,'ROG Ally is the fallback for unmapped launchers.',muted=True,anchor='w').pack(fill='x',pady=(0,5))
   row=tk.Frame(child,bg=theme.BG);row.pack(fill='x',pady=(0,4))
   picker=ttk.Combobox(row,textvariable=screen,state='readonly',width=21)
   picker.pack(side='left',fill='x',expand=True,padx=(0,5))
   def add():
    existing=[n for n in theme.LoadingScreens.saved_profiles(opts,HERE) if n not in theme.LoadingScreens.profile_names(opts,HERE)]
    chooser=theme.dialog_for(child,'Add a loading screen')
    def continue_with(name):
     chooser.destroy()
     map_launcher(name)
    if existing:
     choice=ttk.Combobox(chooser,values=existing,state='readonly')
     choice.current(0);choice.pack(fill='x',pady=(0,5))
     theme.button(chooser,'Map this screen...',lambda:continue_with(choice.get())).pack(fill='x',pady=(0,5))
    def custom_name():
     name=simpledialog.askstring('New loading screen','Name this loading screen:',parent=chooser)
     if not name or not name.strip():return
     name=name.strip()
     if len(name)>36 or name.casefold() in {s.casefold() for s in (*theme.LoadingScreens.PRESETS,*opts['screens'])}:
      messagebox.showerror('New loading screen','Choose a unique name of up to 36 characters.',parent=chooser);return
     continue_with(name)
    theme.button(chooser,'New custom screen...',custom_name).pack(fill='x')
    chooser.bind('<Destroy>',lambda e:child.grab_set() if e.widget is chooser and child.winfo_exists() else None)
    theme.open_dialog(chooser,width=294)
   theme.button(row,'+ New',add).pack(side='left')
   theme.label(child,textvariable=artwork,muted=True,anchor='w',width=41).pack(fill='x')
   def custom():
    file=filedialog.askopenfilename(parent=child,title='Choose a loading-screen logo',filetypes=[('PNG image','*.png')])
    if not file:return
    try:
     path=pathlib.Path(file)
     if path.suffix.lower()!='.png' or path.stat().st_size>10_000_000:raise ValueError('Choose a PNG smaller than 10 MB.')
     with path.open('rb') as stream:head=stream.read(24)
     if len(head)!=24 or head[:8]!=b'\x89PNG\r\n\x1a\n' or max(int.from_bytes(head[16:20],'big'),int.from_bytes(head[20:24],'big'))>4096:
      raise ValueError('Choose a PNG up to 4096 pixels wide or tall.')
     tk.PhotoImage(master=child,file=str(path))
    except (OSError,ValueError,tk.TclError) as ex:
     messagebox.showerror('Console loading screens',str(ex),parent=child);return
    opts['screens'].setdefault(screen.get(),{})['path']=str(path)
    if commit():refresh()
   def color(slot,default):
    initial=opts['screens'].get(screen.get(),{}).get(slot,default)
    rgb,choice=colorchooser.askcolor(color=initial,parent=child)
    if choice:
     opts['screens'].setdefault(screen.get(),{})[slot]=choice
     if commit():refresh()
   def set_background_image(file):
    name=screen.get()
    previous=theme.LoadingScreens.options(opts)
    entry=opts['screens'].setdefault(name,{})
    if file:entry['background_image']=str(file)
    else:entry.pop('background_image',None)
    if commit():refresh()
    else:opts.clear();opts.update(previous)
   def choose_background():
    file=filedialog.askopenfilename(parent=child,title='Choose a background image',
                                    filetypes=[('PNG or JPEG image','*.png *.jpg *.jpeg')])
    if not file:return
    try:
     path=pathlib.Path(file)
     if path.suffix.lower() not in ('.png','.jpg','.jpeg') or path.stat().st_size>25_000_000:
      raise ValueError('Choose a PNG or JPEG smaller than 25 MB.')
     theme.scaled_png(path,64,36,fill=True)
    except (OSError,ValueError) as ex:
     messagebox.showerror('Background image','Could not open this image. '+str(ex),parent=child);return
    set_background_image(path)
   def preview():
    bounds=displays.loading_screen_bounds()
    logo,accent,background,background_image=theme.LoadingScreens.appearance(opts,screen.get(),HERE)
    if bounds:
     cover=theme.console_cover(win,bounds,logo,preview=True,accent=accent,background=background,background_image=background_image)
     cover.grab_set()
     cover.bind('<Destroy>',lambda e:child.grab_set() if e.widget is cover and child.winfo_exists() else None)
   row=tk.Frame(child,bg=theme.BG);row.pack(fill='x',pady=(4,4))
   for title,fn in [('Choose PNG...',custom),('BG color',lambda:color('background','#080a12')),
                    ('Accent',lambda:color('accent','#ed4161')),('Preview',preview)]:
    theme.button(row,title,fn).pack(side='left',fill='x',expand=True,padx=(0,3))
   def reset():
    name=screen.get()
    if name in theme.LoadingScreens.PRESETS:
     opts['screens'].pop(name,None)
    elif messagebox.askyesno('Remove loading screen',f'Remove {name}? Its launchers will use ROG Ally.',parent=child):
     theme.LoadingScreens.remove_profile(opts,name);screen.set(theme.LoadingScreens.FALLBACK)
    else:return
    if commit():refresh()
   bg_row=tk.Frame(child,bg=theme.BG);bg_row.pack(fill='x',pady=(0,3))
   choose_bg=theme.button(bg_row,'Background image...',choose_background)
   choose_bg.pack(side='left',fill='x',expand=True,padx=(0,4))
   clear_bg=theme.button(bg_row,'Clear image',lambda:set_background_image(None))
   clear_bg.pack(side='left',fill='x',expand=True)
   theme.label(child,'Use an image at least as large as your screen (3840 × 2160 for 4K). Match your screen\'s aspect ratio to avoid cropping.',
               muted=True,anchor='w',justify='left',wraplength=320).pack(fill='x',pady=(0,5))
   reset_button=theme.button(child,'Restore default art',reset)
   reset_button.pack(fill='x',pady=(0,5))
   theme.label(child,'Mapped launchers',anchor='w').pack(fill='x')
   mapped=tk.Listbox(child,height=2,width=39,bg=theme.TILE,fg=theme.FG,
                     selectbackground=theme.PRIMARY,selectforeground=theme.FG,exportselection=False)
   mapped.pack(fill='x',pady=(2,4))
   keys=[]
   def refresh(*_):
    active=theme.LoadingScreens.profile_names(opts,HERE)
    if screen.get() not in active:screen.set(theme.LoadingScreens.FALLBACK)
    name=screen.get()
    picker.configure(values=active)
    path=opts['screens'].get(name,{}).get('path')
    art=pathlib.Path(path).name if path else ('Original logo' if name in theme.LoadingScreens.PRESETS else 'No logo set; uses ROG Ally')
    artwork.set(art if len(art)<41 else art[:37]+'...')
    mapping_state='disabled' if name==theme.LoadingScreens.FALLBACK else 'normal'
    map_button.configure(state=mapping_state)
    unmap_button.configure(state=mapping_state)
    bg=opts['screens'].get(name,{}).get('background_image')
    clear_bg.configure(state=('normal' if bg else 'disabled'))
    choose_bg.configure(text='Change background image...' if bg else 'Background image...')
    reset_button.configure(text='Restore default art' if name in theme.LoadingScreens.PRESETS else 'Remove this screen')
    keys[:]=[k for k,v in opts['assignments'].items() if v==name]
    mapped.delete(0,'end')
    for app in keys:mapped.insert('end',mode_apps.console_alternate_name(pathlib.Path(app)))
   def map_launcher(name=None):
    name=name or screen.get()
    if name==theme.LoadingScreens.FALLBACK:return
    chooser=theme.dialog_for(child,'Map a launcher')
    def apply(path):
     try:
      app=mode_apps._app_path(str(path))
      if not app.is_file():raise ValueError('That launcher is no longer available.')
     except (OSError,ValueError) as ex:messagebox.showerror('Map a launcher',str(ex),parent=chooser);return
     existing=opts['assignments'].get(theme.LoadingScreens.key(app))
     if existing and existing!=name and not messagebox.askyesno('Replace loading screen?',
             f'{mode_apps.console_alternate_name(app)} already uses {existing}. Use {name} instead?',parent=win):
      return
     before=theme.LoadingScreens.options(opts)
     if name not in theme.LoadingScreens.PRESETS:opts['screens'].setdefault(name,{})
     theme.LoadingScreens.map_app(opts,app,name)
     if commit():
      screen.set(name);chooser.destroy();child.grab_set();refresh()
     else:
      opts.clear();opts.update(before)
    candidates=mode_apps.configured_launcher_candidates()
    if candidates:
     theme.label(chooser,'Already configured in Ally Companion',muted=True).pack(fill='x',pady=(0,4))
     choices=ttk.Combobox(chooser,state='readonly',values=[f'{i+1}. {mode_apps.console_alternate_name(p)} ({origin})'
                                                            for i,(p,origin) in enumerate(candidates)],width=29)
     choices.pack(fill='x',pady=(0,4))
     selected_path=tk.StringVar(chooser)
     theme.label(chooser,textvariable=selected_path,muted=True,wraplength=335).pack(fill='x',pady=(0,5))
     def assign_selected():
      i=choices.current()
      if i>=0:apply(candidates[i][0])
     assign=theme.button(chooser,'Assign selected launcher',assign_selected)
     assign.pack(fill='x',pady=(0,5))
     def show_selection(_=None):
      i=choices.current()
      selected_path.set(str(candidates[i][0]) if i>=0 else 'Choose a launcher from the list.')
      assign.configure(state='normal' if i>=0 else 'disabled')
     preferred=mode_apps.suggested_loading_launcher(candidates,name)
     if preferred is not None:choices.current(preferred)
     choices.bind('<<ComboboxSelected>>',show_selection)
     show_selection()
    def browse():
     file=filedialog.askopenfilename(parent=chooser,title='Choose a launcher',filetypes=[('Apps or shortcuts','*.exe *.lnk')])
     if file:apply(file)
    theme.button(chooser,'Browse for app or shortcut...',browse).pack(fill='x')
    chooser.bind('<Destroy>',lambda e:child.grab_set() if e.widget is chooser and child.winfo_exists() else None)
    theme.open_dialog(chooser,width=294)
   def unmap():
    if screen.get()==theme.LoadingScreens.FALLBACK:return
    choice=mapped.curselection()
    if choice:
     opts['assignments'].pop(keys[choice[0]],None)
     if commit():refresh()
   row=tk.Frame(child,bg=theme.BG);row.pack(fill='x')
   map_button=theme.button(row,'Map launcher...',map_launcher)
   map_button.pack(side='left',fill='x',expand=True,padx=(0,4))
   unmap_button=theme.button(row,'Unmap selected',unmap)
   unmap_button.pack(side='left',fill='x',expand=True)
   enabled.trace_add('write',lambda *_:commit())
   picker.bind('<<ComboboxSelected>>',refresh)
   refresh()
   return theme.open_dialog(child,width=352)
  row_button(launchers,'Console loading screens...',edit_loading,
             'Cover the desktop while a Console launcher opens. Customize the fallback or match a screen to a specific launcher.')
  def edit_intros():
   from tkinter import filedialog,ttk
   child=theme.dialog_for(dialog,'Console intro videos')
   opts=theme.LoadingScreens.options(loading_options())
   picks=list(mode_apps.configured_launcher_candidates())
   known={theme.LoadingScreens.key(p) for p,source in picks}
   for key in opts['intros']:
    if key not in known:picks.append((pathlib.Path(key),'Saved assignment'))
   include=tk.BooleanVar(child,value=opts['enabled'])
   sound=tk.BooleanVar(child,value=False)
   display_path=tk.StringVar(child,value='')
   def save(new):
    before={**preferences,'console_loading':new}
    try:write_json(PREFERENCES,before)
    except OSError as ex:
     messagebox.showerror('Console intro videos',str(ex),parent=child);return False
    preferences.clear();preferences.update(before)
    opts.clear();opts.update(new)
    return True
   def set_enabled():
    if not save({**opts,'enabled':include.get()}):include.set(opts['enabled'])
   enabled_widget=theme.checkbox(child,'Show Console loading screens',include)
   enabled_widget.configure(command=set_enabled)
   enabled_widget.pack(fill='x',pady=(0,6))
   theme.label(child,'Optional MP4 on the launcher display. The launcher starts right away; '
                     'the original loading screen stays available.',muted=True,wraplength=328,
                     anchor='w',justify='left').pack(fill='x',pady=(0,8))
   theme.label(child,'Launcher',anchor='w').pack(fill='x')
   pick=ttk.Combobox(child,state='readonly',values=[f'{i+1}. {mode_apps.console_alternate_name(p)} ({source})'
                    for i,(p,source) in enumerate(picks)],width=35)
   pick.pack(fill='x',pady=(2,4))
   if picks:pick.current(0)
   def selected():
    i=pick.current()
    return picks[i][0] if 0<=i<len(picks) else None
   def info():
    app=selected()
    return theme.LoadingScreens.intro_for(opts,app) if app else None
   def refresh(_=None):
    selected_path=selected()
    spec=info()
    display_path.set(('Random from: '+spec['folder'] if 'folder' in spec else pathlib.Path(spec['path']).name)
                     if spec else ('No intro assigned' if selected_path else 'Add a Console startup app or alternative first.'))
    sound.set(bool(spec and spec.get('sound')))
    for item in (choose,random_folder):item.configure(state='normal' if selected_path else 'disabled')
    for item in (audio,remove,preview_button):
     item.configure(state='normal' if spec else 'disabled')
   def write_intro(value):
    app=selected()
    if not app:return
    profiles=dict(opts['intros'])
    key=theme.LoadingScreens.key(app)
    if value:profiles[key]=value
    else:profiles.pop(key,None)
    save({**opts,'intros':profiles})
    refresh()
   def choose_file():
    file=filedialog.askopenfilename(parent=win,title='Choose an intro video',filetypes=[('MP4 video','*.mp4')])
    if not file:return
    try:path=theme.LoadingScreens.intro_file(file)
    except (OSError,ValueError) as ex:
     messagebox.showerror('Console intro videos',str(ex),parent=win);return
    write_intro({'path':str(path),'sound':bool(info() and info().get('sound'))})
   def choose_folder():
    folder=filedialog.askdirectory(parent=win,title='Choose a folder of intro videos',mustexist=True)
    if not folder:return
    try:path=theme.LoadingScreens.intro_folder(folder)
    except (OSError,ValueError) as ex:
     messagebox.showerror('Console intro videos',str(ex),parent=win);return
    write_intro({'folder':str(path),'sound':bool(info() and info().get('sound'))})
   def preview_intro():
    opts_now=info()
    app=selected()
    bounds=displays.loading_screen_bounds()
    if not opts_now or not app or not bounds:return
    logo,accent,background,background_image=theme.LoadingScreens.for_app(opts,app,HERE)
    cover=theme.console_cover(win,bounds,logo,preview=True,preview_ms=12000,
                              accent=accent,background=background,background_image=background_image,blank_for_intro=True)
    cover.grab_set()
    def signal(event):
     if event in ('finished','unavailable'):
      cover.after(1200,cover.destroy)
    try:
     intro=theme.ConsoleIntro(cover,bounds,opts_now,signal)
     intro.popup.bind('<Escape>',lambda _:cover.destroy())
     intro.popup.bind('<Button-1>',lambda _:cover.destroy())
    except (OSError,ValueError,tk.TclError):
     cover._show_loading_fallback()
     cover.after(1200,cover.destroy)
   theme.label(child,textvariable=display_path,muted=True,wraplength=330,anchor='w').pack(fill='x',pady=(2,5))
   row=tk.Frame(child,bg=theme.BG);row.pack(fill='x',pady=(0,6))
   choose=theme.button(row,'Choose MP4...',choose_file)
   random_folder=theme.button(row,'Random from folder...',choose_folder)
   theme.tooltip(random_folder,'Shuffle the MP4s in this folder, playing each once before repeating. Subfolders are not included.')
   for item in (choose,random_folder):item.pack(side='left',fill='x',expand=True,padx=(0,3))
   actions=tk.Frame(child,bg=theme.BG);actions.pack(fill='x',pady=(0,6))
   preview_button=theme.button(actions,'Preview',preview_intro)
   remove=theme.button(actions,'Remove',lambda:write_intro(None))
   for item in (preview_button,remove):item.pack(side='left',fill='x',expand=True,padx=(0,3))
   audio=theme.checkbox(child,'Play intro audio',sound)
   def toggle_audio():
    spec=info()
    if spec:write_intro({**spec,'sound':sound.get()})
   audio.configure(command=toggle_audio)
   audio.pack(fill='x',pady=(0,7))
   theme.label(child,'A 3–5 second H.264 MP4 works best. No stretching and no extra wait for the video to finish.',
               muted=True,wraplength=328,anchor='w',justify='left').pack(fill='x')
   pick.bind('<<ComboboxSelected>>',refresh)
   refresh()
   return theme.open_dialog(child,width=352)
  row_button(launchers,'Console intro videos...',edit_intros,
             'Choose an optional full-screen MP4 per Console launcher. Its loading screen stays available.')
  enabled_vr=tk.BooleanVar(dialog,value=vr_enabled)
  vr_options=theme.button(devices,'VR startup apps...',lambda:open_child(lambda:mode_apps.show_vr_settings(dialog)),anchor='w')
  theme.tooltip(vr_options,'Choose what Prepare VR starts and which app regains focus after VR ends.')
  def show_vr_options():
   if enabled_vr.get():vr_options.pack(fill='x',pady=(2,5))
   else:vr_options.pack_forget()
  def set_vr_enabled():
   nonlocal vr_enabled
   try:
    if enabled_vr.get() and not mode_apps.configure_vr(dialog):
     enabled_vr.set(False);return
    mode_apps.enable_vr(enabled_vr.get())
   except OSError as ex:
    enabled_vr.set(vr_enabled)
    theme.notice(dialog,'VR tools','Could not save this setting: '+str(ex),False)
    return
   vr_enabled=enabled_vr.get()
   show_vr_options()
   refresh_extra_controls(current_mode())
   fit_menu()
  vr_toggle=theme.checkbox(devices,'Enable VR tools',enabled_vr)
  vr_toggle.configure(command=set_vr_enabled)
  vr_toggle.pack(fill='x',pady=(0,4))
  theme.tooltip(vr_toggle,'Show Prepare VR and VR Readiness Check in all four modes. Nothing starts automatically.')
  show_vr_options()
  transition=theme.capture_settings_transition(panel)
  panel.pack_forget()
  dialog.pack(fill='both',expand=True)
  if win.winfo_viewable():
   win.grab_set()
   stack.back.focus_set()
  theme.open_dialog(dialog)
  if transition:transition.animate()
  return dialog

 settings_button=theme.button(header,'\u2699',edit_settings,font=('Segoe UI Symbol',12),padx=8,pady=1,plain=True)
 initial_header_height=max(heading.winfo_reqheight(),settings_button.winfo_reqheight())
 gear_side=max(16,initial_header_height-2*int(settings_button.cget('highlightthickness'))-3)
 theme.settings_gear(settings_button,gear_side)
 theme.tooltip(settings_button,'Settings')
 def open_settings_key(_):
  if settings_host is not None:settings_host.destroy()
  elif not win.grab_current():settings_button.invoke()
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
 audio_controls=control_section('Audio output','audio',device_stack)
 audio_controls.pack(fill='x')
 audio_caption=tk.StringVar(value='Choose output')
 audio_name='Choose output'
 audio_selected=tk.StringVar()
 audio_dropdown=tk.Menubutton(audio_controls,textvariable=audio_caption,indicatoron=True,anchor='w',
                              bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,
                              disabledforeground=muted,relief='flat',bd=0,highlightthickness=1,
                              highlightbackground=border,highlightcolor=selected,padx=7,pady=4,
                              font=(theme.FACE,10),takefocus=True,width=1,cursor='hand2')
 theme.rounded(audio_dropdown)
 theme.tooltip(audio_dropdown,'Choose the Windows audio output. The menu shows full device names.')
 audio_dropdown.pack(fill='x');buttons.append(audio_dropdown)
 audio_menu=tk.Menu(audio_dropdown,tearoff=False)
 audio_dropdown.configure(menu=audio_menu)

 def fit_audio_label(_=None):
  width=audio_dropdown.winfo_width()
  if width<=1:width=(theme.WIDTH-36)//2
  budget=max(12,width-35)  # Leave room for the native dropdown button.
  font=audio_dropdown.cget('font')
  def fits(text):return win.tk.call('font','measure',font,text)<=budget
  caption=audio_name
  if not fits(caption):
   lo,hi=0,len(audio_name)
   while lo<hi:
    i=(lo+hi+1)//2
    if fits(audio_name[:i]+'…'):lo=i
    else:hi=i-1
   caption=audio_name[:lo].rstrip()+'…'
  if audio_caption.get()!=caption:audio_caption.set(caption)
 audio_dropdown.bind('<Configure>',fit_audio_label,add='+')

 def refresh_audio_dropdown(snapshot=None):
  nonlocal audio_name
  if snapshot is not None:endpoints,roles=snapshot
  else:
   try:endpoints,roles=audio.inspect()
   except (OSError,RuntimeError):endpoints,roles={},[None,None,None]
  current=roles[1]
  name=endpoints.get(current,'Choose output' if endpoints else 'No playback devices')
  audio_name=name
  fit_audio_label()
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

 pad_controls=control_section('Gamepads','gamepad',device_stack)
 pad_controls.pack(fill='x')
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
  visible=win.winfo_viewable()
  if visible and not busy and not win.grab_current():refresh_builtin_gamepad()
  win.after(1000 if visible else 1800,watch_gamepads)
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
  checked=enabled is True
  text=' Ally built-in gamepad' if enabled is not None else ' Ally gamepad unavailable'
  state='disabled' if enabled is None or busy else 'normal'
  if builtin_checked.get()!=checked:builtin_checked.set(checked)
  if builtin_button.cget('text')!=text or str(builtin_button.cget('state'))!=state:
   builtin_button.configure(text=text,state=state)

 extras=tk.Frame(shell,bg=bg);extras.pack(fill='x')
 for i in range(2):extras.columnconfigure(i,weight=1,uniform='extra')
 def extra(title,row,col,command):
  b=theme.button(extras,title,command,anchor='w')
  b.grid(row=row,column=col,sticky='ew',padx=(0,3) if col==0 else (3,0),pady=(0,1));buttons.append(b);return b
 ready_button=extra('Console Readiness Check',0,1,lambda:setmode('Ready'))
 undo_button=extra('Undo last switch',0,0,lambda:setmode('Undo'))
 def toggle_vr():
  if busy or vr_session.unloading:return
  if vr_session.active:
   if vr_session.request_unload():
    status.set('Closing VR startup apps...')
    refresh_vr_button()
   return
  setmode('VR')

 vr_button=extra('Prepare VR',1,0,toggle_vr)

 def refresh_vr_button():
  text='Unloading VR...' if vr_session.unloading else ('Unload VR' if vr_session.active else 'Prepare VR')
  state='disabled' if busy or vr_session.unloading else 'normal'
  if vr_button.cget('text')!=text or str(vr_button.cget('state'))!=state:
   vr_button.configure(text=text,state=state)
 vr_check=extra('VR Readiness Check',1,1,lambda:setmode('VRCheck'))
 for w in (vr_button,vr_check):w.grid_remove()
 theme.tooltip(vr_button,'Start your configured VR apps, or close the ones this session opened.')
 undo_button.configure(state='normal' if UNDO.is_file() else 'disabled')
 auto_mode,approved,routes=load_auto()

 def refresh_extra_controls(mode,active=None,duplicated=False,timing_snapshot=None):
  if vr_enabled and (mode is None or mode in VR_MODES):
   vr_check.grid();vr_check.configure(state='disabled' if busy else 'normal')
  else:vr_check.grid_remove()
  if vr_session.active or (vr_enabled and (mode is None or mode in VR_MODES)):
   vr_button.grid()
  else:vr_button.grid_remove()
  refresh_vr_button()
  if active is None:
   try:
    paths,_=displays.query()
    active=displays.devices(paths)
    duplicated=displays.pair_is_duplicated(paths)
   except (OSError,RuntimeError):active={}
  panel_on=any(displays.is_panel(x) for x in active.values())
  ext_on=any(not displays.is_panel(x) for x in active.values())
  desk_ready=panel_on and ext_on
  show_timing=bool(active) and (mode is None or mode in MODES)
  label_timing='Resolution & refresh rate'
  if timing_snapshot is not None:show_timing,label_timing=timing_snapshot
  elif show_timing and not selftest:
   try:
    targets=displays.timing_targets(mode)
    show_timing=bool(targets)
    if len(targets)==1:
     timing=displays.enum_mode(targets[0][1],0xffffffff)
     if timing:label_timing=format_timing(timing)+'  ...'
   except (OSError,RuntimeError):show_timing=False
  show_projection=mode in PROJECTION_MODES and bool(displays.console_pair(active))
  show_save=mode in (None,'PC','Console')
  show_panel=ext_on and mode in ('PC','TV','Console')
  show_panel=show_panel and not (mode=='Console' and duplicated)
  for widget in (save,panel_button,resolution,projection_button,projection_row):widget.pack_forget()
  display_actions.pack_forget()
  def pair(row,first,second):
   row.pack(fill='x',pady=(1,0) if row is display_actions and (show_timing or show_projection) else 0)
   widgets=[w for w in (first,second) if w is not None]
   for i,widget in enumerate(widgets):
    widget.pack(side='left',fill='both',expand=True,padx=(0,6) if i==0 and len(widgets)==2 else 0)
  if show_timing or show_projection:
   if show_timing:resolution.configure(text=label_timing,state='normal',pady=4,padx=7)
   if show_projection:
    projection_button.configure(text='Extend displays' if duplicated else 'Duplicate displays',state='normal',pady=4)
   pair(projection_row,resolution if show_timing else None,projection_button if show_projection else None)
  if show_panel:
   locked=mode=='TV' and duplicated
   panel_button.configure(text='Ally screen on (duplicated)' if locked else ('Turn Ally screen off' if panel_on else 'Turn Ally screen on'),state='disabled' if locked else 'normal',padx=7,pady=4)
  if show_save:
   console=mode=='Console'
   enabled=(bool(displays.console_pair(active)) and not duplicated) if console else desk_ready
   save.configure(text='Save Console layout' if console else 'Save layout for PC Mode',
                  command=lambda:setmode('CaptureConsole' if console else 'Capture'),
                  state='normal' if enabled else 'disabled',padx=7,pady=4)
  if show_panel or show_save:pair(display_actions,panel_button if show_panel else None,save if show_save else None)
  if show_save or show_panel or show_timing or show_projection:
   if not controls.winfo_manager():controls.pack(fill='x',before=audio_controls)
  else:
   controls.pack_forget()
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

 def balance_section_spacing(slack):
  slots=(device_stack,audio_controls,pad_controls,extras) if controls.winfo_manager() else (device_stack,pad_controls,extras)
  all_slots=(device_stack,audio_controls,pad_controls,extras)
  used=sum(getattr(w,'_section_gap',0) for w in all_slots)
  # Leave four pixels above the footer and share the rest evenly.
  gap,extra=divmod(max(0,used+slack-4),len(slots))
  changed=False
  for widget in all_slots:
   value=gap+(slots.index(widget)<extra) if widget in slots else 0
   if getattr(widget,'_section_gap',0)!=value:
    widget.pack_configure(pady=(value,0))
    widget._section_gap=value
    changed=True
  return changed

 def preferred_menu_height():
  # Keep the same client height across modes; the sections are what flex.
  return 550

 def fit_menu():
  if settings_host is not None:
   settings_host._settings_stack.fit()
   return
  # Read requested content height, not the live dimensions Windows may
  # temporarily report while moving between different monitor scale settings.
  if win.state()=='zoomed':win.state('normal')
  nonlocal applying_panel_fit,panel_target_height
  if applying_panel_fit:return
  applying_panel_fit=True
  try:
   layout_footer()
   win.update_idletasks()
   limit=theme.panel_height(win,9999)
   height=min(limit,preferred_menu_height())
   panel_target_height=height
   win.geometry(f'{theme.WIDTH}x{height}')
   win.update_idletasks()
   # A native resize may still be in flight. Use the requested client
   # rectangle and measured chrome; reconcile any overflow on Configure.
   aperture=height-header.winfo_reqheight()-footer.winfo_reqheight()-2*int(panel.cget('pady'))-footer_gap
   balance_section_spacing(aperture-shell.winfo_reqheight())
   win.update_idletasks()
  finally:applying_panel_fit=False
  scroll_metrics()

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
 mode=None
 paint_selection(mode)
 device_stack.pack(fill='x',before=extras)
 footer.columnconfigure(0,weight=1)
 tk.Frame(footer,bg=border,height=1).grid(row=0,column=0,columnspan=3,sticky='ew',pady=(0,2))
 def start_update():
  if busy or win.grab_current():return
  open_updater(win,ROOT,quit_menu,preferences.get('beta_updates') is True,on_check=badge.record_manual)
 update_button=theme.button(footer,'Update',start_update if updater.configured() else None,
                            state='normal' if updater.configured() else 'disabled',
                            font=(theme.FACE,9),padx=7,pady=3,
                            cursor='hand2' if updater.configured() else 'arrow',takefocus=updater.configured())
 update_button.grid(row=1,column=2,sticky='e')
 from companion_update_ui import BadgeMonitor,open_updater
 def paint_update_badge(available):
  update_button.configure(text='\u25cf Update available' if available else 'Update',
                           highlightbackground=theme.RED if available else theme.EDGE)
  schedule_footer_layout()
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
 project_link.grid(row=1,column=1,sticky='e',padx=(3,4))
 footer_layout=None
 footer_job=None
 def layout_footer():
  nonlocal footer_layout
  width=footer.winfo_width()
  if width<=1:width=max(win.winfo_width(),theme.WIDTH)-2*int(panel.cget('padx'))
  # Measure the real font and button widths, including a wider update badge.
  # Move longer messages onto a full-width row rather than squeezing them.
  width=max(1,width)
  inline_width=width-project_link.winfo_reqwidth()-update_button.winfo_reqwidth()-14
  message=status.get()
  text_width=win.tk.call('font','measure',label.cget('font'),message)
  full='\n' in message or text_width>inline_width
  wrap=max(1,width-6 if full else inline_width)
  key=(full,wrap,message)
  if footer_layout==key:return False
  footer_layout=key
  label.configure(wraplength=wrap)
  label.grid(row=2 if full else 1,column=0,columnspan=3 if full else 1,
             sticky='ew',padx=(0,0 if full else 5),pady=(2 if full else 0,0))
  return True
 def refresh_footer_layout():
  nonlocal footer_job
  footer_job=None
  changed=layout_footer()
  if changed and settings_host is None:fit_menu()
 def schedule_footer_layout(*_):
  nonlocal footer_job
  if footer_job is None:footer_job=win.after_idle(refresh_footer_layout)
 status.trace_add('write',schedule_footer_layout)
 footer.bind('<Configure>',schedule_footer_layout)
 refresh_extra_controls(mode,{})
 win.update_idletasks()
 fit_menu()
 win.protocol('WM_DELETE_WINDOW',close_menu)
 def escape_panel(event):
  if settings_host is not None:return settings_host._settings_stack.escape(event)
  if close_console_drawer(return_focus=True):return 'break'
  close_menu()
 win.bind('<Escape>',escape_panel)
 win.update_idletasks()
 # Configure the native window before the first visible frame. The
 # independent in-window settings and launcher-cover fades are unchanged.
 theme.disable_window_animation(win)
 theme.dark_titlebar(win)
 if selftest:
  assert win.title()=='Ally Companion Beta' and heading.cget('text').strip()=='Mode'
  assert list(tiles)==list(MODES) and len(buttons)==16 and all(icons.values()) and heading.cget('image')
  fake={'panel':{'tech':11,'name':'Panel'},'tv':{'tech':5,'name':'TV'}}
  for test_mode,wanted in [(None,(save,resolution)),('Handheld',(resolution,)),('PC',(save,panel_button,resolution)),('TV',(panel_button,resolution)),('Console',(save,panel_button,resolution))]:
   refresh_extra_controls(test_mode,fake)
   assert tuple(widget for widget in (save,panel_button,resolution) if widget.winfo_manager()=='pack')==wanted
  assert save.cget('text')=='Save Console layout' and save.cget('state')=='normal'
  refresh_extra_controls('Console',fake,duplicated=True)
  assert save.cget('state')=='disabled'
  from unittest.mock import patch
  with patch.object(type(PROFILE),'exists',return_value=True):
   refresh_extra_controls(None,fake)
   assert save.winfo_manager()=='pack' and save.cget('state')=='normal'
   assert not panel_button.winfo_manager() and not projection_button.winfo_manager()
   refresh_extra_controls(None,{'panel':fake['panel']})
   assert save.winfo_manager()=='pack' and save.cget('state')=='disabled'
   assert resolution.winfo_manager()=='pack'
  saved_vr=vr_enabled
  assert not saved_vr or mode_apps.vr_enabled()
  for requested_vr in (False,True):
   vr_enabled=requested_vr
   for test_mode in (None,*MODES):
    refresh_extra_controls(test_mode,fake)
    assert all((w.winfo_manager()=='grid')==requested_vr for w in (vr_button,vr_check))
  vr_session.active=True
  refresh_extra_controls('Console',fake)
  assert vr_button.winfo_manager()=='grid' and vr_button.cget('text')=='Unload VR'
  vr_button.invoke()
  assert vr_session.unloading and vr_button.cget('text')=='Unloading VR...' and vr_button.cget('state')=='disabled'
  vr_session.active=False
  vr_session._stop.clear()
  vr_enabled=saved_vr
  refresh_extra_controls('Console',fake,duplicated=True)
  assert vr_button.cget('text')=='Prepare VR' 
  assert projection_button.winfo_manager()=='pack' and projection_button.cget('text')=='Extend displays'
  assert resolution.winfo_manager()=='pack' and not panel_button.winfo_manager()
  refresh_extra_controls('Console',fake)
  assert projection_button.winfo_manager()=='pack' and projection_button.cget('text')=='Duplicate displays'
  refresh_extra_controls('TV',fake,duplicated=True)
  assert projection_button.cget('text')=='Extend displays' and panel_button.cget('state')=='disabled'
  refresh_extra_controls('TV',fake)
  assert projection_button.winfo_manager()=='pack' and projection_button.cget('text')=='Duplicate displays'
  assert panel_button.cget('state')=='normal' and not save.winfo_manager()
  assert settings_button.pack_info()['side']=='right'
  assert undo_button.grid_info()['column']==0 and ready_button.grid_info()['column']==1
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
   assert win.winfo_width()==theme.WIDTH and win.winfo_height()==theme.panel_height(win,preferred_menu_height()),win.geometry()
  finally:
   win.withdraw()
   cancel_reflow()
  if mode_apps.console_alternate_paths():
   assert console_arrow.master is tiles['Console']
   assert console_arrow.winfo_manager()=='place' and int(console_arrow.place_info()['width'])==48
  paint_selection('Console')
  assert tiles['Console'].outline.itemcget(tiles['Console'].shape,'outline')==selected
  assert theme.ModeTile.path(170,50)[:4]==(16,1,153,1)
  assert settings_button.cget('bg')==settings_button.cget('activebackground')==theme.BG
  # Simulate a short, high-scaling work area without changing any Windows displays.
  from unittest.mock import patch as size_patch
  was_hidden=not win.winfo_viewable()
  if was_hidden:win.deiconify();win.update()
  with size_patch.object(displays,'menu_client_height',return_value=360):
   fit_menu();win.update();scroll_metrics();win.update()
   assert win.winfo_height()==360,win.geometry()
   from tempfile import TemporaryDirectory
   with TemporaryDirectory() as tmp:
    fake_launchers=[type(ROOT)(tmp)/f'Launcher{i+1}.exe' for i in range(4)]
    for path in fake_launchers:path.touch()
    with size_patch.object(mode_apps,'console_alternate_paths',return_value=fake_launchers):
     refresh_console_arrow();win.update()
     assert console_arrow.winfo_width()>=48 and console_arrow.winfo_height()>=40
     layout=(win.geometry(),shell.winfo_reqheight(),audio_controls.winfo_rooty(),footer.winfo_rooty())
     console_arrow.invoke();win.update()
     pane=console_drawer
     assert pane is not None and pane.winfo_toplevel()==win and pane.winfo_manager()=='place'
     assert win.grab_current() is pane
     assert (win.geometry(),shell.winfo_reqheight(),audio_controls.winfo_rooty(),footer.winfo_rooty())==layout
     assert pane.winfo_rooty()>=win.winfo_rooty()
     assert pane.winfo_rooty()+pane.winfo_height()<=win.winfo_rooty()+win.winfo_height()
     row=next(w for w in pane.winfo_children() if any(isinstance(c,tk.Button) and c.cget('text')=='Launcher1 this time' for c in w.winfo_children()))
     play=next(c for c in row.winfo_children() if isinstance(c,tk.Button))
     assert play.winfo_height()>=44
     next_button=next(c for r in pane.winfo_children() for c in r.winfo_children()
                      if isinstance(c,tk.Button) and c.cget('text')=='Next')
     next_button.invoke();win.update()
     assert (win.geometry(),shell.winfo_reqheight(),audio_controls.winfo_rooty(),footer.winfo_rooty())==layout
     escape_panel(None);win.update()
     assert console_drawer is None and not pane.winfo_exists() and win.grab_current() is None
     console_arrow.invoke();win.update()
     console_drawer.event_generate('<ButtonPress-1>',rootx=win.winfo_rootx(),rooty=win.winfo_rooty())
     win.update()
     assert console_drawer is None
    refresh_console_arrow()
    with size_patch.object(mode_apps,'tv_alternate_paths',return_value=fake_launchers), \
         size_patch.object(mode_apps,'console_alternate_paths',return_value=[]):
     refresh_console_arrow();refresh_console_arrow('TV');win.update()
     tv_arrow=launch_arrows['TV']
     assert tv_arrow.master is tiles['TV'] and tv_arrow.winfo_width()>=48
     assert not console_arrow.winfo_manager()
     stable=win.geometry()
     tv_arrow.invoke();win.update()
     assert console_drawer._launch_arrow is tv_arrow and win.geometry()==stable
     close_console_drawer(return_focus=True);win.update()
     assert console_drawer is None and win.grab_current() is None
    refresh_console_arrow();refresh_console_arrow('TV')
   body.yview_moveto(0);win.update_idletasks()
   assert scroll.winfo_manager()=='pack' and body.yview()[1]<1,(scroll.winfo_manager(),body.yview(),shell.winfo_reqheight(),body.winfo_height(),body.cget('scrollregion'))
   assert update_button.winfo_ismapped()
   assert update_button.winfo_rooty()+update_button.winfo_height()<=win.winfo_rooty()+win.winfo_height()
   previous_status=status.get()
   for available in (False,True):
    paint_update_badge(available)
    status.set('Built-in gamepad off. Open your game after switching.')
    win.update()
    assert int(label.grid_info()['columnspan'])==3
    for widget in (label,project_link,update_button):
     assert widget.winfo_ismapped()
     assert widget.winfo_height()>=widget.winfo_reqheight()
     assert widget.winfo_rooty()+widget.winfo_height()<=win.winfo_rooty()+win.winfo_height()
   status.set('Ready.');paint_update_badge(False);win.update()
   assert int(label.grid_info()['columnspan'])==1
   status.set(previous_status);win.update()
   body.yview_moveto(1);win.update_idletasks()
   assert body.yview()[1]>=0.99
  vr_before=vr_enabled
  status_before=status.get()
  native_client_height=displays.menu_client_height
  with size_patch.object(displays,'menu_client_height',return_value=460), \
       size_patch.object(built_in_pad,'supported_model',return_value=True), \
       size_patch.object(built_in_pad,'enabled',return_value=True):
   refresh_builtin_gamepad()
   vr_enabled=True
   status.set('Built-in gamepad off. Open your game after switching.')
   paint_update_badge(True)
   for name in (None,*MODES):
    refresh_extra_controls(name,fake)
    fit_menu();win.update();scroll_metrics();win.update()
    assert win.winfo_height()<=460,(name,win.geometry())
    assert controls.winfo_rootx()==audio_controls.winfo_rootx()==pad_controls.winfo_rootx(),name
    assert controls.winfo_width()==audio_controls.winfo_width()==pad_controls.winfo_width(),name
    assert controls.winfo_rooty()<audio_controls.winfo_rooty()<pad_controls.winfo_rooty(),name
    assert builtin_button.winfo_ismapped() and vr_check.winfo_ismapped(),name
    assert update_button.winfo_rooty()+update_button.winfo_height()<=win.winfo_rooty()+win.winfo_height(),name
    if body.yview()[1]<1:
     assert scroll.winfo_manager()
     body.yview_moveto(1);win.update()
     assert vr_check.winfo_rooty()+vr_check.winfo_height()<=footer.winfo_rooty(),name
     body.yview_moveto(0);win.update()
    assert all(b.winfo_height()>=40 for b in buttons[:4]),name
    if name=='PC':assert save.winfo_ismapped() and panel_button.winfo_ismapped()
    print((name or 'No mode')+' main panel: '+str(win.winfo_height())+' px, content wants '+str(preferred_menu_height())+' px, with VR and update badge')
   # Keep the wrapped status visible without changing the main window height.
   with size_patch.object(displays,'menu_client_height',return_value=720):
    for name in (None,*MODES):
     refresh_extra_controls(name,fake)
     status.set('The desktop display and audio layout are ready. This longer status wraps onto its own footer rows while all main controls remain visible.')
     fit_menu();win.update();scroll_metrics();win.update()
     assert body.yview()==(0.,1.) and not scroll.winfo_manager(),(name,body.yview(),win.geometry())
     assert body.winfo_height()>=shell.winfo_reqheight()
   anchor=displays.menu_left_anchor()
   if anchor:
    win.positionfrom('user');win.geometry(f'+{anchor[0]}+{anchor[1]}');win.update()
   with size_patch.object(displays,'menu_client_height',new=native_client_height):
    actual_cap=theme.panel_height(win,9999)
   print('Actual main-panel monitor client limit:',actual_cap)
   for cap in {550, actual_cap}:
    with size_patch.object(displays,'menu_client_height',return_value=cap):
     for name in (None,*MODES):
      refresh_extra_controls(name,fake)
      status.set('Ally screen is on. Your current layout and audio settings are ready to use.')
      fit_menu();win.update();scroll_metrics();win.update()
      assert body.yview()==(0.,1.) and not scroll.winfo_manager(),(cap,name,body.yview(),win.geometry(),preferred_menu_height())
      gaps=[w._section_gap for w in (device_stack,audio_controls,pad_controls,extras)]
      assert min(gaps)>0 and max(gaps)-min(gaps)<=1,(name,gaps)
      assert win.winfo_height()==min(cap,550),(cap,name,win.geometry())
      assert body.winfo_height()-shell.winfo_reqheight()==4,(cap,name,gaps)
      before=sum(gaps)
      # Simulate late growth (e.g., a taller native footer) without fit_menu().
      divider=next(w for w in footer.winfo_children() if isinstance(w,tk.Frame))
      divider.configure(height=11)
      win.update();scroll_metrics();win.update()
      assert body.yview()==(0.,1.) and not scroll.winfo_manager(),(cap,name,body.yview())
      assert sum(w._section_gap for w in (device_stack,audio_controls,pad_controls,extras))<before
      divider.configure(height=1)
   # Recreate the screenshot: PC, VR controls enabled, short status, no badge.
   with size_patch.object(displays,'menu_client_height',return_value=actual_cap):
    refresh_extra_controls('PC',fake)
    status.set('PC Mode active.');paint_update_badge(False)
    fit_menu();win.update();scroll_metrics();win.update()
    assert body.winfo_height()-shell.winfo_reqheight()==4 and not scroll.winfo_manager()
    print('PC section gaps:',[w._section_gap for w in (device_stack,audio_controls,pad_controls,extras)])
   refresh_audio_dropdown(({'a':'A deliberately long device name for testing an HDMI receiver with several inputs, adapters, ports, audio modes, and outputs'},['a']*3))
   assert audio_caption.get().endswith('…') and audio_menu.entrycget(0,'label').endswith('outputs')
  vr_enabled=vr_before
  status.set(status_before);paint_update_badge(False)
  refresh_extra_controls('Handheld',fake)
  with size_patch.object(displays,'menu_client_height',return_value=1200):
   fit_menu();win.update();scroll_metrics();win.update()
   assert win.winfo_height()==preferred_menu_height()
   assert not scroll.winfo_manager() and body.yview()[0]==0
  if was_hidden:win.withdraw();win.update_idletasks()
  assert settings_button.cget('highlightbackground')==theme.BG
  assert not settings_button.bind('<Configure>')
  assert update_button.bind('<Configure>') and audio_dropdown.bind('<Configure>')
  assert all(v.outline.itemcget(v.shape,'outline')==border for n,v in tiles.items() if n!='Console')
  paint_selection(None)
  assert all(v.outline.itemcget(v.shape,'outline')==border for v in tiles.values())
  assert all(b.cget('compound')=='center' for b in buttons[:4])
  for name,frame in tiles.items():
   photo=frame._face_image
   x=photo.width()-3
   assert sum(photo.get(x,3))>sum(photo.get(x,photo.height()-3)),name
   assert frame._face_button.cget('text').strip()==name
  frame=tiles['PC']; before=frame._face_image.get(1,1)
  frame._change_face('pressed')
  assert sum(frame._face_image.get(1,1))<sum(before)
  frame._change_face('normal')
  saved_section=preferences.get('settings_section')
  preferences['settings_section']=['invalid section']
  nav=edit_settings()
  assert nav._settings_stack.section=='General'
  nav._settings_stack.select('Launchers')
  assert optional_json(PREFERENCES)['settings_section']=='Launchers'
  nested=nav._settings_stack.page('Test editor')
  nav._settings_stack.push(nested,330)
  assert nav._settings_stack.pages and optional_json(PREFERENCES)['settings_section']=='Launchers'
  nav.destroy()
  nav=edit_settings()
  assert nav._settings_stack.section=='Launchers' and not nav._settings_stack.pages
  nav.destroy()
  if saved_section is None:preferences.pop('settings_section',None)
  else:preferences['settings_section']=saved_section
  write_json(PREFERENCES,preferences)
  for title,open_test in (('Companion settings',edit_settings),('Display auto-switch',edit_auto),('Optional app launch',lambda:show_settings(win,MODES)),
                          ('Console Readiness Check',lambda:theme.readiness_notice(win,'Connect a TV or monitor.',[('Display','missing','Not detected')]))):
   dialog=open_test();dialog.update_idletasks()
   assert dialog.title()==title and dialog.cget('bg')==theme.BG
   if title=='Companion settings':
    assert not any(isinstance(c,tk.Button) and c.cget('text') in ('Save','Done') for c in dialog.winfo_children())
    stack=dialog._settings_stack
    def descendants(parent):
     for c in parent.winfo_children():
      yield c
      yield from descendants(c)
    checks=[c for c in descendants(stack.body) if isinstance(c,tk.Checkbutton)]
    if test_settings:
     checks[0].invoke()
     assert optional_json(PREFERENCES)['theme']==theme.SCHEME
     checks[0].invoke()
     assert optional_json(PREFERENCES)['theme']==theme.SCHEME
    expected=['Use dark appearance','Show tooltips','Show Windows tray icon','Start with Windows']
    if updater.configured():expected.append('Include beta updates')
    expected.extend(['Auto-mode switch (ex: KVM switch)','Enable VR tools'])
    assert [c.cget('text').strip() for c in checks]==expected
    if title=='Companion settings':
     before=mode_apps.vr_enabled()
     with patch.object(mode_apps,'choose_vr_setup',return_value=list(mode_apps.VR_DEFAULTS)):
      checks[-1].invoke()
     assert mode_apps.vr_enabled()!=before
     assert any(isinstance(c,tk.Button) and c.cget('text')=='VR startup apps...' and bool(c.winfo_manager())== (not before) for c in descendants(stack.groups['Devices']))
     checks[-1].invoke()
     assert mode_apps.vr_enabled()==before
    assert all(c.cget('image') and c.cget('selectimage') for c in checks)
    for checkbox in checks:
     if checkbox.cget('text').strip() in ('Include beta updates','Auto-mode switch (ex: KVM switch)'):
      assert checkbox.bind('<Enter>') and checkbox.bind('<Leave>')
    if test_settings and checks[3].cget('state')=='normal':
     startup_control,tray_control=checks[3],checks[2]
     startup_var,tray_var=(c.cget('variable') for c in (startup_control,tray_control))
     if int(dialog.getvar(startup_var)):startup_control.invoke()
     if int(dialog.getvar(tray_var)):tray_control.invoke()
     startup_control.invoke()
     assert int(dialog.getvar(tray_var))==1
     tray_control.invoke()
     assert int(dialog.getvar(startup_var))==0
    widgets=[c for c in descendants(stack.body) if isinstance(c,tk.Button)]
    arrow_settings=next(c for c in widgets if c.cget('text')=='Console arrow (alt. launcher setups)')
    tooltip_toggle=checks[1]
    assert arrow_settings.bind('<Enter>') and arrow_settings.bind('<FocusIn>')
    tooltip_original=win._companion_tooltips_enabled
    if not tooltip_original:tooltip_toggle.invoke()
    was_visible=win.winfo_viewable()
    if not was_visible:win.deiconify()
    stack.select('Launchers');win.update()
    def wait_for_tip():
     done=tk.BooleanVar(win)
     win.after(650,lambda:done.set(True))
     win.wait_variable(done)
    arrow_settings.event_generate('<Enter>')
    wait_for_tip()
    assert any(isinstance(w,tk.Toplevel) for w in arrow_settings.winfo_children())
    tooltip_toggle.invoke()
    assert optional_json(PREFERENCES)['tooltips'] is False
    assert not any(isinstance(w,tk.Toplevel) for w in arrow_settings.winfo_children())
    arrow_settings.event_generate('<Enter>')
    wait_for_tip()
    assert not any(isinstance(w,tk.Toplevel) for w in arrow_settings.winfo_children())
    if tooltip_original:tooltip_toggle.invoke()
    assert optional_json(PREFERENCES)['tooltips'] is tooltip_original
    stack.select('General');win.update()
    about=next(c for c in widgets if c.cget('text')=='About Ally Companion')
    with patch.object(displays,'menu_client_height',return_value=360):
     about.invoke();win.update()
     page=stack.pages[-1]
     assert page.title()=='About Ally Companion' and page.winfo_toplevel()==win
     assert all(int(c.cget('font').split()[-1])>=11 for c in page.winfo_children()
                if isinstance(c,tk.Label) and not c.cget('font').endswith('bold'))
     assert stack.scroll.winfo_manager()=='pack'
     stack.canvas.yview_moveto(1);win.update()
     assert stack.canvas.yview()[1]>=.99
     assert page.winfo_children()[-1].cget('text')=='View project on GitHub'
     page.destroy()
    if not was_visible:win.withdraw()
    assert any(c.cget('text')=='Startup apps...' for c in widgets)
    assert any(c.cget('text').startswith('Display auto-switch:') for c in widgets)
    for prefix,child_title in [('Startup apps','Optional app launch'),('Display auto-switch','Display auto-switch')]:
     next(c for c in widgets if c.cget('text').startswith(prefix)).invoke()
     child=stack.pages[-1]
     assert child.title()==child_title and dialog.grab_current() in (None,win)
     assert child.winfo_toplevel()==win
     assert not panel.winfo_manager()
     child.destroy()
     dialog.update_idletasks()
     if dialog.winfo_viewable():assert dialog.grab_current()==win
   if (test_settings or test_display_auto) and title=='Display auto-switch':
    tv=next(c for row in dialog.winfo_children() for c in row.winfo_children()
            if isinstance(c,tk.Button) and c.cget('text')=='TV Mode')
    tv.invoke()
    assert optional_json(AUTO)['mode']=='TV'
    from unittest.mock import patch
    test_display=dict(name='Sample HDTV',tech=5,connector=1,key='sample')
    remember={c.cget('text'):c for row in dialog.winfo_children() for c in row.winfo_children()
              if isinstance(c,tk.Button) and c.cget('text').startswith('Remember for ')}
    with patch.object(displays,'wired_candidates',return_value=[test_display]),patch(__name__+'.display_picker',return_value='sample'):
     remember['Remember for TV'].invoke()
     remember['Remember for Console'].invoke()
    assert optional_json(AUTO)['routes']=={'TV':{'sample':'Sample HDTV'},'Console':{'sample':'Sample HDTV'}}
    row=next(row for row in dialog.winfo_children() if any(isinstance(c,tk.Listbox) for c in row.winfo_children()))
    next(c for c in row.winfo_children() if isinstance(c,tk.Listbox)).selection_set(0)
    next(c for c in row.winfo_children() if isinstance(c,tk.Button) and c.cget('text')=='Forget').invoke()
    assert optional_json(AUTO)['routes']=={'TV':{},'Console':{'sample':'Sample HDTV'}}
    win.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
    assert not dialog.winfo_exists() and optional_json(AUTO)['mode']=='TV'
    continue
   assert int(dialog.geometry().split('x')[0])<=(465 if title=='Companion settings' else theme.WIDTH+16),dialog.geometry()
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
   assert audio_controls.master is pad_controls.master is device_stack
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
    assert buttons[i].cget('bg')==fill
    assert buttons[i].cget('activebackground')==hover
    assert buttons[i].cget('fg')==buttons[i].cget('activeforeground')==theme.FG
   assert footer.pack_info()['side']=='bottom' and update_button.winfo_manager()=='grid'
   assert label.master==footer and project_link.grid_info()['row']==update_button.grid_info()['row']==1
   assert [w.grid_info()['column'] for w in (label,project_link,update_button)]==[0,1,2]
   assert project_link.cget('text')=='Beta '+updater.VERSION and project_link in footer.grid_slaves()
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
   widgets=list(descendants(dialog._settings_stack.body))
   text_items=[child.cget('text') for child in widgets if 'text' in child.keys()]
   desk_check=next(c for c in widgets if isinstance(c,tk.Checkbutton) and c.cget('text').strip()=='Auto-mode switch (ex: KVM switch)')
   assert bool(int(dialog.getvar(desk_check.cget('variable'))))==(preferences.get('desk_auto',True) is True)
   labels=[c.cget('text') for c in widgets if 'text' in c.keys()]
   assert 'First-time setup...' in labels and 'Console arrow (alt. launcher setups)' in labels and not any('Standalone' in x for x in text_items)
   assert any(c.cget('text')==('G-Helper Users' if ghelper_detected() else 'Pairs best with G-Helper') for c in widgets if 'text' in c.keys())
   dialog.destroy()
   apps_dialog=show_settings(win,MODES);assert apps_dialog.cget('bg')==theme.BG;apps_dialog.destroy()
  assert all(native_handles),native_handles
  with patch.object(displays.u,'GetForegroundWindow',return_value=None), \
       patch('tkinter.Tk.focus_force') as focus:
   win.withdraw();win.update_idletasks()
   handle_menu_press(10);win.update_idletasks()
   assert win.winfo_viewable() and focus.call_count==1
   rect=wt.RECT()
   raw_hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
   get_rect=displays.u.GetWindowRect
   get_rect.argtypes=(wt.HWND,c.POINTER(wt.RECT))
   def bounds():
    assert get_rect(raw_hwnd,c.byref(rect))
    return rect.left,rect.top,rect.right,rect.bottom
   before=bounds()
   refresh_extra_controls('Console',fake,timing_snapshot=(True,'1080p  /  120 Hz'))
   status.set('Console Mode active.')
   fit_menu();win.update_idletasks()
   assert bounds()==before,(bounds(),before)
   hwnd=displays.u.GetParent(win.winfo_id()) or win.winfo_id()
   displays.u.GetForegroundWindow.return_value=hwnd
   handle_menu_press(10.1);win.update_idletasks()
   assert win.winfo_viewable() and focus.call_count==1
   displays.u.GetForegroundWindow.return_value=None
   handle_menu_press(11);win.update_idletasks()
   assert win.winfo_viewable() and focus.call_count==2
   displays.u.GetForegroundWindow.return_value=hwnd
   # Keep a resident session in the test so closing hides, rather than exits.
   old_tray=tray
   tray=object()
   try:
    handle_menu_press(12);win.update_idletasks()
    assert not win.winfo_viewable()
    handle_menu_press(12.1);win.update_idletasks()
    assert not win.winfo_viewable()
    win.geometry('+146+126');win.update_idletasks()
    displays.u.GetForegroundWindow.return_value=None
    draw=theme.flush_window_paint
    paints=[]
    def inspect_restore(window):
     paints.append((window.winfo_viewable(),float(window.attributes('-alpha')),window.cget('bg')))
     draw(window)
    with patch.object(theme,'flush_window_paint',side_effect=inspect_restore):
     handle_menu_press(13);win.update_idletasks()
     assert win.winfo_viewable() and float(win.attributes('-alpha'))==1.
     assert paints==[(True,0.,theme.BG)],paints
     close_menu();win.update_idletasks()
     assert not win.winfo_viewable()
     open_from_tray();win.update_idletasks()
     assert win.winfo_viewable() and float(win.attributes('-alpha'))==1.
     assert paints==[(True,0.,theme.BG)]*2,paints
    anchor=displays.menu_left_anchor()
    if anchor is not None:assert bounds()[:2]==anchor,(bounds(),anchor)
   finally:tray=old_tray
  print('Verified one-press opening, background raise, and intentional foreground toggle')
  win.destroy();print('Verified live Day/Dark repaint, compact tiles and tray settings');return
 if not start_hidden:
  handle_menu_press()
  # A tray shortcut may be started by a background app without permission
  # to take keyboard focus. Show the newly mapped panel above other windows
  # briefly in that case, without making it permanently always on top.
  win.update_idletasks()
  user32=displays.u
  hwnd=user32.GetParent(win.winfo_id()) or win.winfo_id()
  activate=mode_apps._bind(user32,'SetForegroundWindow',wt.BOOL,wt.HWND)
  if user32.GetForegroundWindow()!=hwnd and not activate(hwnd):
   win.attributes('-topmost',True)
   win.after(500,lambda:win.attributes('-topmost',False))
 if not start_hidden and not SETUP.is_file():win.after(250,lambda:setup.open_setup(win,SETUP,PROFILE) if not win.grab_current() else None)
 try:
  if preferences.get('tray') is True:set_tray(True)
 except Exception as ex:
  if start_hidden:win.destroy();return
  status.set('Tray icon unavailable: '+str(ex))
 def watch_vr_end():
  refresh_vr_button()
  try:message=vr_events.get_nowait()
  except queue.Empty:pass
  else:
   status.set(message);refresh_extra_controls(current_mode());fit_menu()
   if tray is None and not win.winfo_viewable() and not vr_session.active:
    quit_menu();return
  win.after(650,watch_vr_end)
 win.after(650,watch_vr_end)
 win.after(100,check)
 win.after(950,watch_tv)
 win.after(950,watch_desk)
 win.after(100,watch_gamepads)
 if toggle_poll is not None:
  def watch_toggle():
   if toggle_poll():handle_menu_press()
   if not getattr(win,'_app_closing',False):win.after(50,watch_toggle)
  win.after(50,watch_toggle)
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
 elif len(sys.argv)==2 and sys.argv[1]=='VerifyBundle':
  # Installer and updater health checks must never persist test settings.
  win=tk.Tk();win.withdraw()
  try:
   assert updater.configured() and updater.version(updater.VERSION)
   assert theme.LoadingScreens.appearance(theme.LoadingScreens.options({}),theme.LoadingScreens.FALLBACK,HERE)[0].is_file()
   theme.settings_gear(tk.Button(win),24)
   win.update_idletasks()
  finally:win.destroy()
 elif len(sys.argv)==2 and sys.argv[1]=='TestGui':app(True)
 elif len(sys.argv)==2 and sys.argv[1]=='Inspect':
  print('Use Console Readiness Check for connected-device status.')
 elif sys.argv[1:]==['TrayStartup']:toggle_app(start_hidden=True)
 else:toggle_app()


