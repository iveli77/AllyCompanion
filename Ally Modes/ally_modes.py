
import json, os, pathlib, re, subprocess, sys, time, threading, queue, tkinter as tk
from datetime import datetime
import display_modes as displays
import audio_modes as audio
import companion_setup as setup
import companion_ui as theme
import companion_update as updater

HERE=pathlib.Path(__file__).resolve().parent
ROOT=HERE.parent
PROFILE=HERE/'Desk layout.json'
SETUP=HERE/'Setup.json'
APPLIED_MODE=HERE/'Current mode.json'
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

def desk_settings():
 return optional_json(PROFILE) or {'devices':[],'baseline_audio_ids':[]}

def power_notice():
 class Status(c.Structure):
  _fields_=[('ac',c.c_ubyte),('flag',c.c_ubyte),('percent',c.c_ubyte),('reserved',c.c_ubyte),('seconds',c.c_uint32),('full',c.c_uint32)]
 state=Status()
 api=c.WinDLL('kernel32').GetSystemPowerStatus
 api.argtypes=(c.POINTER(Status),);api.restype=wt.BOOL
 if not api(c.byref(state)) or state.ac==255:return 'External power: unknown'
 return 'External power: connected' if state.ac==1 else 'External power: not connected (optional)'

def ready_to_play():
 lines=['Console setup (no settings changed)']
 desk=desk_settings()
 endpoints,_=audio.inspect()
 candidates=displays.wired_candidates(desk)
 if len(candidates)==1:
  name=candidates[0]['name']
  lines.append('External display: '+name)
  endpoint=audio.display_audio(endpoints,desk['baseline_audio_ids'],name)
  lines.append('Display audio: '+(endpoints[endpoint] if endpoint else 'not confirmed; existing audio is kept if available.'))
 elif candidates:lines.append('External display: choose one when switching ('+', '.join(x['name'] for x in candidates)+').')
 else:lines.append('External display: no eligible wired display detected.')
 try:
  name=configuration().get('controller_name')
  lines.append('External controller: '+('connected: '+name if setup.controller_present(configuration()['controller_id']) else 'not connected: '+name)
               if name else 'not required (none selected in First-time setup)')
 except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
  lines.append('External controller: could not check')
 lines.append('Controller switching: managed outside this beta.')
 lines.append(power_notice())
 return '\n'.join(lines)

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


def switch(mode,check=False,*,display_key=None,auto_approved=None):
 with mode_lock():
  result=switch_inner(mode,check,display_key=display_key,auto_approved=auto_approved)
  if not check:remember_applied_mode(mode)
 if not check:
  warning=launch_after_mode(mode)
  if warning:result+='\n'+warning
 return result
def switch_inner(mode,check=False,*,display_key=None,auto_approved=None):
 if mode not in MODES:raise ValueError('Unknown mode')
 tv_display=mode in ('Console','TV')
 if mode=='PC' and not PROFILE.exists():raise RuntimeError('While docked in your usual layout, click Save layout for PC Mode once.')
 if not SETUP.is_file():raise RuntimeError('Complete First-time setup before switching modes.')
 desk=desk_settings()
 selected=configuration().get('controller_id')
 if mode=='Console' and selected and not setup.controller_present(selected):
  raise RuntimeError('Connect the controller selected in First-time setup before using Console Mode.')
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
 previous_mode=current_mode()
 remember_positions(old)
 if tv_display:
  # Revalidate the exact selection before applying.
  p,m,expected,target=displays.tv_plan(desk,recall_positions,key=display_key,auto_approved=auto_approved)
 def complete():
  summary=mode_summary(mode,target,audio_summary)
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
 return complete()

def mode_summary(mode,target=None,audio_summary=None):
 if mode=='PC':return 'Saved desk layout  /  saved audio output'
 if mode=='Handheld':return 'Built-in display  /  saved audio output'
 if mode in ('Console','TV'):
  controls='controller state unchanged'
  return target['name']+' + Ally screen  /  '+(audio_summary or 'Display audio if available')+'  /  '+controls
 raise ValueError('Unknown mode')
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


