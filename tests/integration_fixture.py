"""Task-owned fixture started on a private desktop by test_integration.py.

Prints one JSON line per event and flushes immediately so the host can read it
while the launcher is still running. Synthetic content only.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import os
import subprocess
import sys
import time

u = C.WinDLL("user32", use_last_error=True)
k = C.WinDLL("kernel32", use_last_error=True)
u.GetThreadDesktop.restype = W.HANDLE
u.GetThreadDesktop.argtypes = [W.DWORD]
u.GetProcessWindowStation.restype = W.HANDLE
u.GetUserObjectInformationW.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
u.CreateWindowExW.restype = W.HWND
u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int,
                              W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
u.FindWindowW.restype = W.HWND
u.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
u.IsWindowVisible.argtypes = [W.HWND]
u.DestroyWindow.argtypes = [W.HWND]
u.GetWindowLongW.argtypes = [W.HWND, C.c_int]
u.GetDesktopWindow.restype = W.HWND
u.PeekMessageW.argtypes = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
u.TranslateMessage.argtypes = [C.POINTER(W.MSG)]
u.DispatchMessageW.argtypes = [C.POINTER(W.MSG)]


def emit(**event):
    print(json.dumps(event), flush=True)


def object_name(handle):
    buf = C.create_unicode_buffer(256)
    u.GetUserObjectInformationW(handle, 2, buf, C.sizeof(buf), None)
    return buf.value


def where():
    return {
        "station": object_name(u.GetProcessWindowStation()),
        "desktop": object_name(u.GetThreadDesktop(k.GetCurrentThreadId())),
        "pid": os.getpid(),
    }


def pump(seconds):
    msg = W.MSG()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while u.PeekMessageW(C.byref(msg), None, 0, 0, 1):
            u.TranslateMessage(C.byref(msg))
            u.DispatchMessageW(C.byref(msg))
        time.sleep(0.02)


def window(title, seconds):
    # WS_OVERLAPPEDWINDOW | WS_VISIBLE: a normal visible top-level window.
    hwnd = u.CreateWindowExW(0, "STATIC", title, 0x00CF0000 | 0x10000000,
                             100, 100, 320, 200, None, None, None, None)
    if not hwnd:
        emit(event="error", error=C.get_last_error(), **where())
        return 3
    pump(0.3)
    # IsWindowVisible also requires a visible desktop root window; report both.
    emit(event="window", hwnd=hwnd, visible=bool(u.IsWindowVisible(hwnd)),
         style_visible=bool(u.GetWindowLongW(hwnd, -16) & 0x10000000),
         desktop_root_visible=bool(u.IsWindowVisible(u.GetDesktopWindow())),
         found_on_own_desktop=u.FindWindowW(None, title) == hwnd, **where())
    pump(seconds)
    u.DestroyWindow(hwnd)
    return 0


def tree(root_seconds):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    emit(event="tree", grandchild=child.pid, **where())
    time.sleep(root_seconds)
    return 0


def edge(executable, profile, page_url, seconds):
    """Controller root: keeps the job alive while Edge (a bootstrap program) runs."""
    import urllib.request
    from pathlib import Path
    subprocess.Popen([executable, f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", "--disable-sync", "--remote-debugging-port=0",
                      "--new-window", page_url],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    title, end = "", time.monotonic() + 30
    while time.monotonic() < end and not title.startswith("agentdesktop-rendered"):
        time.sleep(0.25)
        try:
            port = int(Path(profile, "DevToolsActivePort").read_text().split()[0])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as response:
                pages = json.load(response)
            title = next((p["title"] for p in pages if p.get("url") == page_url), "")
        except (OSError, ValueError, IndexError):
            pass
    emit(event="edge", title=title, **where())
    time.sleep(seconds)
    return 0


def clipboard(text):
    if where()["station"].casefold() == "winsta0":
        # Never write the interactive (user's) clipboard, even after a launcher regression.
        emit(event="error", error="refusing clipboard write on WinSta0", **where())
        return 3
    k.GlobalAlloc.restype = C.c_void_p
    k.GlobalAlloc.argtypes = [W.UINT, C.c_size_t]
    k.GlobalLock.restype = C.c_void_p
    k.GlobalLock.argtypes = [C.c_void_p]
    k.GlobalUnlock.argtypes = [C.c_void_p]
    u.SetClipboardData.argtypes = [W.UINT, C.c_void_p]
    u.SetClipboardData.restype = C.c_void_p
    u.GetClipboardData.restype = C.c_void_p
    data = (text + "\0").encode("utf-16le")
    if not u.OpenClipboard(None):
        emit(event="error", error=C.get_last_error())
        return 3
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(2, len(data))
        C.memmove(k.GlobalLock(h), data, len(data))
        k.GlobalUnlock(h)
        u.SetClipboardData(13, h)
    finally:
        u.CloseClipboard()
    u.OpenClipboard(None)
    try:
        roundtrip = C.wstring_at(k.GlobalLock(u.GetClipboardData(13)))
    finally:
        u.CloseClipboard()
    emit(event="clipboard", roundtrip=roundtrip, **where())
    return 0


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command == "probe":
        emit(event="probe", **where())
        sys.exit(int(args[0]) if args else 0)
    if command == "window":
        sys.exit(window(args[0], float(args[1])))
    if command == "tree":
        sys.exit(tree(float(args[0])))
    if command == "edge":
        sys.exit(edge(args[0], args[1], args[2], float(args[3])))
    if command == "clipboard":
        sys.exit(clipboard(args[0]))
    raise SystemExit(f"unknown fixture command {command}")
