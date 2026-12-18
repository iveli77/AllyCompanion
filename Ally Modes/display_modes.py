
import ctypes as c, json, base64, os, re
from ctypes import wintypes as w
u=c.WinDLL("user32",use_last_error=True)
U=c.c_uint32; I=c.c_int32; S=c.c_uint16
class Luid(c.Structure):_fields_=[('low',U),('high',I)]
class Ratio(c.Structure):_fields_=[('num',U),('den',U)]
class Source(c.Structure):_fields_=[('adapter',Luid),('id',U),('index',U),('status',U)]
class Target(c.Structure):_fields_=[('adapter',Luid),('id',U),('index',U),('tech',I),('rotation',U),('scaling',U),('refresh',Ratio),('scan',U),('available',I),('status',U)]
class Path(c.Structure):_fields_=[('source',Source),('target',Target),('flags',U)]
class Mode(c.Structure):_fields_=[('kind',U),('id',U),('adapter',Luid),('value',c.c_uint64*6)]
class Header(c.Structure):_fields_=[('kind',U),('size',U),('adapter',Luid),('id',U)]
class Name(c.Structure):_fields_=[('head',Header),('flags',U),('tech',I),('maker',S),('product',S),('connector',U),('name',c.c_wchar*64),('path',c.c_wchar*128)]
assert [c.sizeof(t) for t in (Path,Mode,Name)]==[72,64,420]
u.GetDisplayConfigBufferSizes.argtypes=(U,c.POINTER(U),c.POINTER(U))
u.QueryDisplayConfig.argtypes=(U,c.POINTER(U),c.POINTER(Path),c.POINTER(U),c.POINTER(Mode),c.POINTER(U))
u.DisplayConfigGetDeviceInfo.argtypes=(c.POINTER(Header),)
u.SetDisplayConfig.argtypes=(U,c.POINTER(Path),U,c.POINTER(Mode),U)
def query(flags=2):
 for _ in range(5):
  p,m=U(),U();err=u.GetDisplayConfigBufferSizes(flags,c.byref(p),c.byref(m))
  if err:raise OSError(err,'Cannot list displays')
  paths,modes=(Path*p.value)(),(Mode*m.value)()
  err=u.QueryDisplayConfig(flags,c.byref(p),paths,c.byref(m),modes,None)
  if not err:return list(paths[:p.value]),list(modes[:m.value])
  if err!=122:raise OSError(err,'Cannot read display layout')
 raise RuntimeError('Display connection is changing; try again.')
class BaseType(c.Structure):_fields_=[('head',Header),('tech',I)]

def identify(p):
 t=p.target; n=Name();n.head=Header(2,c.sizeof(n),t.adapter,t.id)
 err=u.DisplayConfigGetDeviceInfo(c.byref(n.head))
 if err or not n.path: return None
 base=BaseType();base.head=Header(6,c.sizeof(base),t.adapter,t.id)
 base_tech=None if u.DisplayConfigGetDeviceInfo(c.byref(base.head)) else base.tech
 return dict(base_tech=base_tech,is_hmd=bool(t.status&0x20),name=n.name or 'Unnamed display',key=n.path.casefold(),tech=t.tech,maker=n.maker,product=n.product,connector=n.connector)
def devices(paths):
 return {n['key']:n for p in paths if p.target.available and (n:=identify(p))}
def pack(paths,modes):
 names=devices(paths)
 if len(names)!=len(paths):raise RuntimeError('Cannot capture all active displays.')
 return dict(paths=[bytes(x).hex() for x in paths],modes=[bytes(x).hex() for x in modes],devices=list(names.values()))
def restore(s):return ([Path.from_buffer_copy(bytes.fromhex(x)) for x in s['paths']],[Mode.from_buffer_copy(bytes.fromhex(x)) for x in s['modes']])
def activate(paths,modes=None,do=False,*,allow=False):
 modes=modes or []; p=(Path*len(paths))(*paths);m=(Mode*len(modes))(*modes) if modes else None
 flags=(0x80 if do else 0x40)|0x20|(0x400 if allow or not modes else 0)
 err=u.SetDisplayConfig(len(paths),p,len(modes),m,flags)
 if err:raise OSError(err,'Windows rejected this display layout')
