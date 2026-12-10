import os
from pathlib import Path
from ctypes import wintypes as wt

import ctypes as c
from ctypes import wintypes as w
import tkinter as tk

PALETTES={
    'Dark':dict(BG='#171717',TILE='#272727',EDGE='#393939',FG='#f7f7f7',
                MUTED='#bdbdbd',RED='#ff3438',HOVER='#343434',DISABLED='#909090',
                PRIMARY='#4a2627',PRESS='#623234',WARNING='#ffb98e',READY_GREEN='#8bd49c',READY_RED='#ff9b9f',SELECTION='#633238'),
    'Day':dict(BG='#d4d5d8',TILE='#e2e3e5',EDGE='#a1a3ab',FG='#202124',
               MUTED='#4a4e57',RED='#a3232c',HOVER='#c5c7cd',DISABLED='#686d77',
               PRIMARY='#dfc6ca',PRESS='#d2afb5',WARNING='#8b3317',READY_GREEN='#205c31',READY_RED='#891f2a',SELECTION='#dcc0c5'),
}

def set_scheme(name):
    global SCHEME
    SCHEME=name if isinstance(name,str) and name in PALETTES else 'Dark'
    globals().update(PALETTES[SCHEME])

set_scheme('Dark')
FACE='Segoe UI'
WIDTH=408
PANEL_HEIGHT=460

def panel_height(window,desired=PANEL_HEIGHT):
    try:
        import display_modes
        u=display_modes.u
        u.GetParent.argtypes=(wt.HWND,);u.GetParent.restype=wt.HWND
        hwnd=window.winfo_id()
        work=display_modes.menu_client_height(u.GetParent(hwnd) or hwnd)
        if work:return min(desired,work)
    except (OSError,AttributeError,TypeError,tk.TclError):pass
    return desired

# Mode accents echo the existing icons: teal, blue, violet and copper.
_MODE_COLORS={
    'Dark':{'Handheld':('#222e30','#2a3d40'),'PC':('#242c38','#2e3b4d'),
            'Console':('#2e2838','#3b3248'),'TV':('#342a26','#41342d')},
    'Day':{'Handheld':('#d3e0de','#c1d3d0'),'PC':('#d5deed','#c4d1e5'),
           'Console':('#e0d8e9','#d1c5df'),'TV':('#e7dcd3','#dccbbe')},
}

def mode_colors(mode):
    return _MODE_COLORS[SCHEME][mode]

class ModeTile(tk.Frame):
    # A painted rounded edge with real Tk buttons inside for keyboard access.
    def __init__(self,parent,mode):
        super().__init__(parent,bg=BG)
        self.mode=mode
        self.selected=False
        self.outline=tk.Canvas(self,bg=BG,bd=0,highlightthickness=0,takefocus=False)
        self.outline.place(x=0,y=0,relwidth=1,relheight=1)
        self.shape=self.outline.create_polygon(0,0,0,0,0,0,smooth=True,splinesteps=18,width=2)
        self.outline.bind('<Configure>',lambda event:self.repaint(event.width,event.height))
        self.repaint()

    def repaint(self,width=None,height=None):
        width=self.outline.winfo_width() if width is None else width
        height=self.outline.winfo_height() if height is None else height
        self.outline.coords(self.shape,*self.path(width,height))
        self.outline.itemconfigure(self.shape,fill=mode_colors(self.mode)[0],outline=RED if self.selected else EDGE)
        self.outline.configure(bg=BG)

    @staticmethod
    def path(width,height):
        x=y=1
        right,bottom=max(1,width-2),max(1,height-2)
        r=min(15,(right-x)/2,(bottom-y)/2)
        return (x+r,y, right-r,y, right-r,y, right,y, right,y+r,
                right,y+r, right,bottom-r, right,bottom-r, right,bottom,
                right-r,bottom, right-r,bottom, x+r,bottom, x+r,bottom,
                x,bottom, x,bottom-r, x,bottom-r, x,y+r, x,y+r, x,y, x+r,y)


def rounded(widget,radius=8):
    # Clip the real Windows child control, keeping Tk's focus, bindings,
    # context menu and keyboard semantics rather than simulating a button.
    u=c.WinDLL('user32',use_last_error=True)
    g=c.WinDLL('gdi32',use_last_error=True)
    u.SetWindowRgn.argtypes=(w.HWND,w.HANDLE,w.BOOL)
    u.SetWindowRgn.restype=c.c_int
    g.CreateRoundRectRgn.argtypes=(c.c_int,)*6
    g.CreateRoundRectRgn.restype=w.HANDLE
    g.DeleteObject.argtypes=(w.HANDLE,)
    def shape(_=None):
        width,height=widget.winfo_width(),widget.winfo_height()
        if min(width,height)<5:return
        diameter=max(2,min(round(radius*2*float(widget.tk.call('tk','scaling'))/(4/3)),height-2,width-2))
        region=g.CreateRoundRectRgn(0,0,width+1,height+1,diameter,diameter)
        if region and not u.SetWindowRgn(widget.winfo_id(),region,True):
            g.DeleteObject(region)
    def schedule(_=None):
        if not getattr(widget,'_round_pending',False):
            widget._round_pending=True
            def refresh():
                widget._round_pending=False
                if widget.winfo_exists():shape()
            widget.after_idle(refresh)
    widget._round_refresh=shape
    widget.bind('<Configure>',schedule,add='+')
    widget.bind('<Map>',schedule,add='+')
    return widget

def button(parent,text,command,*,primary=False,plain=False,**opts):
    default=dict(font=(FACE,10),bg=PRIMARY if primary else TILE,fg=FG,
                 activebackground=PRESS if primary else HOVER,activeforeground=FG,
                 disabledforeground=DISABLED,bd=0,relief='flat',highlightthickness=1,
                 highlightbackground=RED if primary else EDGE,highlightcolor=RED,
                 padx=10,pady=5,cursor='hand2',takefocus=True)
    if plain:default.update(bg=BG,activebackground=BG,highlightbackground=BG,highlightcolor=MUTED)
    default.update(opts)
    b=tk.Button(parent,text=text,command=command,**default)
    b.bind('<Return>',lambda _:b.invoke())
    return b if plain else rounded(b)

