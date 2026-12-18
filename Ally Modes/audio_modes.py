
import ctypes as c, uuid, winreg, re, time
from ctypes import wintypes as w
ole=c.WinDLL('ole32')
p=c.c_void_p; ui=c.c_uint32; i=c.c_int32
class Guid(c.Structure):_fields_=[('data',c.c_ubyte*16)]
def guid(s):return Guid.from_buffer_copy(uuid.UUID(s).bytes_le)
ole.CoInitializeEx.argtypes=(p,ui); ole.CoInitializeEx.restype=i
ole.CoCreateInstance.argtypes=(c.POINTER(Guid),p,ui,c.POINTER(Guid),c.POINTER(p));ole.CoCreateInstance.restype=i
ole.CoTaskMemFree.argtypes=(p,);ole.CoTaskMemFree.restype=None
ole.CoUninitialize.argtypes=();ole.CoUninitialize.restype=None
def test(h): 
 if h<0:raise OSError('Windows audio error 0x%08X'%(h&0xffffffff))
def v(obj,num,ret,*types):
 t=c.cast(obj,c.POINTER(c.POINTER(p))).contents
 return c.WINFUNCTYPE(ret,p,*types)(t[num])
def create(cls,iid):
 out=p();test(ole.CoCreateInstance(c.byref(guid(cls)),None,23,c.byref(guid(iid)),c.byref(out)));return out
def release(obj):v(obj,2,ui)(obj)
def devid(obj):
 buf=p();test(v(obj,5,i,c.POINTER(p))(obj,c.byref(buf)))
 try:return c.wstring_at(buf)
 finally:ole.CoTaskMemFree(buf)
def friendly(d):
 path=r'SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render'+ '\\'+d.rsplit('.',1)[-1]+r'\Properties'
 try:
  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,path) as k:return winreg.QueryValueEx(k,'{a45c254e-df1c-4efd-8020-67d146a850e0},14')[0]
 except OSError:return ''

class PropertyKey(c.Structure):_fields_=[('fmtid',Guid),('pid',ui)]
class Variant(c.Structure):_fields_=[('type',c.c_uint16),('r1',c.c_uint16),('r2',c.c_uint16),('r3',c.c_uint16),('val',p),('extra',p)]
ole.PropVariantClear.argtypes=(c.POINTER(Variant),)
ole.PropVariantClear.restype=i
def read_name(obj):
 store=p();test(v(obj,4,i,ui,c.POINTER(p))(obj,0,c.byref(store)))
 try:
  data=Variant(); key=PropertyKey(guid('a45c254e-df1c-4efd-8020-67d146a850e0'),14)
  test(v(store,5,i,c.POINTER(PropertyKey),c.POINTER(Variant))(store,c.byref(key),c.byref(data)))
  try:return c.wstring_at(data.val) if data.type==31 and data.val else ''
  finally:ole.PropVariantClear(c.byref(data))
 finally:release(store)
def inspect():
 hr=ole.CoInitializeEx(None,2);test(hr); en=None
 try:
  en=create('bcde0395-e52f-467c-8e3d-c4579291692e','a95664d2-9614-4f35-a746-de8db63617e6')
  col=p();test(v(en,3,i,i,ui,c.POINTER(p))(en,0,1,c.byref(col)))
  try:
   n=ui();test(v(col,3,i,c.POINTER(ui))(col,c.byref(n)))
   ids={}
   for j in range(n.value):
    obj=p();test(v(col,4,i,ui,c.POINTER(p))(col,j,c.byref(obj)))
    try:ids[devid(obj)]=read_name(obj)
    finally:release(obj)
  finally:release(col)
  roles=[]
  for role in range(3):
   obj=p()
   if v(en,4,i,i,i,c.POINTER(p))(en,0,role,c.byref(obj))<0:roles.append(None);continue
   try:roles.append(devid(obj))
   finally:release(obj)
  return ids,roles
 finally:
  if en:release(en)
  ole.CoUninitialize()
