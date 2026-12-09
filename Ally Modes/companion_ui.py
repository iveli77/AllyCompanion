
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

def dialog_for(parent,title):
    dialog=tk.Toplevel(parent)
    dialog.withdraw()
    dialog.title(title)
    dialog.transient(parent)
    dialog.configure(bg=BG,padx=12,pady=10)
    dialog.resizable(False,False)
    dialog.bind('<Escape>',lambda _:dialog.destroy())
    return dialog

def open_dialog(dialog,width=WIDTH-28):
    dialog.update_idletasks()
    dialog.geometry(f'{max(width,dialog.winfo_reqwidth())}x{dialog.winfo_reqheight()}')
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


def readiness_notice(parent,heading,rows):
    dialog=dialog_for(parent,'Console Readiness Check')
    label(dialog,heading,font=(FACE,11,'bold'),wraplength=344).pack(fill='x',pady=(0,10))
    grid=tk.Frame(dialog,bg=BG)
    grid.pack(fill='x')
    colors={'connected':READY_GREEN,'missing':READY_RED,'check':WARNING,'optional':MUTED}
    for row,(field,state,value) in enumerate(rows):
        label(grid,field,font=(FACE,10,'bold')).grid(row=row,column=0,sticky='nw',padx=(0,12),pady=(0,5))
        label(grid,value,fg=colors[state],wraplength=255).grid(row=row,column=1,sticky='nw',pady=(0,5))
    label(dialog,'No settings changed. Switch controllers manually in this beta.',
          muted=True,wraplength=344).pack(fill='x',pady=(6,10))
    button(dialog,'Close',dialog.destroy,primary=True).pack(anchor='e')
    return open_dialog(dialog)


def tooltip(widget,text,*,wraplength=0):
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
    def show():
        nonlocal popup,pending
        pending=None
        if not widget.winfo_viewable():return
        popup=tk.Toplevel(widget)
        popup.overrideredirect(True)
        popup.geometry(f'+{widget.winfo_rootx()}+{widget.winfo_rooty()+widget.winfo_height()+3}')
        label(popup,text,bg=TILE,padx=8,pady=5,justify='left',wraplength=wraplength,
              highlightthickness=1,highlightbackground=EDGE).pack()
    def schedule(*_):
        nonlocal pending
        hide()
        pending=widget.after(550,show)
    for event in ('<Enter>','<FocusIn>'):widget.bind(event,schedule,add='+')
    for event in ('<Leave>','<FocusOut>','<ButtonPress>','<Destroy>'):widget.bind(event,hide,add='+')