# Monochrome 16x16 glyphs. Use one palette-aware bitmap per heading.
_SECTION_GLYPHS={
    'mode':(0x0000,0x0000,0x1ff8,0x300c,0x6006,0x4182,0xc183,0x41e2,
            0x4372,0x4002,0x4002,0x6006,0x3ffc,0x0000,0x0000,0x0000),
    'display':(0x0000,0x0000,0x7ffe,0x4002,0x4002,0x4002,0x4002,0x4002,
               0x4002,0x7ffe,0x0180,0x0180,0x0ff0,0x0ff0,0x0000,0x0000),
    'audio':(0x0000,0x0000,0x0040,0x0860,0x1070,0x243e,0x483e,0x483e,
             0x483e,0x483e,0x243e,0x1070,0x0860,0x0040,0x0000,0x0000),
    'gamepad':(0x0000,0x0000,0x0000,0x0000,0x1ff8,0x300c,0x2444,0x6226,
               0x4fa2,0x6226,0x300c,0x1c38,0x07e0,0x0000,0x0000,0x0000),
}

def _set_heading_icon(widget):
    rows=_SECTION_GLYPHS[widget.section_icon_key]
    icon=tk.PhotoImage(master=widget,width=16,height=16)
    for y,row in enumerate(rows):
        for x in range(16):
            if row & (1 << x):icon.put(FG,to=(x,y))
    widget.section_icon=icon
    widget.configure(image=widget.section_icon,compound='left',text='  '+widget.section_text)

def settings_gear(widget,side):
    """Draw a palette-aware gear at the existing header's pixel height."""
    import base64,math,struct,zlib
    fg=bytes.fromhex(FG[1:])
    pixels=bytearray()
    samples=(.125,.375,.625,.875)
    for y in range(side):
        pixels.append(0)
        for x in range(side):
            filled=0
            for yy in samples:
                for xx in samples:
                    dx,dy=(2*(x+xx)/side-1)/.56,(2*(y+yy)/side-1)/.56
                    radius=math.hypot(dx,dy)
                    notch=abs((math.atan2(dy,dx)*4/math.pi+.5)%1-.5)
                    edge=.73+.27*max(0,min(1,(.30-notch)/.14))
                    if .34<=radius<=edge:filled+=1
            pixels.extend(fg)
            pixels.append(round(255*filled/16))
    def chunk(tag,data):
        return (struct.pack('>I',len(data))+tag+data+
                struct.pack('>I',zlib.crc32(tag+data)))
    png=(bytes.fromhex('89504e470d0a1a0a')+
         chunk(b'IHDR',struct.pack('>IIBBBBB',side,side,8,6,0,0,0))+
         chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b''))
    widget._gear_image=tk.PhotoImage(master=widget,data=base64.b64encode(png),format='png')
    widget.configure(image=widget._gear_image,pady=0)


def heading(parent,text,key,size=10):
    widget=label(parent,text,font=(FACE,size,'bold'))
    widget.section_icon_key=key
    widget.section_text=text
    _set_heading_icon(widget)
    return widget

def checkbox(parent,text,variable,*,enabled=True):
    # Keep a native focusable checkbutton; draw only its small indicator.
    side=16
    def icon(checked):
        img=tk.PhotoImage(master=parent,width=side,height=side)
        edge=('#999999' if SCHEME=='Dark' else '#666b75') if enabled else DISABLED
        fill=('#62ccf6' if SCHEME=='Dark' else '#9addf5') if checked and enabled else TILE
        for y in range(side):
            inset=(4,2,1,1,0)[min(y,side-1-y,4)]
            img.put(edge,to=(inset,y,side-inset,y+1))
            if 0<y<side-1:
                inner=max(inset+1,(4,2,1,1,0)[min(y-1,side-2-y,4)])
                img.put(fill,to=(inner,y,side-inner,y+1))
        if checked:
            for x,y in ((4,8),(5,9),(6,10),(7,9),(8,8),(9,7),(10,6),(11,5)):
                img.put('#172629',to=(x,y,x+1,y+2))
        return img
    off,on=icon(False),icon(True)
    w=tk.Checkbutton(parent,text=' '+text,variable=variable,indicatoron=False,
                     image=off,selectimage=on,compound='left',anchor='w',
                     font=(FACE,10),bg=BG,fg=FG,activebackground=BG,activeforeground=FG,
                     selectcolor=BG,disabledforeground=DISABLED,relief='flat',offrelief='flat',
                     overrelief='flat',bd=0,highlightthickness=1,highlightbackground=BG,
                     highlightcolor=EDGE,padx=0,pady=1,cursor='hand2' if enabled else 'arrow',
                     takefocus=enabled,state='normal' if enabled else 'disabled')
    w.indicators=(off,on)
    w.bind('<Return>',lambda _:w.invoke())
    return w


def label(parent,text='',*,muted=False,**opts):
    default=dict(font=(FACE,10),bg=BG,fg=MUTED if muted else FG,anchor='w',justify='left')
    default.update(opts)
    return tk.Label(parent,text=text,**default)

def dark_titlebar(win):
    try:
        u=c.WinDLL('user32');dw=c.WinDLL('dwmapi')
        u.GetParent.argtypes=(w.HWND,);u.GetParent.restype=w.HWND
        hwnd=u.GetParent(win.winfo_id()) or win.winfo_id()
        dw.DwmSetWindowAttribute.argtypes=(w.HWND,w.DWORD,c.c_void_p,w.DWORD)
        def bgr(hex_color):
            r,g,b=bytes.fromhex(hex_color[1:])
            return r|(g<<8)|(b<<16)
        for attr,val in ((20,int(SCHEME=='Dark')),(33,2),(35,bgr(BG)),(36,bgr(FG))):
            data=w.DWORD(val);dw.DwmSetWindowAttribute(hwnd,attr,c.byref(data),c.sizeof(data))
    except (OSError,AttributeError):
        pass

def recolor(widget, old):
    swaps={old[key].lower():value for key,value in PALETTES[SCHEME].items()}
    def visit(w):
        changes={}
        keys=w.keys()
        for prop in ('background','foreground','activebackground','activeforeground',
                     'disabledforeground','highlightbackground','highlightcolor',
                     'selectbackground','selectforeground','selectcolor','troughcolor'):
            if prop in keys:
                current=str(w.cget(prop)).lower()
                if current in swaps:changes[prop]=swaps[current]
        if changes:w.configure(**changes)
        if hasattr(w,"section_icon_key"):_set_heading_icon(w)
        for child in w.winfo_children():visit(child)
    visit(widget)


