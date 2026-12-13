import ctypes
import ctypes.wintypes

# Windows API constants
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000

user32 = ctypes.windll.user32
user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t

def set_low_process_priority():
    """Set Python process priority to BELOW_NORMAL so Windows always prioritizes the game"""
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetCurrentProcess()
        kernel32.SetPriorityClass(handle, 0x00004000)  # BELOW_NORMAL_PRIORITY_CLASS
    except Exception:
        pass

def get_real_hwnd(tk_window):
    hwnd = user32.GetParent(tk_window.winfo_id())
    return hwnd if hwnd != 0 else tk_window.winfo_id()

def init_overlay_window(tk_window):
    tk_window.update_idletasks()
    hwnd = get_real_hwnd(tk_window)
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    style = style | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)

def set_click_through(tk_window, enable: bool):
    hwnd = get_real_hwnd(tk_window)
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if enable:
        style |= WS_EX_TRANSPARENT
    else:
        style &= ~WS_EX_TRANSPARENT
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)

def enforce_topmost(tk_window):
    hwnd = get_real_hwnd(tk_window)
    user32.SetWindowPos(
        hwnd, HWND_TOPMOST, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
    )

def is_alt_pressed() -> bool:
    return bool(user32.GetAsyncKeyState(0x12) & 0x8000)

def is_game_foreground() -> bool:
    """Return True only when Slay the Spire is the active foreground window"""
    fg_hwnd = user32.GetForegroundWindow()
    if not fg_hwnd:
        return False
    length = user32.GetWindowTextLengthW(fg_hwnd)
    if length <= 0:
        return False
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(fg_hwnd, buf, length + 1)
    return "Slay the Spire" in buf.value

def make_game_borderless():
    """Find Slay the Spire window, strip borders, and resize to ScreenWidth x (ScreenHeight - 1)"""
    game_hwnd = user32.FindWindowW(None, "Slay the Spire")
    if not game_hwnd:
        return None

    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)

    style = user32.GetWindowLongW(game_hwnd, GWL_STYLE)
    style &= ~(WS_CAPTION | WS_THICKFRAME)
    user32.SetWindowLongW(game_hwnd, GWL_STYLE, style)

    user32.SetWindowPos(
        game_hwnd, 0, 0, 0, screen_w, screen_h - 1,
        SWP_NOACTIVATE | SWP_FRAMECHANGED
    )
    return (screen_w, screen_h - 1)

def get_game_client_rect():
    """Return exact (left, top, width, height) of the Slay the Spire drawable area on screen"""
    game_hwnd = user32.FindWindowW(None, "Slay the Spire")
    if not game_hwnd:
        return None
    rect = ctypes.wintypes.RECT()
    user32.GetClientRect(game_hwnd, ctypes.byref(rect))
    pt = ctypes.wintypes.POINT(0, 0)
    user32.ClientToScreen(game_hwnd, ctypes.byref(pt))
    if rect.right <= 0 or rect.bottom <= 0:
        return None
    return (pt.x, pt.y, rect.right, rect.bottom)