def set_roles(ids):
 active,_=inspect()
 if not all(d in active for d in ids if d):raise RuntimeError('Requested audio output is not available.')
 test(ole.CoInitializeEx(None,2)); q=None
 try:
  q=create('870af99c-171d-4f9e-af0d-e63df40c2bc9','f8679f50-850a-41cf-9c72-430f290290c8')
  for i0,d in enumerate(ids):
   if d:test(v(q,13,i,w.LPCWSTR,i)(q,d,i0))
 finally:
  if q:release(q)
  ole.CoUninitialize()
 if any(b and a!=b for a,b in zip(inspect()[1],ids)):raise RuntimeError('Windows did not confirm the audio change.')
def norm(x):return re.sub('[^a-z0-9]','',x.casefold())
def display_audio(active,excluded_ids,monitor):
 # Require a unique display-name match, not merely the only digital output.
 wanted=norm(monitor)
 if len(wanted)<4 or wanted=='unnameddisplay':return None
 matches=[]
 for key,name in active.items():
  if key in excluded_ids:continue
  if not re.search(r'HDMI|DisplayPort|Display Audio|High Definition Audio',name,re.I):continue
  prefix=re.sub(r'^\s*\d+\s*-\s*','',name.split(' (',1)[0])
  if norm(prefix)==wanted or norm(name)==wanted:matches.append(key)
 return matches[0] if len(matches)==1 else None



def endpoint_volume(endpoint, level=None):
 # Use the endpoint directly so the speakers are never raised by mistake.
 test(ole.CoInitializeEx(None,2)); en=obj=volume=None
 try:
  en=create('bcde0395-e52f-467c-8e3d-c4579291692e','a95664d2-9614-4f35-a746-de8db63617e6')
  obj=p();test(v(en,5,i,w.LPCWSTR,c.POINTER(p))(en,endpoint,c.byref(obj)))
  volume=p();iid=guid('5cdf2c82-841e-4546-9722-0cf74078229a')
  test(v(obj,3,i,c.POINTER(Guid),ui,p,c.POINTER(p))(obj,c.byref(iid),23,None,c.byref(volume)))
  if level is not None:test(v(volume,7,i,c.c_float,p)(volume,level,None))
  current=c.c_float()
  test(v(volume,9,i,c.POINTER(c.c_float))(volume,c.byref(current)))
  return current.value
 finally:
  for ref in (volume,obj,en):
   if ref:release(ref)
  ole.CoUninitialize()


def find_oculus_output(active):
 matches=[key for key,name in active.items()
          if re.search(r'\bOculus Virtual Audio Device\b',name,re.I)]
 return matches[0] if len(matches)==1 else None


class OculusVRAudio:
 def __init__(self):
  _,self.before=inspect()
  self.endpoint=None
  self.volume=None

 def apply(self):
  endpoint=None
  for attempt in range(11):
   active,_=inspect()
   endpoint=find_oculus_output(active)
   if endpoint:break
   if attempt<10:time.sleep(.5)
  if not endpoint:raise RuntimeError('Oculus Virtual Audio Device is unavailable; audio was not changed.')
  self.volume=endpoint_volume(endpoint)
  self.endpoint=endpoint
  try:
   if abs(endpoint_volume(endpoint,1.0)-1.0)>.001:
    raise RuntimeError('Windows did not confirm the Oculus volume.')
   set_roles([endpoint]*3)
  except Exception:
   self.restore()
   raise

 def restore(self):
  endpoint=self.endpoint
  if not endpoint:return
  self.endpoint=None
  active,current=inspect()
  # Leave alone roles the user or runtime has already moved somewhere else.
  roles=[old if now==endpoint and old in active and old!=now else None
         for old,now in zip(self.before,current)]
  try:
   if any(roles):set_roles(roles)
  finally:
   if endpoint in active and self.volume<.999 and endpoint_volume(endpoint)>=.999:
    endpoint_volume(endpoint,self.volume)
