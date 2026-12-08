
"""Windows notification-area icon owned by the Ally Companion Tk thread."""

from collections import deque
import ctypes as c
from ctypes import wintypes as w
import os
import tkinter as tk

_u = c.WinDLL('user32', use_last_error=True)
_k = c.WinDLL('kernel32', use_last_error=True)
_s = c.WinDLL('shell32', use_last_error=True)
_LRESULT = c.c_ssize_t
_WNDPROC = c.WINFUNCTYPE(_LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_CALLBACK = 0x8000 + 0x416

class _WC(c.Structure):
    _fields_ = [('style', w.UINT), ('proc', _WNDPROC), ('cls_extra', c.c_int),
                ('wnd_extra', c.c_int), ('instance', w.HINSTANCE), ('icon', w.HICON),
                ('cursor', w.HANDLE), ('background', w.HANDLE), ('menu', w.LPCWSTR), ('name', w.LPCWSTR)]

class _GUID(c.Structure):
    _fields_ = [('a', w.DWORD), ('b', w.WORD), ('c', w.WORD), ('d', w.BYTE * 8)]

class _NID(c.Structure):
    _fields_ = [('size', w.DWORD), ('hwnd', w.HWND), ('id', w.UINT),
                ('flags', w.UINT), ('callback', w.UINT), ('icon', w.HICON),
                ('tip', c.c_wchar * 128), ('state', w.DWORD), ('state_mask', w.DWORD),
                ('info', c.c_wchar * 256), ('version', w.UINT),
                ('title', c.c_wchar * 64), ('info_flags', w.DWORD),
                ('guid', _GUID), ('balloon_icon', w.HICON)]

def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = result
    return fn

_get_module = _bind(_k, 'GetModuleHandleW', w.HMODULE, w.LPCWSTR)
_register = _bind(_u, 'RegisterClassW', w.ATOM, c.POINTER(_WC))
_unregister = _bind(_u, 'UnregisterClassW', w.BOOL, w.LPCWSTR, w.HINSTANCE)
_create = _bind(_u, 'CreateWindowExW', w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
_destroy = _bind(_u, 'DestroyWindow', w.BOOL, w.HWND)
_default = _bind(_u, 'DefWindowProcW', _LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_load_icon = _bind(_u, 'LoadImageW', w.HANDLE, w.HINSTANCE, w.LPCWSTR, w.UINT,
                   c.c_int, c.c_int, w.UINT)
_destroy_icon = _bind(_u, 'DestroyIcon', w.BOOL, w.HICON)
_register_message = _bind(_u, 'RegisterWindowMessageW', w.UINT, w.LPCWSTR)
_cursor = _bind(_u, 'GetCursorPos', w.BOOL, c.POINTER(w.POINT))
_notify = _bind(_s, 'Shell_NotifyIconW', w.BOOL, w.DWORD, c.POINTER(_NID))

class Tray:
    """Left click calls on_open(). Right click calls on_menu(screen_x, screen_y).

    Both callbacks run asynchronously on the Tk thread. Construct and close the
    tray from that thread. The icon is removed when root is destroyed.
    """

    def __init__(self, root, icon_path, on_open, on_menu):
        self._root = root
        self._on_open = on_open
        self._on_menu = on_menu
        self._closed = False
        self._registered = self._added = self._v4 = False
        self._destroy_bind = self._timer = None
        self._pending = deque()
        self._hwnd = self._icon = None
        self._nid = None
        self._class = f'AllyCompanion.Tray.{os.getpid()}.{id(self)}'
        self._module = _get_module(None)
        self._taskbar_created = _register_message('TaskbarCreated')
        self._proc = _WNDPROC(self._dispatch)
        try:
            wc = _WC(0, self._proc, 0, 0, self._module, None, None, None, None, self._class)
            if not _register(c.byref(wc)):
                raise c.WinError(c.get_last_error())
            self._registered = True
            # Hidden, unowned top-level window receives Explorer restart broadcasts.
            self._hwnd = _create(0, self._class, 'Ally Companion notification',
                                 0x80000000, 0, 0, 0, 0, None, None, self._module, None)
            if not self._hwnd:
                raise c.WinError(c.get_last_error())
            self._icon = _load_icon(None, os.fspath(icon_path), 1, 32, 32, 0x0010)
            if not self._icon:
                raise OSError(f'Could not load the tray icon: {icon_path}')
            self._nid = _NID()
            self._nid.size = c.sizeof(_NID)
            self._nid.hwnd = self._hwnd
            self._nid.id = 1
            self._nid.flags = 0x87  # MESSAGE | ICON | TIP | SHOWTIP
            self._nid.callback = _CALLBACK
            self._nid.icon = self._icon
            self._nid.tip = 'Ally Companion'
            if not self._add():
                raise OSError('Windows did not add the Ally Companion tray icon.')
            self._destroy_bind = root.bind('<Destroy>', self._root_destroyed, add='+')
            self._timer = root.after(80, self._poll)
        except Exception:
            self.close()
            raise

    def set_icon(self, icon_path):
        """Swap the image without removing the notification-area icon."""
        if self._closed or self._nid is None:
            raise RuntimeError('Tray icon is not active.')
        new_icon = _load_icon(None, os.fspath(icon_path), 1, 32, 32, 0x0010)
        if not new_icon:
            raise OSError('Could not load the tray icon.')
        previous=self._icon
        self._nid.icon=new_icon
        if self._added and not _notify(1, c.byref(self._nid)):  # NIM_MODIFY
            self._nid.icon=previous
            _destroy_icon(new_icon)
            raise OSError('Windows did not update the tray icon.')
        self._icon=new_icon
        _destroy_icon(previous)

    def _add(self):
        if self._closed or self._nid is None:
            return False
        self._nid.version = 0
        self._added = bool(_notify(0, c.byref(self._nid)))   # NIM_ADD
        if self._added:
            self._nid.version = 4
            self._v4 = bool(_notify(4, c.byref(self._nid)))  # NIM_SETVERSION
        return self._added

    def _root_destroyed(self, event):
        if event.widget is self._root:
            self._destroy_bind = None
            self.close()

    def _dispatch(self, hwnd, msg, wp, lp):
        # No Python errors may escape a ctypes WNDPROC.
        try:
            if self._closed:
                return _default(hwnd, msg, wp, lp)
            if self._taskbar_created and msg == self._taskbar_created:
                self._pending.append(('restore', ()))
                return 0
            if msg == _CALLBACK:
                event = lp & 0xffff
                if (self._v4 and event in (0x400, 0x401)) or (not self._v4 and event == 0x202):
                    self._pending.append(('open', ()))
                elif (self._v4 and event == 0x7b) or (not self._v4 and event == 0x205):
                    point = w.POINT()
                    # GetCursorPos uses the tray/Tk thread's DPI coordinate space.
                    if _cursor(c.byref(point)):
                        self._pending.append(('menu', (point.x, point.y)))
                return 0
        except Exception:
            pass
        return _default(hwnd, msg, wp, lp)

    def _poll(self):
        # Calling Tk inside a native window proc can reenter the active Tcl
        # event loop while tkinter's Python thread state is still detached.
        self._timer = None
        try:
            while self._pending and not self._closed:
                kind, args = self._pending.popleft()
                if kind == 'restore':
                    self._add()
                elif kind == 'open':
                    self._on_open()
                elif kind == 'menu':
                    self._on_menu(*args)
        finally:
            if not self._closed:
                self._timer = self._root.after(80, self._poll)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._pending.clear()
        if self._timer is not None:
            try:
                self._root.after_cancel(self._timer)
            except tk.TclError:
                pass
            self._timer = None
        if self._destroy_bind is not None:
            try:
                self._root.unbind('<Destroy>', self._destroy_bind)
            except tk.TclError:
                pass
            self._destroy_bind = None
        if self._added:
            _notify(2, c.byref(self._nid))  # NIM_DELETE
            self._added = False
        if self._hwnd:
            _destroy(self._hwnd)
            self._hwnd = None
        if self._icon:
            _destroy_icon(self._icon)
            self._icon = None
        if self._registered:
            _unregister(self._class, self._module)
            self._registered = False

