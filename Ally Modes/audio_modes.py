
import ctypes as c, uuid, winreg, re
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