def only(all_p,key,mode):
 hits=[p for p in all_p if p.target.available and (n:=identify(p)) and n['key']==key]
 if not hits:raise RuntimeError('Selected screen is no longer connected; nothing changed.')
 errors=[]
 for hit in sorted(hits,key=lambda x:(not bool(x.flags&1), x.source.id!=0)):
  p=Path.from_buffer_copy(bytes(hit))
  p.flags=1;p.source.index=0xffffffff;p.target.index=0xffffffff
  try:activate([p]);return [p],[]
  except OSError as e:errors.append(e)
 raise errors[-1]
# Native Windows display transports; USB-C Alt Mode appears as DisplayPort.
WIRED_OUTPUTS={0:'VGA',4:'DVI',5:'HDMI',9:'SDI',10:'DisplayPort',12:'UDI',18:'USB4 DisplayPort'}

def wired_candidates(desk,available=None,*,hdmi_only=False):
 if available is None:available=devices(query(1)[0])
 deskkeys={x['key'] for x in desk['devices']}
 desksig={(x['maker'],x['product']) for x in desk['devices'] if x['maker'] and x['product']}
 def keep(x):
  if x['key'] in deskkeys or (x['maker'],x['product']) in desksig or x.get('is_hmd'):return False
  tech=x['tech'];base=x.get('base_tech')
  # A wireless sink can report HDMI as its connector; check the base transport.
  if base in (15,16,17) or tech in (15,16,17) or is_panel(x):return False
  if hdmi_only:return tech==5
  return tech in WIRED_OUTPUTS or base in (10,18)
 return sorted((x for x in available.values() if keep(x)),key=lambda x:(x['name'].casefold(),x['key']))

class DisplayChoiceRequired(RuntimeError):
 def __init__(self,choices):
  self.choices=tuple(choices)
  super().__init__('Choose an external display: '+', '.join(x['name'] for x in self.choices)+'.')

def choose_external(candidates,key=None,*,hdmi_only=False):
 if key is not None:
  chosen=next((x for x in candidates if x['key']==key),None)
  if chosen is None or (hdmi_only and len(candidates)!=1):
   raise RuntimeError('The external display connection changed; nothing applied.')
  return chosen
 if not candidates:raise RuntimeError('Connect a wired external display outside your saved desk setup and try again.')
 if len(candidates)>1:raise DisplayChoiceRequired(candidates)
 return candidates[0]

def _rebind_desk_paths(paths,modes,saved_devices,live_paths):
 """Rebind volatile adapter IDs only for the exact desk and unchanged source/target IDs."""
 if len(paths)!=len(saved_devices):return False
 def adapter_id(value):return value.low,value.high
 adapters={}
 paired=set()
 for old,device in zip(paths,saved_devices):
  key=device['key']
  if key in paired:return False
  paired.add(key)
  hits=[]
  for live in live_paths:
   if live.source.id!=old.source.id or live.target.id!=old.target.id:continue
   identity=identify(live)
   if identity and identity['key']==key and not identity.get('is_hmd'):hits.append(live)
  if len(hits)!=1:return False
  live=hits[0]
  for before,after in ((old.source.adapter,live.source.adapter),(old.target.adapter,live.target.adapter)):
   a,b=adapter_id(before),adapter_id(after)
   if a in adapters and adapters[a]!=b:return False
   adapters[a]=b
 if len(set(adapters.values()))!=len(adapters):return False
 entries=[obj for p in paths for obj in (p.source,p.target)]+list(modes)
 if any(adapter_id(obj.adapter) not in adapters for obj in entries):return False
 for obj in entries:obj.adapter=Luid(*adapters[adapter_id(obj.adapter)])
 return True