class _SettingsPage(tk.Frame):
    """A settings subpage in the shared window, not a new top-level window."""
    def __init__(self,stack,title):
        super().__init__(stack.body,bg=BG,padx=2,pady=4)
        self._settings_stack=stack
        self._title=title

    def title(self):
        return self._title

    def transient(self,*_):
        pass

    def protocol(self,name,callback):
        # The only protocol used by these pages is WM_DELETE_WINDOW.
        # The shared window owns that protocol and its Back action.
        pass

    def grab_set(self):
        if self._settings_stack.window.winfo_viewable():
            self._settings_stack.window.grab_set()

    def destroy(self):
        stack=self._settings_stack
        stack.pop(self)
        super().destroy()


def _windows_animations_enabled():
    """Respect the Windows animation preference (SPI_GETCLIENTAREAANIMATION)."""
    try:
        fn=c.WinDLL('user32').SystemParametersInfoW
        fn.argtypes=(wt.UINT,wt.UINT,c.c_void_p,wt.UINT)
        fn.restype=wt.BOOL
        enabled=wt.BOOL()
        return bool(fn(0x1042,0,c.byref(enabled),0) and enabled.value)
    except (OSError,AttributeError):
        return False


def capture_settings_transition(region):
    """Capture only the app's own client pixels before changing pages."""
    window=region.winfo_toplevel()
    if not region.winfo_viewable() or not _windows_animations_enabled():return None
    fade=getattr(window,'_settings_fade',None)
    try:
        if fade is None:
            fade=_SettingsFade(window)
            window._settings_fade=fade
        # Flush pending geometry from rapid Back clicks before taking the snapshot.
        window.update_idletasks()
        return fade if region.winfo_viewable() and fade.capture(region) else None
    except (OSError,AttributeError,tk.TclError):
        if fade is not None:fade.stop()
        return None


