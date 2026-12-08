
import ctypes as c
from ctypes import wintypes as w
import tkinter as tk

PALETTES={
    'Dark':dict(BG='#1c1c1c',TILE='#2d2d2d',EDGE='#444444',FG='#f7f7f7',
                MUTED='#bdbdbd',RED='#ff3438',HOVER='#3d3d3d',DISABLED='#909090',
                PRIMARY='#4a2627',PRESS='#623234',WARNING='#ffb98e',SELECTION='#633238'),
    'Day':dict(BG='#d4d5d8',TILE='#e2e3e5',EDGE='#a1a3ab',FG='#202124',
               MUTED='#4a4e57',RED='#a3232c',HOVER='#c5c7cd',DISABLED='#686d77',
               PRIMARY='#dfc6ca',PRESS='#d2afb5',WARNING='#8b3317',SELECTION='#dcc0c5'),
}

def set_scheme(name):
    global SCHEME
    SCHEME=name if isinstance(name,str) and name in PALETTES else 'Dark'
    globals().update(PALETTES[SCHEME])

set_scheme('Dark')
FACE='Segoe UI'
WIDTH=408

class ModeTile(tk.Frame):
    # A painted rounded edge with real Tk buttons inside for keyboard access.
    def __init__(self,parent):
        super().__init__(parent,bg=BG)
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
        self.outline.itemconfigure(self.shape,fill=TILE,outline=RED if self.selected else EDGE)
        self.outline.configure(bg=BG)

    @staticmethod
    def path(width,height):
        x=y=1
        right,bottom=max(1,width-2),max(1,height-2)
        r=min(10,(right-x)/2,(bottom-y)/2)
        return (x+r,y, right-r,y, right-r,y, right,y, right,y+r,
                right,y+r, right,bottom-r, right,bottom-r, right,bottom,
                right-r,bottom, right-r,bottom, x+r,bottom, x+r,bottom,
                x,bottom, x,bottom-r, x,bottom-r, x,y+r, x,y+r, x,y, x+r,y)


def button(parent,text,command,*,primary=False,**opts):
    default=dict(font=(FACE,10),bg=PRIMARY if primary else TILE,fg=FG,
                 activebackground=PRESS if primary else HOVER,activeforeground=FG,
                 disabledforeground=DISABLED,bd=0,relief='flat',highlightthickness=1,
                 highlightbackground=RED if primary else EDGE,highlightcolor=RED,
                 padx=10,pady=5,cursor='hand2',takefocus=True)
    default.update(opts)
    b=tk.Button(parent,text=text,command=command,**default)
    b.bind('<Return>',lambda _:b.invoke())
    return b

def checkbox(parent,text,variable,*,enabled=True):
    # Keep a native focusable checkbutton; draw only its small indicator.
    side=16
    def icon(checked):
        img=tk.PhotoImage(master=parent,width=side,height=side)
        edge=('#999999' if SCHEME=='Dark' else '#666b75') if enabled else DISABLED
        fill=('#62ccf6' if SCHEME=='Dark' else '#9addf5') if checked and enabled else TILE
        for y in range(side):
            inset=(2 if y in (0,15) else 1 if y in (1,14) else 0)
            img.put(edge,to=(inset,y,side-inset,y+1))
            if 0<y<side-1:img.put(fill,to=(inset+1,y,side-inset-1,y+1))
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
        for attr,val in ((20,int(SCHEME=='Dark')),(35,bgr(BG)),(36,bgr(FG))):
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