def get_plan(mode,desk):
 all_paths,_=query(1); available=devices(all_paths)
 if mode=='PC':
  saved={x['key'] for x in desk['devices']}
  if not saved<=available.keys():raise RuntimeError('Reconnect the saved desk displays before using PC Mode.')
  p,m=restore(desk)
  if set(devices(p))!=saved and not _rebind_desk_paths(p,m,desk['devices'],query()[0]):
   raise RuntimeError('Windows reassigned the dock display paths. Desk layout needs to be recaptured.')
  activate(p,m);return p,m,list(saved),None
 if mode=='Handheld':
  found=[x for x in available.values() if is_panel(x)]
  if len(found)!=1:raise RuntimeError('Could not uniquely identify the Ally display.')
 else:raise ValueError('Unknown mode')
 x=found[0];p,m=only(all_paths,x['key'],mode)
 return p,m,[x['key']],x

INTERNAL=(-2147483648,6,11,13)
def is_panel(device):return device['tech'] in INTERNAL

class Preferred(c.Structure):
 _fields_=[('head',Header),('width',U),('height',U),('signal',c.c_uint64*6)]

def preferred_mode(path):
 """Return the display driver's preferred signal instead of guessing its highest Hz."""
 t=path.target
 p=Preferred()
 p.head=Header(3,c.sizeof(p),t.adapter,t.id)
 err=u.DisplayConfigGetDeviceInfo(c.byref(p.head))
 if err or not (p.width and p.height):raise OSError(err,'Cannot read preferred display size')
 v_sync=Ratio.from_buffer(p.signal,16)
 xy=(p.height,p.width) if t.rotation in (2,4) else (p.width,p.height)
 hz=v_sync.num/v_sync.den if v_sync.den and v_sync.num else None
 return *xy,hz

def preferred(path):
 return *preferred_mode(path)[:2],4,0,0

def origin(mode):
 return list((I*5).from_buffer(mode.value))[3:5]

def source_key(path):
 a=path.source.adapter
 return a.low,a.high,path.source.id

def active_by_key(paths):
 return {dev['key']:p for p in paths if p.target.available and (dev:=identify(p))}

def geometry(live):
 paths,modes=live
 result={}
 for key,path in active_by_key(paths).items():
  idx=path.source.index
  if idx<len(modes) and modes[idx].kind==1:
   result[key]=tuple((I*5).from_buffer(modes[idx].value))
 return result

def matches_positions(expected, observed):
 return all(k in observed and observed[k][3:5]==v[3:5] for k,v in expected.items())