def app(selftest=False, toggle_poll=None, start_hidden=False):
 try:preferences=optional_json(PREFERENCES) or {}
 except (OSError,ValueError):preferences={}
 if not isinstance(preferences,dict):preferences={}
 if start_hidden and preferences.get('tray') is not True:return
 theme.set_scheme(preferences.get('theme','Dark'))
 win=tk.Tk();win.withdraw();win.title('Ally Companion Beta')
 bg,tile,border,fg,muted,selected=theme.BG,theme.TILE,theme.EDGE,theme.FG,theme.MUTED,theme.RED
 accent=fg
 win.configure(bg=bg);win.minsize(365,320);win.geometry(f'{theme.WIDTH}x410')
 shell=tk.Frame(win,bg=bg,padx=15,pady=12);shell.pack(fill='both',expand=True)
 header=tk.Frame(shell,bg=bg);header.pack(fill='x')
 def set_title_icon():
  variant='Day' if theme.SCHEME=='Day' else 'Dark'
  try:win.iconbitmap(str(HERE/'Icons'/('Companion Tray '+variant+'.ico')))
  except tk.TclError:pass
 set_title_icon()
 heading=tk.Label(header,text='Display, audio, and controls',font=('Segoe UI',10),fg=muted,bg=bg,anchor='w')
 heading.pack(side='left',fill='x',expand=True)
 tk.Frame(shell,bg=bg,height=8).pack(fill='x')
 tk.Frame(shell,bg=border,height=1).pack(fill='x')
 tk.Label(shell,text='Mode',font=('Segoe UI',11,'bold'),fg=fg,bg=bg,anchor='w').pack(fill='x',pady=(8,6))
 grid=tk.Frame(shell,bg=bg);grid.pack(fill='x')
 grid.columnconfigure(0,weight=1,uniform='mode');grid.columnconfigure(1,weight=1,uniform='mode')
 from tkinter import messagebox
 from companion_auto import TvArrivalDetector,arrival_action
 from companion_apps import show_settings
 jobs=queue.Queue();probes=queue.Queue();buttons=[];tiles={}
 busy=probe_pending=False
 tray=tray_menu=None
 detector=TvArrivalDetector()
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
  pending=dict(approved)
  theme.label(dialog,'Remembered non-HDMI displays',font=(theme.FACE,10,'bold')).pack(fill='x')
  row=tk.Frame(dialog,bg=theme.BG);row.pack(fill='x',pady=(3,8))
  names=tk.Listbox(row,width=28,height=3,exportselection=False,bg=theme.TILE,fg=theme.FG,
                   selectbackground=theme.SELECTION,selectforeground=theme.FG)
  names.pack(side='left',fill='x',expand=True)
  def repaint_list():
   names.delete(0,'end')
   for name in pending.values():names.insert('end',name)
   if not pending:names.insert('end','None')
  def forget():
   indices=names.curselection()
   if pending and indices:pending.pop(list(pending)[indices[0]]);repaint_list()
  repaint_list()
  theme.button(row,'Forget',forget).pack(side='right',padx=(6,0))
  def save_auto():
   nonlocal auto_mode,detector,approved
   mode=choice.get()
   try:write_json(AUTO,{'mode':mode,'approved':pending})
   except OSError as ex:messagebox.showerror('Ally Companion',str(ex),parent=dialog);return
   auto_mode=mode if mode in ('TV','Console') else None
   approved=pending
   detector=TvArrivalDetector()
   dialog.destroy()
  theme.button(dialog,'Save',save_auto,primary=True).pack(anchor='e')
  return theme.open_dialog(dialog)

 def watch_tv():
  nonlocal probe_pending,approved
  try:
   token,devices=probes.get_nowait();probe_pending=False
   if token is detector and not busy and win.winfo_viewable() and not win.grab_current() and auto_mode:
    arrived=detector.arrivals(None if devices is None else (x['key'] for x in devices))
    key,choices=arrival_action(devices,arrived,approved)
    if key:setmode(auto_mode,display_key=key,auto_approved=frozenset(approved))
    elif choices:
     selection=display_picker(win,choices,approval=True)
     if selection:
      picked,remember=selection
      if remember:
       revised={**approved,picked['key']:picked['name']}
       try:write_json(AUTO,{'mode':auto_mode,'approved':revised})
       except OSError as ex:messagebox.showwarning('Ally Companion','Could not remember this display: '+str(ex),parent=win)
       else:approved=revised
      setmode(auto_mode,display_key=picked['key'])
  except queue.Empty:pass
  if auto_mode and win.winfo_viewable() and not busy and not probe_pending and not win.grab_current():
   token=detector;probe_pending=True
   def probe():
    try:devices=displays.wired_candidates(desk_settings())
    except Exception:devices=None
    probes.put((token,devices))
   threading.Thread(target=probe,daemon=True).start()
  win.after(950,watch_tv)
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
 def setmode(mode,*,display_key=None,auto_approved=None,audio_key=None):
  nonlocal busy
  if busy:return
  busy=True
  cancel_reflow()
  for button in buttons:button.config(state='disabled')
  status.set({'Capture':'Saving desk layout...','Panel':'Switching the Ally screen...',
              'Ready':'Checking Console setup...','Audio':'Switching audio output...','Undo':'Restoring the previous setup...'}.get(mode,'Applying '+mode+' Mode...'))
  label.configure(fg=muted)
  def work():
   try:
    action={'Capture':lambda: 'Desk layout saved: '+', '.join(x['name'] for x in capture()['devices']),
            'Panel':panel_toggle,'Ready':ready_to_play,'Undo':undo_switch,'Audio':lambda:override_audio(audio_key)}
    result=action[mode]() if mode in action else switch(mode,display_key=display_key,auto_approved=auto_approved)
    jobs.put((mode,True,result))
   except displays.DisplayChoiceRequired as ex:jobs.put((mode,False,ex))
   except Exception as ex:jobs.put((mode,False,str(ex)))
  threading.Thread(target=work,daemon=False).start()
 def check():
  nonlocal busy,detector
  try:
   mode,ok,msg=jobs.get_nowait()
   busy=False
   if mode not in ('Ready','Audio'):detector=TvArrivalDetector()
   pending_choices=msg.choices if isinstance(msg,displays.DisplayChoiceRequired) else None
   if pending_choices:msg='Choose an external display.'
   status.set(('Console setup checked.' if ok else 'Could not check setup.') if mode=='Ready' else (msg if ok else 'Not applied: '+msg))
   label.configure(fg=accent if ok else theme.WARNING)
   paint_selection(mode if ok and mode in tiles else current_mode())
   for button in buttons:button.config(state='normal')
   refresh_audio_dropdown()
   refresh_extra_controls(mode if ok and mode in tiles else current_mode())
   undo_button.configure(state='normal' if UNDO.is_file() else 'disabled')
   if mode in (*MODES,'Panel','Undo'):schedule_reflow()
   else:fit_menu()
   if pending_choices:
    key=display_picker(win,pending_choices)
    if key:setmode(mode,display_key=key)
    else:status.set('Display selection cancelled.');fit_menu()
   elif mode=='Ready':
    theme.notice(win,'Console Readiness Check',msg,ok)
  except queue.Empty:pass
  win.after(100,check)
 for i,n in enumerate(MODES):
  frame=theme.ModeTile(grid)
  frame.grid(row=i//2,column=i%2,sticky='nsew',padx=(0,3) if i%2==0 else (3,0),pady=(0,5))
  tiles[n]=frame
  button=tk.Button(frame,text=n,command=lambda z=n:setmode(z),font=('Segoe UI',11),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,highlightthickness=0,relief='flat',cursor='hand2',padx=4,pady=2,bd=0,takefocus=True)
  if icons[n]:button.configure(image=icons[n],compound='left')
  button.pack(fill='x',padx=9,pady=(4,0));buttons.append(button)
  frame.outline.bind('<Button-1>',lambda _,b=button:b.invoke())
  hint=tk.Label(frame,text=details[n],font=('Segoe UI',8),fg=muted,bg=tile)
  hint.pack(fill='x',padx=9,pady=(0,4))
  hint.bind('<Button-1>',lambda _,b=button:b.invoke())

  button.bind('<Return>',lambda _,b=button:b.invoke())
 controls=tk.Frame(shell,bg=bg)
 tk.Frame(controls,bg=border,height=1).pack(fill='x',pady=(7,0))
 tk.Label(controls,text='Display controls',font=('Segoe UI',11,'bold'),fg=fg,bg=bg,anchor='w').pack(fill='x',pady=(10,6))
 save=tk.Button(controls,text='Save layout for PC Mode',command=lambda:setmode('Capture'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 buttons.append(save)
 save.bind('<Return>',lambda _:save.invoke())
 panel_button=tk.Button(controls,text='Ally screen',command=lambda:setmode('Panel'),font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',cursor='hand2',bd=0,highlightthickness=1,highlightbackground=border,highlightcolor=accent,padx=10,pady=5,takefocus=True)
 buttons.append(panel_button)
 panel_button.bind('<Return>',lambda _:panel_button.invoke())
 def resolution_dialog():
  if current_mode() not in ('TV','Console'):return
  target=displays.primary_external()
  if not target:
   status.set('No active primary external display found.');return
  try:
   previous,choices=displays.resolution_choices(target[1])
  except (OSError,RuntimeError) as ex:
   status.set(str(ex));return
  if not choices:
   status.set('No other supported resolution presets found.');return
  dialog=theme.dialog_for(win,'Display resolution')
  text_=tk.StringVar(value='Current: '+format_timing(previous))
  tk.Label(dialog,textvariable=text_,bg=bg,fg=fg,font=('Segoe UI',11),wraplength=320,justify='left').pack(fill='x',pady=(0,8))
  option_buttons=[];pending=None;timer=None
  def finish(message):
   nonlocal timer
   if timer:dialog.after_cancel(timer);timer=None
   status.set(message);dialog.destroy()
   schedule_reflow()
  def revert():
   nonlocal pending
   if pending is None:
    dialog.destroy();return
   try:
    now=displays.primary_external()
    observed=displays.enum_mode(target[1],0xffffffff) if now==target else None
    if observed and observed.timing()[:2]==pending.timing()[:2]:
     displays.change_mode(target[1],previous)
     observed=displays.enum_mode(target[1],0xffffffff)
     if not observed or observed.timing()!=previous.timing():raise RuntimeError('Windows did not confirm the previous resolution.')
     msg='Display resolution restored.'
    else:msg='Display changed elsewhere; left the new Windows setting alone.'
   except (OSError,RuntimeError) as ex:msg='Could not restore the previous resolution: '+str(ex)
   pending=None;finish(msg)
  def keep():
   if pending is not None:finish('Display resolution kept: '+format_timing(pending))
  def tick():
   nonlocal timer
   remaining=max(0,int(deadline-time.monotonic()+.999))
   if not remaining:timer=None;revert();return
   text_.set(f'Keep {format_timing(pending)}? Reverting in {remaining} s.')
   timer=dialog.after(200,tick)
  def preview(mode):
   nonlocal pending,deadline
   try:
    with mode_lock():
     if current_mode() not in ('TV','Console') or displays.primary_external()!=target:raise RuntimeError('The active external display changed.')
     now=displays.enum_mode(target[1],0xffffffff)
     if not now or now.timing()!=previous.timing():raise RuntimeError('Resolution changed elsewhere. Reopen this menu.')
     displays.change_mode(target[1],mode,True)
     displays.change_mode(target[1],mode)
   except (OSError,RuntimeError) as ex:
    finish(str(ex));return
   pending=mode;deadline=time.monotonic()+15
   for button in option_buttons:button.configure(state='disabled')
   keep_button.configure(state='normal')
   revert_button.configure(text='Revert')
   tick()
  deadline=0
  def option(label,command):
   b=theme.button(dialog,label,command,primary=label=='Keep')
   b.pack(fill='x',pady=2);return b
  for candidate in choices:option_buttons.append(option(format_timing(candidate),lambda v=candidate:preview(v)))
  keep_button=option('Keep',keep);keep_button.configure(state='disabled')
  revert_button=option('Cancel',revert)
  dialog.protocol('WM_DELETE_WINDOW',revert)
  dialog.bind('<Escape>',lambda _:revert())
  theme.open_dialog(dialog)
  return dialog,revert

 resolution_window=None
 def show_resolution():
  nonlocal resolution_window
  if resolution_window and resolution_window[0].winfo_exists():
   resolution_window[0].lift();return
  resolution_window=resolution_dialog()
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

 def open_from_tray():
  win.deiconify()
  win.lift()
  schedule_reflow()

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
  theme.checkbox(dialog,'Use dark appearance',dark).pack(fill='x',pady=(0,3))
  theme.checkbox(dialog,'Show Windows tray icon',enabled).pack(fill='x',pady=(0,3))
  theme.checkbox(dialog,'Start with Windows',start,enabled=prior_start is not None).pack(fill='x',pady=(0,4))
  if prior_start is None:
   theme.label(dialog,'Windows Startup is unavailable.',muted=True,wraplength=344).pack(fill='x',pady=(0,4))
  theme.label(dialog,'Starts quietly in the tray without switching modes or opening apps.',
              muted=True,wraplength=344).pack(fill='x',pady=(0,10))
  def sync_tray(*_):
   if not enabled.get() and start.get():start.set(False)
  def sync_start(*_):
   if start.get() and not enabled.get():enabled.set(True)
  start.trace_add('write',sync_start);enabled.trace_add('write',sync_tray)
  def save_preferences():
   prior=tray is not None
   next_scheme='Dark' if dark.get() else 'Day'
   change_start=prior_start is not None and start.get()!=prior_start
   start_changed=False
   try:
    set_tray(enabled.get())
    if change_start:
     result=startup_setting(launcher,start.get())
     start_changed=True
     if result!=start.get():raise RuntimeError('Windows did not confirm the startup setting.')
    saved={**preferences,'tray':tray is not None,'theme':next_scheme}
    saved.pop('native_cc',None)
    write_json(PREFERENCES,saved)
   except Exception as ex:
    errors=[str(ex)]
    if start_changed:
     try:startup_setting(launcher,prior_start)
     except Exception:errors.append('Could not restore the prior startup setting.')
    try:
     set_tray(prior)
    except Exception:errors.append('Could not restore the prior tray setting.')
    messagebox.showerror('Companion settings',' '.join(errors),parent=dialog)
    return
   preferences.clear();preferences.update(saved)
   dialog.destroy()
   if next_scheme!=theme.SCHEME:apply_scheme(next_scheme)
  tk.Frame(dialog,bg=theme.EDGE,height=1).pack(fill='x',pady=(0,8))
  group=tk.Frame(dialog,bg=theme.BG);group.pack(fill='x')
  theme.label(group,'For G-Helper users',font=(theme.FACE,11,'bold')).pack(side='left')
  def download_ghelper():
   import webbrowser
   if not webbrowser.open('https://github.com/seerge/g-helper/releases/latest'):
    binding_status.configure(text='Could not open the browser. See github.com/seerge/g-helper/releases.')
  theme.button(group,'Download G-Helper',download_ghelper,font=(theme.FACE,9),padx=6,pady=3).pack(side='right')
  binding_status=theme.label(dialog,'Optional: assign Ally Companion as your custom Command Center action in G-Helper. This beta does not change G-Helper settings.',muted=True,wraplength=344)
  binding_status.pack(fill='x',pady=(0,10))
  tk.Frame(dialog,bg=theme.EDGE,height=1).pack(fill='x',pady=(0,8))
  theme.label(dialog,'Automation',font=(theme.FACE,11,'bold')).pack(fill='x')
  def open_child(open_dialog):
   child=open_dialog()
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
  theme.button(dialog,'Save',save_preferences,primary=True).pack(anchor='e')
  return theme.open_dialog(dialog)

 settings_button=theme.button(header,'Settings',edit_settings,font=(theme.FACE,9),padx=7,pady=3)
 settings_button.pack(side='right')
 buttons.append(settings_button)
 resolution=tk.Button(controls,text='Display resolution',command=show_resolution,font=('Segoe UI',10),bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,disabledforeground=muted,relief='flat',anchor='w',bd=0,highlightthickness=1,highlightbackground=border,padx=10,pady=5)
 buttons.append(resolution)
 audio_controls=tk.Frame(shell,bg=bg)
 tk.Frame(audio_controls,bg=border,height=1).pack(fill='x')
 audio_row=tk.Frame(audio_controls,bg=bg);audio_row.pack(fill='x',pady=(6,0))
 theme.label(audio_row,'Audio output',font=(theme.FACE,10)).pack(side='left',padx=(0,8))
 audio_caption=tk.StringVar(value='Choose output')
 audio_selected=tk.StringVar()
 audio_dropdown=tk.Menubutton(audio_row,textvariable=audio_caption,indicatoron=True,anchor='w',
                              bg=tile,fg=fg,activebackground=theme.HOVER,activeforeground=fg,
                              disabledforeground=muted,relief='flat',bd=0,highlightthickness=1,
                              highlightbackground=border,highlightcolor=selected,padx=7,pady=4,
                              font=(theme.FACE,9),takefocus=True,width=22,cursor='hand2')
 audio_dropdown.pack(side='left',fill='x',expand=True);buttons.append(audio_dropdown)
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

 extras=tk.Frame(shell,bg=bg);extras.pack(fill='x',pady=(9,0))
 for i in range(2):extras.columnconfigure(i,weight=1,uniform='extra')
 def extra(title,row,col,command):
  b=theme.button(extras,title,command,anchor='w')
  b.grid(row=row,column=col,sticky='ew',padx=(0,3) if col==0 else (3,0),pady=(0,5));buttons.append(b);return b
 ready_button=extra('Console Readiness Check',0,0,lambda:setmode('Ready'))
 undo_button=extra('Undo last switch',0,1,lambda:setmode('Undo'))
 undo_button.configure(state='normal' if UNDO.is_file() else 'disabled')
 auto_mode,approved=load_auto()

 def refresh_extra_controls(mode,active=None):
  if active is None:
   try:active=displays.devices(displays.query()[0])
   except (OSError,RuntimeError):active={}
  panel_on=any(displays.is_panel(x) for x in active.values())
  ext_on=any(not displays.is_panel(x) for x in active.values())
  desk_ready=panel_on and ext_on
  show_tv=mode in ('TV','Console') and ext_on
  show_save=mode=='PC' or (mode is None and not PROFILE.exists() and desk_ready)
  show_panel=ext_on and mode in ('PC','TV','Console')
  for widget in (save,panel_button,resolution):widget.pack_forget()
  if show_save:
   save.configure(state='normal' if desk_ready else 'disabled');save.pack(fill='x')
  if show_panel:
   panel_button.configure(text='Turn Ally screen off' if panel_on else 'Turn Ally screen on',state='normal')
   panel_button.pack(fill='x',pady=(6,0) if show_save else (0,0))
  if show_tv:
   resolution.configure(text='Display resolution...',state='normal');resolution.pack(fill='x',pady=(6,0))
  if show_save or show_panel or show_tv:controls.pack(fill='x',before=audio_controls)
  else:controls.pack_forget()
 def fit_menu():
  # Read requested content height, not the live dimensions Windows may
  # temporarily report while moving between different monitor scale settings.
  win.geometry(f'{theme.WIDTH}x{max(320,shell.winfo_reqheight()+5)}')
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
 audio_controls.pack(fill='x',pady=(4,0))
 refresh_audio_dropdown()
 label.pack(fill='x',pady=(9,0));label.bind('<Configure>',lambda e:label.configure(wraplength=max(290,e.width-2)))
 footer=tk.Frame(shell,bg=bg);footer.pack(fill='x',pady=(9,0))
 tk.Frame(footer,bg=border,height=1).pack(fill='x',pady=(0,6))
 def start_update():
  if busy or win.grab_current():return
  from companion_update_ui import open_updater
  open_updater(win,ROOT,quit_menu)
 update_button=theme.button(footer,'Check for updates',start_update if updater.configured() else None,
                            state='normal' if updater.configured() else 'disabled',
                            font=(theme.FACE,9),padx=7,pady=3,
                            cursor='hand2' if updater.configured() else 'arrow',takefocus=updater.configured())
 update_button.pack(side='right')
 project_url='https://github.com/iveli77/AllyCompanion'
 def open_project():
  import webbrowser
  if not webbrowser.open(project_url):messagebox.showinfo('Ally Companion',project_url,parent=win)
 project_link=theme.button(footer,'Beta '+updater.VERSION,open_project,font=(theme.FACE,9,'underline'),bg=bg,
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
  assert win.title()=='Ally Companion Beta' and heading.cget('text')=='Display, audio, and controls'
  assert list(tiles)==list(MODES) and len(buttons)==11 and all(icons.values()) and not heading.cget('image')
  fake={'panel':{'tech':11,'name':'Panel'},'tv':{'tech':5,'name':'TV'}}
  for test_mode,wanted in [('Handheld',()),('PC',(save,panel_button)),('TV',(panel_button,resolution)),('Console',(panel_button,resolution))]:
   refresh_extra_controls(test_mode,fake)
   assert tuple(widget for widget in (save,panel_button,resolution) if widget.winfo_manager()=='pack')==wanted
  # An artificially narrow native resize must not become the new menu width.
  win.geometry('365x320');win.update_idletasks()
  fit_menu()
  assert win.geometry().split('x')[0]==str(theme.WIDTH),win.geometry()
  paint_selection('Console')
  assert tiles['Console'].outline.itemcget(tiles['Console'].shape,'outline')==selected
  assert theme.ModeTile.path(170,50)[:4]==(11,1,158,1)
  assert all(v.outline.itemcget(v.shape,'outline')==border for n,v in tiles.items() if n!='Console')
  paint_selection(None)
  assert all(v.outline.itemcget(v.shape,'outline')==border for v in tiles.values())
  assert all(b.cget('compound')=='left' for b in buttons[:4])
  for title,open_test in (('Companion settings',edit_settings),('Display auto-switch',edit_auto),('Optional app launch',lambda:show_settings(win,MODES)),
                          ('Console Readiness Check',lambda:theme.notice(win,'Console Readiness Check','External display: no eligible wired display detected.'))):
   dialog=open_test();dialog.update_idletasks()
   assert dialog.title()==title and dialog.cget('bg')==theme.BG
   if title=='Companion settings':
    checks=[c for c in dialog.winfo_children() if isinstance(c,tk.Checkbutton)]
    assert [c.cget('text').strip() for c in checks]==['Use dark appearance','Show Windows tray icon','Start with Windows']
    assert all(c.cget('image') and c.cget('selectimage') for c in checks)
    if checks[2].cget('state')=='normal':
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
   assert win.cget('bg')==theme.BG and heading.cget('fg')==theme.MUTED
   assert buttons[0].cget('bg')==theme.TILE and all(icons.values())
   assert shell.pack_slaves()[-1]==footer and update_button.winfo_manager()=='pack'
   assert project_link.cget('text')=='Beta '+updater.VERSION and project_link in footer.pack_slaves()
   import webbrowser
   from unittest.mock import patch
   with patch.object(webbrowser,'open',return_value=True) as browser:
    project_link.invoke()
    browser.assert_called_once_with('https://github.com/iveli77/AllyCompanion')
   assert update_button.cget('text')=='Check for updates' and update_button.cget('state')==('normal' if updater.configured() else 'disabled')
   assert bool(update_button.cget('command'))==updater.configured() and update_button not in buttons
   assert update_button.cget('bg')==theme.TILE and update_button.cget('disabledforeground')==theme.DISABLED
   paint_selection('PC')
   assert tiles['PC'].outline.itemcget(tiles['PC'].shape,'outline')==theme.RED
   assert tiles['PC'].outline.itemcget(tiles['PC'].shape,'fill')==theme.TILE
   dialog=edit_settings();assert dialog.cget('bg')==theme.BG
   text_items=[child.cget('text') for child in dialog.winfo_children() if 'text' in child.keys()]
   assert 'First-time setup...' in text_items and not any('Standalone' in x for x in text_items)
   assert any(c.cget('text')=='For G-Helper users' for row in dialog.winfo_children() for c in row.winfo_children() if 'text' in c.keys())
   dialog.destroy()
   apps_dialog=show_settings(win,MODES);assert apps_dialog.cget('bg')==theme.BG;apps_dialog.destroy()
  assert all(native_handles) and native_handles[0]!=native_handles[1],native_handles
  win.destroy();print('Verified live Day/Dark repaint, compact tiles and tray settings');return
 if not start_hidden:win.deiconify()
 if not start_hidden and not SETUP.is_file():win.after(250,lambda:setup.open_setup(win,SETUP,PROFILE) if not win.grab_current() else None)
 try:
  if preferences.get('tray') is True:set_tray(True)
 except Exception as ex:
  if start_hidden:win.destroy();return
  status.set('Tray icon unavailable: '+str(ex))
 if not start_hidden:schedule_reflow()
 win.after(100,check)
 win.after(950,watch_tv)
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
  try:detail=switch(mode)
  except displays.DisplayChoiceRequired as ex:
   selected=display_picker(root,ex.choices)
   if not selected:root.destroy();return
   detail=switch(mode,display_key=selected)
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