class _SettingsFade:
    """A short-lived color layer over changed content; the app itself stays opaque."""
    def __init__(self,window):
        self.window=window
        self.timer=None
        self.hwnd=None
        self.size=None
        self.bitmap=None
        self.alpha=0
        self.owner=None
        self.shade_class=None
        self.shade_brush=None
        self.shade_instance=None
        self.back_pending=False
        for event in ('<Unmap>','<Destroy>'):
            window.bind(event,self.stop,add='+')
        window.bind('<Configure>',self.repositioned,add='+')
        u=c.WinDLL('user32',use_last_error=True)
        g=c.WinDLL('gdi32',use_last_error=True)
        H,I=wt.HANDLE,c.c_int
        def bind(dll,name,out,*args):
            fn=getattr(dll,name)
            fn.argtypes=args
            fn.restype=out
            return fn
        self.ancestor=bind(u,'GetAncestor',H,H,wt.UINT)
        self.create=bind(u,'CreateWindowExW',H,wt.DWORD,wt.LPCWSTR,wt.LPCWSTR,wt.DWORD,
                         I,I,I,I,H,H,H,c.c_void_p)
        self.destroy=bind(u,'DestroyWindow',wt.BOOL,H)
        self.getdc=bind(u,'GetDC',H,H)
        self.release_dc=bind(u,'ReleaseDC',I,H,H)
        self.compatible_dc=bind(g,'CreateCompatibleDC',H,H)
        self.compatible_bitmap=bind(g,'CreateCompatibleBitmap',H,H,I,I)
        self.select=bind(g,'SelectObject',H,H,H)
        self.print_client=bind(u,'PrintWindow',wt.BOOL,H,H,wt.UINT)
        self.delete_dc=bind(g,'DeleteDC',wt.BOOL,H)
        self.delete=bind(g,'DeleteObject',wt.BOOL,H)
        self.layer_alpha=bind(u,'SetLayeredWindowAttributes',wt.BOOL,H,wt.DWORD,c.c_ubyte,wt.DWORD)
        self.image=bind(u,'SendMessageW',c.c_ssize_t,H,wt.UINT,wt.WPARAM,wt.LPARAM)
        self.blit=bind(g,'BitBlt',wt.BOOL,H,I,I,I,I,H,I,I,wt.DWORD)
        self.update_window=bind(u,'UpdateWindow',wt.BOOL,H)
        self.show=bind(u,'SetWindowPos',wt.BOOL,H,H,I,I,I,I,wt.UINT)
        self.solid_brush=bind(g,'CreateSolidBrush',H,wt.DWORD)
        self.fill=bind(u,'FillRect',I,H,c.POINTER(wt.RECT),H)
        self.get_pixel=bind(g,'GetPixel',wt.DWORD,H,I,I)
        self.make_region=bind(g,'CreateRectRgn',H,I,I,I,I)
        self.set_region=bind(u,'SetWindowRgn',I,H,H,wt.BOOL)
        class SolidWindowClass(c.Structure):
            _fields_=[('style',wt.UINT),('wndproc',c.c_void_p),('cls_extra',I),('wnd_extra',I),
                      ('instance',H),('icon',H),('cursor',H),('background',H),
                      ('menu_name',wt.LPCWSTR),('class_name',wt.LPCWSTR)]
        self.solid_class=SolidWindowClass
        self.register=bind(u,'RegisterClassW',wt.WORD,c.POINTER(SolidWindowClass))
        self.unregister=bind(u,'UnregisterClassW',wt.BOOL,wt.LPCWSTR,H)
        self.default_proc=c.cast(u.DefWindowProcW,c.c_void_p)
        self.module=bind(c.WinDLL('kernel32',use_last_error=True),'GetModuleHandleW',H,wt.LPCWSTR)

    def repositioned(self,event):
        if event.widget is not self.window or not self.hwnd:return
        wx,wy,ww,wh=self.root_rect()
        old_x,old_y,old_w,old_h=self.owner_rect
        if (wx,wy)!=(old_x,old_y):
            self.stop()
            return
        if (ww,wh)==(old_w,old_h):return
        # Keep the transition if the content refits, but never paint outside the app.
        x,y,width,height=self.size
        visible=(min(width,ww-(x-wx)),min(height,wh-(y-wy)))
        if min(visible)<1:
            self.stop()
            return
        clip=self.make_region(0,0,*visible)
        if not clip or not self.set_region(self.hwnd,clip,True):
            if clip:self.delete(clip)
            self.stop()
            return
        self.owner_rect=(wx,wy,ww,wh)

    def root_rect(self):
        return (self.window.winfo_rootx(),self.window.winfo_rooty(),
                self.window.winfo_width(),self.window.winfo_height())

    def stop(self,event=None):
        if event is not None and event.widget is not self.window:return
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer=None
        if self.hwnd:
            # A static control can copy a bitmap that contains alpha; free either handle.
            selected=self.image(self.hwnd,0x0172,0,0) if self.bitmap else None
            self.destroy(self.hwnd)
            if selected and selected!=self.bitmap:self.delete(selected)
            self.hwnd=None
        if self.bitmap:self.delete(self.bitmap)
        self.bitmap=None
        if self.shade_class:
            # Windows owns the brush once the class is registered.
            self.unregister(self.shade_class,self.shade_instance)
            self.shade_class=self.shade_brush=self.shade_instance=None
        self.back_pending=False
        self.alpha=0

    def capture(self,region):
        self.stop()
        x,y=region.winfo_rootx(),region.winfo_rooty()
        width,height=region.winfo_width(),region.winfo_height()
        self.owner_rect=self.root_rect()
        wx,wy,ww,wh=self.owner_rect
        ox,oy=x-wx,y-wy
        if width<3 or height<3 or min(ox,oy)<0 or ox+width>ww or oy+height>wh:
            return False
        self.owner=self.ancestor(self.window.winfo_id(),2)
        if not self.owner:return False
        screen=self.getdc(None)
        if not screen:return False
        source_dc=target_dc=source=crop=source_old=target_old=brush=None
        try:
            source_dc=self.compatible_dc(screen)
            target_dc=self.compatible_dc(screen)
            source=self.compatible_bitmap(screen,ww,wh)
            crop=self.compatible_bitmap(screen,width,height)
            if not all((source_dc,target_dc,source,crop)):return False
            source_old=self.select(source_dc,source)
            target_old=self.select(target_dc,crop)
            if not source_old or not target_old:return False
            color=int.from_bytes(bytes.fromhex(BG[1:]),'little')
            brush=self.solid_brush(color)
            if not brush:return False
            if not self.fill(source_dc,c.byref(wt.RECT(0,0,ww,wh)),brush):return False
            printed=self.print_client(self.owner,source_dc,1)
            samples=[self.get_pixel(source_dc,ox+px,oy+py)
                     for px,py in ((1,1),(width-2,1),(1,height-2),(width-2,height-2),(width//2,height//2))]
            blank=all(value==0xffffff for value in samples)
            if not printed or blank:
                # Win32 can return a white, unpainted frame during a page change.
                # Fade from the app's own background rather than showing that frame.
                if not self.fill(target_dc,c.byref(wt.RECT(0,0,width,height)),brush):return False
            elif not self.blit(target_dc,0,0,width,height,source_dc,ox,oy,0x00cc0020):return False
            self.bitmap=crop
        finally:
            if brush:self.delete(brush)
            if source_old:self.select(source_dc,source_old)
            if target_old:self.select(target_dc,target_old)
            if source:self.delete(source)
            if crop and crop!=self.bitmap:self.delete(crop)
            if source_dc:self.delete_dc(source_dc)
            if target_dc:self.delete_dc(target_dc)
            self.release_dc(None,screen)
        # Render the snapshot once in an owned, mouse-transparent static control.
        # Opacity-only ticks leave all subsequent blending to Windows.
        self.hwnd=self.create(0x080800a0,'Static','',0x8000020e,x,y,width,height,
                              self.owner,None,None,None)
        self.size=(x,y,width,height)
        if not self.hwnd:
            self.stop();return False
        self.image(self.hwnd,0x0172,0,self.bitmap)
        # Paint before revealing the native control; its default background is white.
        if not self.paint(0) or not self.show(self.hwnd,None,0,0,0,0,0x0053):
            self.stop();return False
        self.update_window(self.hwnd)
        if not self.paint(255):
            self.stop();return False
        return True

    def shade_back(self,region,change_page):
        """Dip to the app theme before swapping pages; no captured pixels on Back."""
        from time import monotonic
        self.stop()
        self.owner_rect=self.root_rect()
        self.size=(region.winfo_rootx(),region.winfo_rooty(),region.winfo_width(),region.winfo_height())
        wx,wy,ww,wh=self.owner_rect
        x,y,width,height=self.size
        if width<3 or height<3 or x<wx or y<wy or x+width>wx+ww or y+height>wy+wh:return False
        self.owner=self.ancestor(self.window.winfo_id(),2)
        if not self.owner:return False
        brush=self.solid_brush(int.from_bytes(bytes.fromhex(BG[1:]),'little'))
        if not brush:return False
        instance=self.module(None)
        name=f'AllyCompanionBackShade_{id(self):x}'
        wc=self.solid_class(0,self.default_proc,0,0,instance,None,None,brush,None,name)
        if not self.register(c.byref(wc)):
            self.delete(brush)
            return False
        self.shade_class,self.shade_brush,self.shade_instance=name,brush,instance
        self.hwnd=self.create(0x080800a0,name,'',0x80000000,x,y,width,height,
                              self.owner,None,instance,None)
        if not self.hwnd or not self.paint(0) or not self.show(self.hwnd,None,0,0,0,0,0x0053):
            self.stop();return False
        self.update_window(self.hwnd)
        self.back_pending=True
        started=monotonic()
        def step():
            self.timer=None
            fraction=min(1.,(monotonic()-started)/.14)
            smooth=fraction*fraction*(3-2*fraction)
            if not self.paint(round(255*smooth)):
                self.stop();change_page();return
            if fraction<1:
                self.timer=self.window.after(8,step)
                return
            try:
                change_page()
            except Exception:
                self.stop()
                raise
            self.back_pending=False
            self.animate()
        self.timer=self.window.after(8,step)
        return True

    def paint(self,opacity):
        self.alpha=opacity
        return self.layer_alpha(self.hwnd,0,opacity,2)

    def animate(self):
        from time import monotonic
        if not self.hwnd:return
        # Hold the outgoing pixels until Tk has drawn the newly mapped page.
        def begin():
            self.timer=None
            if not self.hwnd:return
            started=monotonic()
            def frame():
                self.timer=None
                progress=min(1.0,(monotonic()-started)/.38)
                eased=progress*progress*(3-2*progress)
                if progress>=1 or not self.paint(round(255*(1-eased))):
                    self.stop();return
                self.timer=self.window.after(8,frame)
            self.timer=self.window.after(8,frame)
        if self.timer is not None:self.window.after_cancel(self.timer)
        self.timer=self.window.after_idle(begin)


class SettingsMount(tk.Frame):
    def __init__(self,window,on_close,preferred_height):
        super().__init__(window,bg=BG,padx=12,pady=8)
        self.preferred_height=preferred_height
        self.window=window
        self.on_close=on_close
        self._closing_settings=False

    def title(self):
        return 'Companion settings'

    def geometry(self):
        return self.window.geometry()

    def destroy(self):
        self._closing_settings=True
        closing=getattr(self.window,'_app_closing',False)
        transition=None if closing or getattr(self.window,'_hiding_app',False) or self._settings_stack._swapping_back else capture_settings_transition(self)
        if not closing and self.window.grab_current()==self.window:
            self.window.grab_release()
        super().destroy()
        if not closing:self.on_close()
        if transition:transition.animate()


class SettingsStack:
    def __init__(self,mount):
        self.window=mount.window
        self.mount=mount
        mount._settings_stack=self
        self.pages=[]
        self._swapping_back=False
        self.section=None
        self.head=tk.Frame(mount,bg=BG)
        self.head.pack(fill='x',pady=(0,7))
        self.back=button(self.head,'Back',self.go_back,plain=True)
        self.title=label(self.head,'Settings',font=(FACE,15,'bold'))
        self.title.pack(side='left',fill='x',expand=True)
        self.tabs=tk.Frame(mount,bg=BG)
        self.tabs.pack(fill='x',pady=(0,7))
        self.wrap=tk.Frame(mount,bg=BG)
        self.wrap.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(self.wrap,bg=BG,borderwidth=0,highlightthickness=0)
        self.canvas.pack(side='left',fill='both',expand=True)
        self.scroll=tk.Scrollbar(self.wrap,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.body=tk.Frame(self.canvas,bg=BG)
        self.item=self.canvas.create_window((0,0),window=self.body,anchor='nw')
        self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfigure(self.item,width=e.width))
        self.body.bind('<Configure>',lambda e:self.canvas.configure(scrollregion=(0,0,e.width,e.height)))
        self.groups={}
        self.pills={}
        for col in range(2):self.tabs.columnconfigure(col,weight=1,uniform='settings')
        for i,name in enumerate(('General','Displays','Launchers','Devices')):
            self.groups[name]=tk.Frame(self.body,bg=BG)
            self.pills[name]=button(self.tabs,name,lambda n=name:self.select(n),padx=9,pady=6)
            self.pills[name].grid(row=i//2,column=i%2,sticky='nsew',
                                 padx=(0,3) if i%2==0 else (3,0),pady=(0,5))
        self.select('General')

    def escape(self,_=None):
        self.go_back()
        return 'break'

    def wheel(self,event):
        w=event.widget
        if isinstance(w,(tk.Listbox,tk.Text,tk.Entry)):return
        if self.scroll.winfo_manager():
            self.canvas.yview_scroll(-int(event.delta/120),'units')

    def select(self,name):
        if self.pages or name==self.section:return
        transition=capture_settings_transition(self.wrap) if self.section is not None else None
        self.section=name
        self.render()
        if transition:transition.animate()

    def page(self,title):
        return _SettingsPage(self,title)

    def push(self,page,width):
        transition=capture_settings_transition(self.mount)
        self.pages.append(page)
        self.render()
        if transition:transition.animate()

    def go_back(self):
        target=self.pages[-1] if self.pages else self.mount
        fade=getattr(self.window,'_settings_fade',None)
        if fade is not None and fade.back_pending:return
        def swap():
            if not target.winfo_exists():return
            if target is not (self.pages[-1] if self.pages else self.mount):return
            self._swapping_back=True
            try:target.destroy()
            finally:self._swapping_back=False
        if self.mount.winfo_viewable() and _windows_animations_enabled():
            try:
                if fade is None:
                    fade=_SettingsFade(self.window)
                    self.window._settings_fade=fade
                if fade.shade_back(self.mount,swap):return
            except (OSError,AttributeError,tk.TclError):
                if fade is not None:fade.stop()
        # Reduced motion or native overlay unavailable: swap directly, never
        # fall back to a screenshot for a Back action.
        swap()

    def pop(self,page):
        if page not in self.pages:return
        transition=capture_settings_transition(self.mount) if not (self.mount._closing_settings or self._swapping_back) else None
        self.pages.remove(page)
        page.pack_forget()
        if not self.mount._closing_settings:self.render()
        if transition:transition.animate()

    def render(self):
        self.scroll.pack_forget()
        for f in self.body.winfo_children():f.pack_forget()
        if self.pages:
            self.tabs.pack_forget()
            self.title.configure(text=self.pages[-1].title())
            self.back.pack(side='right',before=self.title,padx=(0,3))
            shown=self.pages[-1]
        else:
            self.back.pack(side='right',before=self.title,padx=(0,3))
            self.title.configure(text='Settings')
            self.tabs.pack(fill='x',pady=(0,7),before=self.wrap)
            shown=self.groups[self.section]
            for name,pill in self.pills.items():
                pill.configure(bg=PRIMARY if name==self.section else TILE,
                               activebackground=PRESS if name==self.section else HOVER,
                               highlightbackground=RED if name==self.section else EDGE)
        shown.pack(fill='x')
        self.canvas.yview_moveto(0)
        self.fit()

    def fit(self):
        self.window.update_idletasks()
        height=panel_height(self.window,self.mount.preferred_height)
        head=self.head.winfo_reqheight()+7
        tabs=(self.tabs.winfo_reqheight()+7) if not self.pages else 0
        available=max(55,height-head-tabs-16)
        needed=max(32,self.body.winfo_reqheight())
        self.canvas.configure(width=WIDTH-24,height=available)
        if needed>available:self.scroll.pack(side='right',fill='y',before=self.canvas)
        else:self.scroll.pack_forget()
        if self.mount.winfo_manager():
            self.window.geometry(f'{WIDTH}x{height}')


def dialog_for(parent,title):
    current=parent
    while current is not None:
        stack=getattr(current,'_settings_stack',None)
        if stack is not None:
            return stack.page(title)
        current=getattr(current,'master',None)
    dialog=tk.Toplevel(parent)
    dialog.withdraw()
    dialog.title(title)
    dialog.transient(parent)
    dialog.configure(bg=BG,padx=12,pady=10)
    dialog.resizable(False,False)
    dialog.bind('<Escape>',lambda _:dialog.destroy())
    if title in ('Console launch options','Display layout','Resolution & refresh rate','Ally Companion updates','Startup apps are still open'):
        label(dialog,title,font=(FACE,13,'bold')).pack(fill='x',pady=(0,8))
    return dialog

def fit_dialog(dialog,width=WIDTH-28):
    dialog.update_idletasks()
    height=max(panel_height(dialog.master),dialog.winfo_reqheight())
    dialog.geometry(f'{max(width,dialog.winfo_reqwidth())}x{height}')


def open_dialog(dialog,width=WIDTH-28):
    if isinstance(dialog,_SettingsPage):
        dialog._settings_stack.push(dialog,width)
        return dialog
    if isinstance(dialog,SettingsMount):
        dialog._settings_stack.render()
        return dialog
    dialog.update_idletasks()
    fit_dialog(dialog,width)
    dark_titlebar(dialog)
    dialog.deiconify()
    dialog.grab_set()
    return dialog

def options(parent,choices,var):
    row=tk.Frame(parent,bg=BG)
    selectors=[]
    def repaint(*_):
        for value,b in selectors:
            chosen=var.get()==value
            b.configure(highlightbackground=RED if chosen else EDGE,
                        bg=PRIMARY if chosen else TILE)
    for i,(value,title) in enumerate(choices):
        row.columnconfigure(i,weight=1,uniform='choices')
        b=button(row,title,lambda v=value:var.set(v),padx=4)
        b.grid(row=0,column=i,sticky='ew',padx=(0 if i==0 else 2,0 if i==len(choices)-1 else 2))
        selectors.append((value,b))
    var.trace_add('write',repaint)
    repaint()
    return row

def notice(parent,title,text,ok=True):
    dialog=dialog_for(parent,title)
    label(dialog,text,fg=FG if ok else WARNING,wraplength=344).pack(fill='x',pady=(0,10))
    button(dialog,'Close',dialog.destroy,primary=True).pack(anchor='e')
    return open_dialog(dialog)


def readiness_notice(parent,heading,rows,*,title='Console Readiness Check'):
    dialog=dialog_for(parent,title)
    label(dialog,heading,font=(FACE,11,'bold'),wraplength=344).pack(fill='x',pady=(0,10))
    grid=tk.Frame(dialog,bg=BG)
    grid.pack(fill='x')
    colors={'connected':READY_GREEN,'missing':READY_RED,'check':WARNING,'optional':MUTED}
    for row,(field,state,value) in enumerate(rows):
        label(grid,field,font=(FACE,10,'bold')).grid(row=row,column=0,sticky='nw',padx=(0,12),pady=(0,5))
        label(grid,value,fg=colors[state],wraplength=255).grid(row=row,column=1,sticky='nw',pady=(0,5))
    label(dialog,'No apps were launched or settings changed.' if title=='VR Readiness Check' else 'No settings changed. Switch controllers manually in this beta.',
          muted=True,wraplength=344).pack(fill='x',pady=(6,10))
    button(dialog,'Close',dialog.destroy,primary=True).pack(anchor='e')
    return open_dialog(dialog)


def set_tooltips_enabled(root,enabled):
    root._companion_tooltips_enabled=bool(enabled)
    if not enabled:
        dismiss=getattr(root,'_companion_tooltip_dismiss',None)
        if dismiss:dismiss()


def tooltip(widget,text,*,wraplength=300,above=False):
    root=widget._root()
    popup=None
    pending=None
    def hide(*_):
        nonlocal popup,pending
        if pending is not None:
            widget.after_cancel(pending)
            pending=None
        if popup is not None:
            popup.destroy()
            popup=None
        if getattr(root,'_companion_tooltip_dismiss',None) is hide:
            root._companion_tooltip_dismiss=None
    def show():
        nonlocal popup,pending
        pending=None
        if not getattr(root,'_companion_tooltips_enabled',True) or not widget.winfo_viewable():
            hide();return
        popup=tk.Toplevel(widget)
        popup.overrideredirect(True)
        label(popup,text,bg=TILE,padx=8,pady=5,justify='left',wraplength=wraplength,
              highlightthickness=1,highlightbackground=EDGE).pack()
        if above:
            popup.update_idletasks()
            y=widget.winfo_rooty()-popup.winfo_reqheight()-5
        else:y=widget.winfo_rooty()+widget.winfo_height()+3
        popup.geometry(f'+{widget.winfo_rootx()}+{y}')
    def schedule(*_):
        nonlocal pending
        hide()
        if not getattr(root,'_companion_tooltips_enabled',True):return
        previous=getattr(root,'_companion_tooltip_dismiss',None)
        if previous:previous()
        root._companion_tooltip_dismiss=hide
        pending=widget.after(550,show)
    for event in ('<Enter>','<FocusIn>'):widget.bind(event,schedule,add='+')
    for event in ('<Leave>','<FocusOut>','<ButtonPress>','<Unmap>','<Destroy>'):widget.bind(event,hide,add='+')

 

def loading_logo(options,here):
    setting=options.get('logo','ROG Ally')
    if setting=='Custom':
        from pathlib import Path
        p=Path(options.get('path') or '.')
        return p if p.is_file() else here/'Icons'/'Loading ROG Ally.png'
    selected='Big Box' if setting=='Big Box' else 'ROG Ally'
    return here/'Icons'/('Loading '+selected+'.png')


def console_cover(parent,bounds,logo,*,preview=False,accent='#ed4161',background='#080a12',background_image=None):
    import time

    import re
    def color(value,fallback):
        return value if isinstance(value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value) else fallback
    bg=color(background,'#080a12')
    accent=color(accent,'#ed4161')
    rgb=[int(bg[i:i+2],16) for i in (1,3,5)]
    light=sum(v*k for v,k in zip(rgb,(.2126,.7152,.0722)))>142
    ink='#242633' if light else '#b8bdd0'
    window=tk.Toplevel(parent)
    window.withdraw()
    window.overrideredirect(True)
    window.configure(bg=bg)
    x,y,r,b=bounds
    width,height=r-x,b-y
    window.geometry(f'{width}x{height}')
    canvas=tk.Canvas(window,bg=bg,highlightthickness=0,borderwidth=0)
    canvas.pack(fill='both',expand=True)
    try:
        with open(logo,'rb') as stream:header=stream.read(24)
        if len(header)!=24 or header[:8]!=b'\x89PNG\r\n\x1a\n' or header[12:16]!=b'IHDR':
            raise ValueError('Invalid PNG header')
        ow,oh=(int.from_bytes(header[i:i+4],'big') for i in (16,20))
        if not (1<=ow<=4096 and 1<=oh<=4096):
            raise ValueError('Invalid PNG dimensions')
    except (OSError,ValueError):
        ow=oh=0

    opened=time.monotonic()
    metrics=None
    last_size=None
    glow=None

    def layout(w,h):
        nonlocal metrics,last_size,glow
        if w<2 or h<2 or last_size==(w,h):return
        last_size=(w,h)
        scale=min(w/1920,h/1080)
        canvas.delete('all')
        photo=None
        if background_image:
            try:
                photo=tk.PhotoImage(master=window,data=scaled_png(background_image,w,h,fill=True),format='png')
            except (OSError,ValueError,tk.TclError):
                pass  # Missing or invalid image: retain the built-in background.
        window._loading_background=photo
        if photo is not None:
            canvas.create_image(0,0,image=photo,anchor='nw')
        else:
            canvas.create_polygon(0,0,w*.27,0,0,h*.57,fill='#111426',outline='')
            canvas.create_polygon(w,h,w*.72,h,w,h*.42,fill='#151020',outline='')
            stroke=max(1,round(2*scale))
            canvas.create_line(0,h*.54,w*.25,0,fill='#35213b',width=stroke)
            canvas.create_line(w*.76,h,w,h*.46,fill='#302548',width=stroke)
        mark=None
        if ow and oh:
            factor=min(w*.46/ow,h*.34/oh,4)
            size=(max(1,round(ow*factor)),max(1,round(oh*factor)))
            try:
                if size==(ow,oh):
                    mark=tk.PhotoImage(master=window,file=str(logo))
                else:
                    mark=tk.PhotoImage(master=window,data=scaled_png(logo,*size),format='png')
            except (OSError,tk.TclError):
                try:
                    step=max(1,-(-ow//size[0]),-(-oh//size[1]))
                    mark=tk.PhotoImage(master=window,file=str(logo)).subsample(step,step)
                except (OSError,tk.TclError):pass
        if mark is not None:
            canvas.create_image(w/2,h*.41,image=mark)
            window._loading_logo=mark
        else:
            names={'Loading Big Box.png':'BIG BOX','Loading Playnite.png':'PLAYNITE'}
            label=names.get(str(logo).rsplit('\\',1)[-1],'ROG ALLY')
            canvas.create_text(w/2,h*.41,text=label,fill=ink,
                               font=('Segoe UI',-max(20,round(65*scale)),'bold'))
        length=min(432*scale,w*.35)
        start=(w-length)/2
        end=start+length
        top=h*.68
        bottom=top+max(3,round(5*scale))
        if photo is not None:
            pad=max(12,round(22*scale))
            canvas.create_rectangle(start-pad,top-pad,end+pad,top+max(39,round(52*scale)),
                                    fill='#080a12',outline='')
        canvas.create_rectangle(start,top,end,bottom,fill='#25293e',outline='')
        canvas.create_text(w/2,top+max(20,round(33*scale)),text='L O A D I N G',
                           font=('Segoe UI',-max(10,round(15*scale)),'bold'),fill='#b8bdd0' if photo is not None else ink)
        glow=canvas.create_rectangle(start,top,start+1,bottom,fill=accent,outline='')
        metrics=(start,end,length,top,bottom)

    frame_timer=None
    def anim():
        nonlocal frame_timer
        if metrics is not None:
            start,end,length,top,bottom=metrics
            phase=((time.monotonic()-opened)/1.65)%1
            pos=start+phase*(length+length*.30)-length*.30
            canvas.coords(glow,max(start,pos),top,min(end,pos+length*.30),bottom)
        frame_timer=window.after(33,anim)

    def stop_animation(event):
        if event.widget is window and frame_timer is not None:
            window.after_cancel(frame_timer)
    window.bind('<Destroy>',stop_animation,add='+')
    canvas.bind('<Configure>',lambda event:layout(event.width,event.height))
    layout(width,height)
    window.update_idletasks()
    u=c.WinDLL('user32')
    u.GetParent.argtypes=(wt.HWND,);u.GetParent.restype=wt.HWND
    hwnd=u.GetParent(window.winfo_id()) or window.winfo_id()
    u.SetWindowPos.argtypes=(wt.HWND,wt.HWND,c.c_int,c.c_int,c.c_int,c.c_int,wt.UINT)
    if not preview:
        get_style=u.GetWindowLongW
        set_style=u.SetWindowLongW
        get_style.argtypes=(wt.HWND,c.c_int);get_style.restype=c.c_long
        set_style.argtypes=(wt.HWND,c.c_int,c.c_long)
        set_style(hwnd,-20,get_style(hwnd,-20)|0x08000000)
    # Use the full monitor rectangle, not the work area (which excludes the taskbar).
    # Windows virtualizes both monitor and window coordinates in the same DPI context.
    u.SetWindowPos(hwnd,wt.HWND(-1),x,y,width,height,0x0010)
    window.deiconify()
    u.SetWindowPos(hwnd,wt.HWND(-1),x,y,width,height,0x0050)
    if preview:
        window.bind('<Escape>',lambda _:window.destroy())
        window.bind('<Button-1>',lambda _:window.destroy())
        window.after(3500,window.destroy)
        window.focus_set()
    window.update_idletasks()
    anim()
    return window


# Kept inside this module for compatibility with the 0.9.1 updater file allowlist.
class _CoverStartup(c.Structure):
    _fields_=[('version',c.c_uint),('callback',c.c_void_p),
              ('no_thread',w.BOOL),('no_codecs',w.BOOL)]

class _CoverRect(c.Structure):
    _fields_=[(name,c.c_int) for name in ('x','y','width','height')]

class _CoverLocked(c.Structure):
    _fields_=[('width',c.c_uint),('height',c.c_uint),('stride',c.c_int),
              ('format',c.c_int),('pixels',c.c_void_p),('reserved',c.c_size_t)]

def _cover_chunk(tag,data):
    import struct,zlib
    return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))

def scaled_png(path,width,height,*,fill=False):
    """Fit a transparent source to an exact pixel rectangle with bicubic filtering."""
    import base64,struct,zlib
    gd=c.WinDLL('gdiplus')
    def call(name,args,*values):
        f=getattr(gd,name)
        f.argtypes=args
        f.restype=c.c_int
        status=f(*values)
        if status:raise OSError(f'{name}: GDI+ status {status}')
    ptr=c.c_void_p
    out=c.POINTER(ptr)
    i=c.c_int
    pformat=0x26200A   # PixelFormat32bppARGB
    token=c.c_size_t()
    init=_CoverStartup(1,None,False,False)
    src,dst,graphics,attrs=ptr(),ptr(),ptr(),ptr()
    call('GdiplusStartup',(c.POINTER(c.c_size_t),c.POINTER(_CoverStartup),ptr),c.byref(token),c.byref(init),None)
    try:
        call('GdipCreateBitmapFromFile',(w.LPCWSTR,out),str(path),c.byref(src))
        sw,sh=c.c_uint(),c.c_uint()
        for name,v in [('GdipGetImageWidth',sw),('GdipGetImageHeight',sh)]:
            call(name,(ptr,c.POINTER(c.c_uint)),src,c.byref(v))
        x=y=0
        iw,ih=sw.value,sh.value
        if fill:
            if min(iw,ih)<1 or max(iw,ih)>8192 or iw*ih>36_000_000:
                raise ValueError('Choose an image no larger than 8192 pixels per side or 36 megapixels.')
            if iw*height>ih*width:
                new_w=max(1,round(ih*width/height))
                x,iw=(iw-new_w)//2,new_w
            else:
                new_h=max(1,round(iw*height/width))
                y,ih=(ih-new_h)//2,new_h
        call('GdipCreateBitmapFromScan0',(i,i,i,i,ptr,out),width,height,0,pformat,None,c.byref(dst))
        call('GdipGetImageGraphicsContext',(ptr,out),dst,c.byref(graphics))
        call('GdipSetInterpolationMode',(ptr,i),graphics,7)
        call('GdipSetPixelOffsetMode',(ptr,i),graphics,4)
        call('GdipSetCompositingMode',(ptr,i),graphics,1)
        call('GdipCreateImageAttributes',(out,),c.byref(attrs))
        call('GdipSetImageAttributesWrapMode',(ptr,i,c.c_uint,w.BOOL),attrs,3,0,False)
        call('GdipDrawImageRectRectI',(ptr,ptr)+(i,)*9+(ptr,)*3,graphics,src,0,0,width,height,
             x,y,iw,ih,2,attrs,None,None)
        call('GdipDeleteGraphics',(ptr,),graphics)
        graphics=ptr()
        bounds=_CoverRect(0,0,width,height)
        data=_CoverLocked()
        call('GdipBitmapLockBits',(ptr,c.POINTER(_CoverRect),c.c_uint,i,c.POINTER(_CoverLocked)),
             dst,c.byref(bounds),1,pformat,c.byref(data))
        try:
            buf=bytearray(height*(1+width*4))
            for y in range(height):
                bgra=c.string_at(data.pixels+y*data.stride,width*4)
                start=1+y*(1+width*4); end=start+width*4
                buf[start:end:4]=bgra[2::4]
                buf[start+1:end:4]=bgra[1::4]
                buf[start+2:end:4]=bgra[0::4]
                buf[start+3:end:4]=bgra[3::4]
        finally:
            call('GdipBitmapUnlockBits',(ptr,c.POINTER(_CoverLocked)),dst,c.byref(data))
    finally:
        for name,handle in [('GdipDisposeImageAttributes',attrs),('GdipDeleteGraphics',graphics),
                            ('GdipDisposeImage',dst),('GdipDisposeImage',src)]:
            if handle:
                f=getattr(gd,name);f.argtypes=(ptr,);f(handle)
        stop=gd.GdiplusShutdown
        stop.argtypes=(c.c_size_t,);stop.restype=None
        stop(token)
    png=(b'\x89PNG\r\n\x1a\n'+_cover_chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0))
         +_cover_chunk(b'IDAT',zlib.compress(buf,1))+_cover_chunk(b'IEND',b''))
    return base64.b64encode(png)


class LoadingScreens:
    FALLBACK='ROG Ally'
    PRESETS=(FALLBACK,'Big Box','Playnite')

    @staticmethod
    def presets(here):
        return [name for name in LoadingScreens.PRESETS if (here/'Icons'/f'Loading {name}.png').is_file() or name==LoadingScreens.FALLBACK]

    @staticmethod
    def key(app):
        return os.path.normcase(os.path.normpath(str(app)))

    @staticmethod
    def options(raw):
        if not isinstance(raw,dict): raw={}
        profiles=raw.get('screens')
        profiles={k:dict(v) for k,v in profiles.items() if isinstance(k,str) and isinstance(v,dict)} if isinstance(profiles,dict) else {}
        if raw.get('logo')=='Custom' and raw.get('path') and 'Custom' not in profiles:
            profiles['Custom']={'path':raw['path']}
        assigned=raw.get('assignments')
        assigned={LoadingScreens.key(k):v for k,v in assigned.items() if isinstance(k,str) and isinstance(v,str) and v!=LoadingScreens.FALLBACK} if isinstance(assigned,dict) else {}
        return {'enabled':raw.get('enabled') is True,'screens':profiles,'assignments':assigned}

    @staticmethod
    def saved_profiles(opts,here):
        return [*LoadingScreens.presets(here), *(name for name in opts['screens'] if name not in LoadingScreens.PRESETS)]

    @staticmethod
    def profile_names(opts,here):
        mapped=set(opts['assignments'].values())
        return [name for name in LoadingScreens.saved_profiles(opts,here) if name==LoadingScreens.FALLBACK or name in mapped]

    @staticmethod
    def appearance(opts,name,here):
        entry=opts['screens'].get(name,{})
        override=entry.get('path') or ''
        path=Path(override)
        try:
            valid=path.is_file()
        except OSError:
            valid=False
        if not valid:
            selected=name if name in LoadingScreens.presets(here) else LoadingScreens.FALLBACK
            path=here/'Icons'/f'Loading {selected}.png'
        return path,entry.get('accent','#ed4161'),entry.get('background','#080a12'),entry.get('background_image')

    @staticmethod
    def for_app(opts,app,here):
        selected=opts['assignments'].get(LoadingScreens.key(app),LoadingScreens.FALLBACK)
        return LoadingScreens.appearance(opts,selected,here)

    @staticmethod
    def map_app(opts,app,screen):
        if screen==LoadingScreens.FALLBACK:return
        opts['assignments'][LoadingScreens.key(app)]=screen

    @staticmethod
    def remove_profile(opts,name):
        opts['screens'].pop(name,None)
        if name not in LoadingScreens.PRESETS:
            for app in [k for k,v in opts['assignments'].items() if v==name]:
                opts['assignments'].pop(app)