def layout(keys,live,*,allow=False,primary=None,reflow_pair=True,reference=None,unclone=False,stack=False):
 active,modes=live
 existing=active_by_key(active)
 active_size={}
 for key,path in existing.items():
  idx=path.source.index
  if idx<len(modes) and modes[idx].kind==1:
   active_size[key]=list((I*5).from_buffer(modes[idx].value))
 used=set()
 chosen={}
 for key in keys:
  if key in existing:
   p=existing[key]
   if source_key(p) in used:
    if unclone:continue
    raise RuntimeError('Switch Windows to Extend first. Mirrored displays were left unchanged.')
   chosen[key]=p;used.add(source_key(p))
 for key in keys:
  if key in chosen:continue
  candidates=sorted((p for p in query(1)[0] if p.target.available and (dev:=identify(p)) and dev['key']==key and source_key(p) not in used),key=lambda p:p.source.id)
  if not candidates:raise RuntimeError('No independent Windows display path is available for the Ally screen.')
  chosen[key]=candidates[0];used.add(source_key(candidates[0]))
 anchor=(0,0)
 if primary is not None:anchor=active_size.get(primary,[0,0,0,0,0])[3:5]
 sizes={}
 for key in keys:
  p=chosen[key]
  orig=active_size.get(key) or preferred(p)
  w_,h_,fmt,x,y=orig
  if key==primary:x,y=0,0
  elif key in active_size:x,y=x-anchor[0],y-anchor[1]
  sizes[key]=[w_,h_,fmt,x,y]
 if len(keys)==2 and primary is not None and reflow_pair:
  # Put the secondary immediately to the right; prevent overlap with the TV.
  secondary=next(k for k in keys if k!=primary)
  sizes[secondary][3:5]=[sizes[primary][0],0]
 elif primary is None:
  right=max((data[0]+data[3] for key,data in sizes.items() if key in active_size),default=0)
  for k in keys:
   if k not in active_size:sizes[k][3:5]=[right,0]
 reference_paths=active_by_key(reference[0]) if reference else {}
 if reference:
  old_sizes=geometry(reference)
  if set(old_sizes)!=set(keys):raise RuntimeError('Saved layout does not match the connected screens.')
  for key in keys:
   if key not in active_size:sizes[key][:3]=old_sizes[key][:3]
   sizes[key][3:5]=old_sizes[key][3:5]
  for i,k in enumerate(keys):
   w_,h_,_,x,y=sizes[k]
   for j in keys[i+1:]:
    w2,h2,_,x2,y2=sizes[j]
    if x<x2+w2 and x2<x+w_ and y<y2+h2 and y2<y+h_:
     raise RuntimeError('The saved screen positions overlap at the current resolutions. Restore the mode first.')
 if stack:
  secondary=next(k for k in keys if k!=primary)
  sizes[primary][3:5]=[0,0]
  sizes[secondary][3:5]=list(console_stack_offset(sizes[primary][0],sizes[secondary][0],sizes[secondary][1]))
 paths,new_modes=[],[]
 for key in keys:
  p=Path.from_buffer_copy(bytes(chosen[key]))
  p.flags=1
  orig=existing.get(key)
  if orig is None:
   p.target.refresh=Ratio(0,0);p.target.scan=0
   if key in reference_paths:p.target.rotation=reference_paths[key].target.rotation
  mode=Mode();mode.kind=1;mode.id=p.source.id;mode.adapter=p.source.adapter
  (I*5).from_buffer(mode.value)[:]=sizes[key]
  p.source.index=len(new_modes);new_modes.append(mode)
  idx=orig.target.index if orig is not None else 0xffffffff
  p.target.index=0xffffffff
  if idx<len(modes) and modes[idx].kind==2:
   p.target.index=len(new_modes);new_modes.append(modes[idx])
  paths.append(p)
 activate(paths,new_modes,allow=allow)
 return paths,new_modes

def pair_is_duplicated(paths):
 return len(paths)==2 and source_key(paths[0])==source_key(paths[1])

def console_pair(active):
 panel=[k for k,d in active.items() if is_panel(d)]
 external=[k for k,d in active.items() if not is_panel(d) and not d.get('is_hmd')]
 return (external[0],panel[0]) if len(active)==2 and len(panel)==len(external)==1 else None

def duplicate_plan(keys,live):
 active=active_by_key(live[0])
 if len(keys)!=2 or set(active)!=set(keys):
  raise RuntimeError('Only the Ally screen and the Console display can be duplicated.')
 primary=active[keys[0]]
 available={}
 for path in query(1)[0]:
  if path.target.available and source_key(path)==source_key(primary):
   dev=identify(path)
   if dev and dev['key'] in keys:available.setdefault(dev['key'],path)
 if not set(keys)<=available.keys():
  raise RuntimeError('Windows did not offer a shared display path for this pair.')
 planned=[]
 for key in keys:
  path=Path.from_buffer_copy(bytes(available[key]))
  path.flags=1
  path.source.index=path.target.index=0xffffffff
  path.target.refresh=Ratio(0,0)
  path.target.scan=0
  planned.append(path)
 activate(planned,allow=True)
 return planned,[]

def console_stack_offset(panel_width,external_width,external_height):
 return (panel_width-external_width)//2,-external_height

def is_console_stack(live,keys):
 if len(keys)!=2 or pair_is_duplicated(live[0]):return False
 g=geometry(live)
 external,panel=keys
 return (set(g)==set(keys) and g[panel][3:5]==(0,0) and
         g[external][3:5]==console_stack_offset(g[panel][0],g[external][0],g[external][1]))

def console_stack_plan(keys,live):
 return layout(keys,live,allow=True,primary=keys[1],unclone=True,stack=True)

def ensure_console_stack(keys,live):
 if is_console_stack(live,keys):return
 activate(*console_stack_plan(keys,live),True,allow=True)
 if not is_console_stack(query(),keys):
  raise RuntimeError('Windows did not place the Ally directly below the TV.')

def tv_plan(desk,recall=None,*,key=None,auto_approved=None,ally_primary=False):
 available=devices(query(1)[0])
 candidates=wired_candidates(desk,available)
 if auto_approved is not None:
  from companion_auto import auto_candidates
  candidates=auto_candidates(candidates,auto_approved)
  if len(candidates)!=1 or candidates[0]['key']!=key:
   raise RuntimeError('Automatic display selection became ambiguous or disconnected; nothing applied.')
 tv=choose_external(candidates,key)
 found=[k for k,v in available.items() if is_panel(v)]
 if len(found)!=1:raise RuntimeError('Could not uniquely identify the Ally screen.')
 keys=[tv['key'],found[0]]
 live=query()
 if ally_primary:
  p,m=console_stack_plan(keys,live)
  return p,m,keys,tv
 live_sizes=geometry(live)
 ref=recall(keys) if recall else None
 if ref is None and not pair_is_duplicated(live[0]) and set(live_sizes)==set(keys) and live_sizes[keys[0]][3:5]==(0,0):ref=live
 if ref is not None and geometry(ref).get(keys[0],())[-2:]!=(0,0):ref=None
 if ref is not None:
  try:p,m=layout(keys,live,allow=True,primary=tv['key'],reference=ref,unclone=True)
  except (OSError,RuntimeError):ref=None
 if ref is None:p,m=layout(keys,live,allow=True,primary=tv['key'],unclone=True)
 return p,m,keys,tv

def panel_toggle_plan(live,recall=None,*,ally_primary=False):
 active=devices(live[0])
 external=[k for k,v in active.items() if not is_panel(v)]
 if not external:raise RuntimeError('Keep the Ally screen on in Handheld Mode. Connect an external display first.')
 panel=next((k for k,v in active.items() if is_panel(v)),None)
 if panel:
  paths=active_by_key(live[0]);modes=live[1]
  def pos(key):
   idx=paths[key].source.index
   return origin(modes[idx]) if idx<len(modes) and modes[idx].kind==1 else None
  primary=next((k for k in external if pos(k)==[0,0]),None)
  # If the panel was primary, normalize the remaining displays around a new origin.
  if primary is None:
   primary=min(external,key=lambda k:sum(abs(n) for n in (pos(k) or [99999,99999])))
   anchor=pos(primary)
   if anchor is None:raise RuntimeError('Could not determine external screen coordinates.')
   p,m=layout(external,live,primary=primary,reflow_pair=False)
  else:p,m=layout(external,live)
  return p,m,external,False
 panels=[k for k,v in devices(query(1)[0]).items() if is_panel(v)]
 if len(panels)!=1:raise RuntimeError('Could not uniquely identify the Ally screen.')
 keys=external+panels
 if ally_primary and len(keys)==2:
  p,m=console_stack_plan(keys,live)
  return p,m,keys,True
 ref=recall(keys) if recall else None
 p,m=layout(keys,live,allow=True,reference=ref)
 return p,m,keys,True


class SourceName(c.Structure):
 _fields_=[('head',Header),('name',c.c_wchar*32)]
class MonitorInfo(c.Structure):
 _fields_=[('size',U),('rect',w.RECT),('work',w.RECT),('flags',U),('device',c.c_wchar*32)]
def menu_left_anchor():
 panel_name=None
 try:
  active=active_by_key(query()[0])
  panel=next((p for p in active.values() if (n:=identify(p)) and is_panel(n)),None)
  if panel is not None:
   h=panel.source;name=SourceName();name.head=Header(1,c.sizeof(name),h.adapter,h.id)
   if not u.DisplayConfigGetDeviceInfo(c.byref(name.head)):panel_name=name.name.casefold()
 except (OSError,RuntimeError):
  pass
 cb=c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
 u.GetMonitorInfoW.argtypes=(w.HANDLE,c.POINTER(MonitorInfo))
 u.EnumDisplayMonitors.argtypes=(w.HDC,c.POINTER(w.RECT),cb,w.LPARAM)
 panel_coords=[];primary_coords=[]
 @cb
 def find(hmon,dc,rect,param):
  info=MonitorInfo();info.size=c.sizeof(info)
  if u.GetMonitorInfoW(hmon,c.byref(info)):
   coords=(info.work.left,info.work.top)
   if info.flags&1:primary_coords.append(coords)
   if panel_name is not None and info.device.casefold()==panel_name:panel_coords.append(coords)
  return True
 u.EnumDisplayMonitors(None,None,find,0)
 return next(iter(panel_coords or primary_coords),None)

def loading_screen_bounds(*,external=False):
 u.GetMonitorInfoW.argtypes=(w.HANDLE,c.POINTER(MonitorInfo))
 if not external:
  u.MonitorFromPoint.argtypes=(w.POINT,U);u.MonitorFromPoint.restype=w.HANDLE
  mon=u.MonitorFromPoint(w.POINT(0,0),1)
  info=MonitorInfo();info.size=c.sizeof(info)
  if not mon or not u.GetMonitorInfoW(mon,c.byref(info)):return None
  return (info.rect.left,info.rect.top,info.rect.right,info.rect.bottom)
 try:
  targets=timing_targets('Console')
  if len(targets)!=1:return None
  name=targets[0][1].casefold()
 except (OSError,RuntimeError):return None
 # Match the GDI display name, not a CCD pixel coordinate. On mixed-DPI
 # setups the caller's coordinate space can otherwise select the Ally.
 cb=c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
 u.EnumDisplayMonitors.argtypes=(w.HDC,c.POINTER(w.RECT),cb,w.LPARAM)
 result=[]
 @cb
 def find(mon,dc,rect,param):
  info=MonitorInfo();info.size=c.sizeof(info)
  if u.GetMonitorInfoW(mon,c.byref(info)) and info.device.casefold()==name:
   result.append((info.rect.left,info.rect.top,info.rect.right,info.rect.bottom))
  return True
 u.EnumDisplayMonitors(None,None,find,0)
 return result[0] if len(result)==1 else None

def menu_client_height(hwnd):
 u.MonitorFromWindow.argtypes=(w.HWND,U);u.MonitorFromWindow.restype=w.HANDLE
 u.GetMonitorInfoW.argtypes=(w.HANDLE,c.POINTER(MonitorInfo))
 u.GetWindowRect.argtypes=(w.HWND,c.POINTER(w.RECT))
 u.GetClientRect.argtypes=(w.HWND,c.POINTER(w.RECT))
 info=MonitorInfo();info.size=c.sizeof(info)
 outer=w.RECT();inner=w.RECT()
 monitor=u.MonitorFromWindow(hwnd,2)
 if monitor and u.GetMonitorInfoW(monitor,c.byref(info)) and u.GetWindowRect(hwnd,c.byref(outer)) and u.GetClientRect(hwnd,c.byref(inner)):
  frame=(outer.bottom-outer.top)-(inner.bottom-inner.top)
  return max(1,info.work.bottom-info.work.top-max(frame,0)-4)
 return None

def put_menu_on_panel(hwnd):
 anchor=menu_left_anchor()
 if anchor is None:return False
 u.SetWindowPos.argtypes=(w.HWND,w.HWND,I,I,I,I,U)
 return bool(u.SetWindowPos(hwnd,None,*anchor,0,0,0x0015))


# DEVMODEW: 220-byte documented Win32 display record (no driver-extra bytes).
class DevMode(c.Union):
 _fields_=[('raw',c.c_ubyte*220),('align',U)]
 def get(self,offset,kind=U):return kind.from_buffer(self,offset).value
 def put(self,offset,value,kind=U):kind.from_buffer(self,offset).value=value
 def timing(self):return self.get(172),self.get(176),self.get(184)

def enum_mode(name,index):
 u.EnumDisplaySettingsExW.argtypes=(w.LPCWSTR,U,c.POINTER(DevMode),U)
 u.EnumDisplaySettingsExW.restype=w.BOOL
 d=DevMode();d.put(68,c.sizeof(d),S)
 return d if u.EnumDisplaySettingsExW(name,index,c.byref(d),0) else None

def change_mode(name,mode,check=False):
 u.ChangeDisplaySettingsExW.argtypes=(w.LPCWSTR,c.POINTER(DevMode),w.HWND,U,w.LPVOID)
 u.ChangeDisplaySettingsExW.restype=I
 d=DevMode.from_buffer_copy(bytes(mode))
 d.put(72, d.get(72)&0x007c0000)
 code=u.ChangeDisplaySettingsExW(name,c.byref(d),None,2 if check else 0,None)
 if code:raise OSError(code,'Windows rejected this resolution and refresh rate')

def primary_external():
 paths,modes=query()
 found=[]
 for key,p in active_by_key(paths).items():
  idx=p.source.index
  dev=identify(p)
  if idx<len(modes) and modes[idx].kind==1 and origin(modes[idx])==[0,0]:
   if is_panel(dev):return None
   h=p.source;s=SourceName();s.head=Header(1,c.sizeof(s),h.adapter,h.id)
   if u.DisplayConfigGetDeviceInfo(c.byref(s.head)):return None
   found.append((key,s.name,dev['name']))
 return found[0] if len(found)==1 else None

def timing_targets(mode,live=None):
 paths,modes=live or query()
 active=active_by_key(paths)
 if mode in ('TV','Console'):
  mirrored=pair_is_duplicated(paths) and console_pair(devices(paths))
  if mirrored:keys=[mirrored[0]]
  elif mode=='TV':keys=sorted(active,key=lambda key:(is_panel(identify(active[key])),identify(active[key])['name'].casefold(),key))
  else:
   keys=[key for key,p in active.items() if not is_panel(identify(p)) and not identify(p).get('is_hmd')]
   if len(keys)!=1:return []
 elif mode=='Handheld':keys=[key for key,p in active.items() if is_panel(identify(p))]
 elif mode in (None,'PC'):keys=sorted(active,key=lambda key: (not is_panel(identify(active[key])),identify(active[key])['name'].casefold(),key))
 else:return []
 result=[];seen=set()
 for key in keys:
  p=active[key];h=p.source;s=SourceName();s.head=Header(1,c.sizeof(s),h.adapter,h.id)
  if u.DisplayConfigGetDeviceInfo(c.byref(s.head)) or not s.name or s.name in seen:continue
  shared=tuple(sorted(other for other,q in active.items() if source_key(q)==source_key(p)))
  label='Both displays (Duplicate)' if len(shared)>1 else identify(p)['name']
  result.append((key,s.name,label,shared));seen.add(s.name)
 return result

def timing_topology(live):
 # Track physical displays and clone groups, not source IDs Windows can
 # reassign during a legitimate mode change.
 active=active_by_key(live[0])
 return frozenset(frozenset(k for k,q in active.items() if source_key(q)==source_key(p)) for p in active.values())

def resolution_choices(device):
 current=enum_mode(device,0xffffffff)
 if current is None:raise RuntimeError('Windows could not read the current display timing.')
 options={}
 for i in range(4096):
  mode=enum_mode(device,i)
  if mode is None:break
  x,y,hz=mode.timing()
  if min(x,y)<480 or not 23<=hz<=480 or mode.get(168)!=current.get(168) or mode.get(180)&2:continue
  if mode.timing()==current.timing() or mode.timing() in options:continue
  try:change_mode(device,mode,True)
  except OSError:continue
  options[mode.timing()]=mode
 xy=current.timing()[:2]
 return current,[options[t] for t in sorted(options,key=lambda t:(t[:2]!=xy,-t[0]*t[1],-t[2],t[0],t[1]))]

def monitor_profile_id(device, peers):
 """Identify a monitor across ports only when it exposes an unambiguous EDID serial."""
 import winreg
 def serial(dev):
  key=dev['key'].split('#')
  if len(key)!=4 or not key[0].endswith(r'\display'):return None
  try:
   with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Enum\DISPLAY'+'\\'+key[1]+'\\'+key[2]+r'\Device Parameters') as reg:
    edid,_=winreg.QueryValueEx(reg,'EDID')
  except OSError:return None
  if not isinstance(edid,bytes) or len(edid)<128 or edid[:8]!=bytes.fromhex('00ffffffffffff00') or sum(edid[:128])%256:return None
  for offset in (54,72,90,108):
   desc=edid[offset:offset+18]
   if desc[:5]!=b'\x00\x00\x00\xff\x00':continue
   val=desc[5:].split(b'\n',1)[0].strip(b'\x00 ')
   if len(val)>=3 and all(32<=x<127 for x in val) and len(set(val))>1:
    return edid[8:12].hex()+':text:'+val.hex()
  val=int.from_bytes(edid[12:16],'little')
  if val not in (0,1,0xffffffff):return edid[8:12].hex()+':number:'+str(val)
 id_=serial(device)
 if id_ and sum(serial(other)==id_ for other in peers.values())==1:return 'edid:'+id_
 return 'path:'+device['key']

def pick_projection_timing(choice,options,current,recommended):
 """Prefer the saved tuple; otherwise match the preferred signal, not max Hz."""
 options=set(options)|{current}
 if choice is not None and choice in options:return choice
 if not recommended:return current
 x,y,hz=recommended
 at_size=[t for t in options if t[:2]==(x,y)]
 if not at_size:return current
 if hz is None:
  return current if current[:2]==(x,y) else min(at_size,key=lambda t:(abs(t[2]-current[2]),t[2]))
 close=[t for t in at_size if abs(hz-t[2])<=1.01]
 if not close:
  return current if current[:2]==(x,y) else min(at_size,key=lambda t:(abs(t[2]-hz),t[2]))
 return min(close,key=lambda t:(abs(t[2]-hz),t!=current,t[2]))

def projection_timing_option(key,name,choice=None,live=None):
 path=active_by_key((live or query())[0]).get(key)
 current=enum_mode(name,0xffffffff)
 if path is None or current is None:return None
 try:rec=preferred_mode(path)
 except OSError:rec=None
 modes={current.timing():current}
 if choice==current.timing() or (not choice and (not rec or (current.timing()[:2]==rec[:2] and (rec[2] is None or abs(current.timing()[2]-rec[2])<.02)))):
  return current
 for i in range(4096):
  mode=enum_mode(name,i)
  if mode is None:break
  t=mode.timing()
  if (t==choice or (rec and t[:2]==rec[:2])) and 23<=t[2]<=480 and mode.get(168)==current.get(168) and not mode.get(180)&2:
   modes.setdefault(t,mode)
 selected=pick_projection_timing(choice,modes,current.timing(),rec)
 return modes[selected]

def apply_projection_timing(key,saved,live):
 # Call after Extend activates. Re-resolve the Windows source and verify it
 # again after setting a timing; source names can change when a dock reconnects.
 layout_before=timing_topology(live)
 target=next((t for t in timing_targets('TV',live) if t[0]==key and len(t[3])==1),None)
 if not target:return
 for wanted in dict.fromkeys((saved,None)):
  choice=projection_timing_option(key,target[1],wanted,live)
  if choice is None:return
  current=enum_mode(target[1],0xffffffff)
  if current and current.timing()==choice.timing():return
  snapshot=pack(*live)
  try:change_mode(target[1],choice,True)
  except OSError:continue
  try:
   change_mode(target[1],choice)
   after=query()
   observed=next((t for t in timing_targets('TV',after) if t[0]==key and len(t[3])==1),None)
   actual=enum_mode(observed[1],0xffffffff) if observed else None
   if timing_topology(after)==layout_before and actual and actual.timing()==choice.timing():return
  except (OSError,RuntimeError):pass
  # A failed attempt must leave the known-good Extend layout intact.
  activate(*restore(snapshot),True)
  live=query()
  target=next((t for t in timing_targets('TV',live) if t[0]==key and len(t[3])==1),None)
  if not target:raise RuntimeError('The monitor disconnected while applying its display settings.')
