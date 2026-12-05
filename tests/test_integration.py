"""Opt-in runtime qualification of the launcher in a signed-in Windows session.

Set AGENTDESKTOP_INTEGRATION=1 to run. Every launched program is a task-owned
fixture (tests/integration_fixture.py) or, when AGENTDESKTOP_EDGE is set, Edge
with a disposable temporary profile. The host clipboard is observed only through
its change counter, never read or written; native-mode runs never touch it.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "agent_desktop.py"
FIXTURE = Path(__file__).resolve().parent / "integration_fixture.py"
ENABLED = os.name == "nt" and os.environ.get("AGENTDESKTOP_INTEGRATION") == "1"
MARKER = "AgentDesktopQual-"
CREATE_NO_WINDOW = 0x08000000

if ENABLED:
    u = C.WinDLL("user32", use_last_error=True)
    k = C.WinDLL("kernel32", use_last_error=True)
    u.FindWindowW.restype = W.HWND
    u.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
    u.GetForegroundWindow.restype = W.HWND
    u.IsWindowVisible.argtypes = [W.HWND]
    u.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
    u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
    u.OpenDesktopW.restype = W.HANDLE
    u.OpenDesktopW.argtypes = [W.LPCWSTR, W.DWORD, W.BOOL, W.DWORD]
    u.CloseDesktop.argtypes = [W.HANDLE]
    k.OpenProcess.restype = W.HANDLE
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k.CloseHandle.argtypes = [W.HANDLE]
    ENUM = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def visible_windows():
    found = {}

    def callback(hwnd, _):
        if u.IsWindowVisible(hwnd):
            pid = W.DWORD()
            u.GetWindowThreadProcessId(hwnd, C.byref(pid))
            title = C.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, title, 256)
            found[hwnd] = (pid.value, title.value)
        return True

    u.EnumWindows(ENUM(callback), 0)
    return found


class HostWatch:
    """Samples visible top-level windows and the foreground window of the user's desktop."""

    def __init__(self):
        self.baseline = set(visible_windows())
        self.new = {}
        self.foreground = set()
        self.samples = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            for hwnd, info in visible_windows().items():
                if hwnd not in self.baseline:
                    self.new.setdefault(hwnd, info)
            self.foreground.add(u.GetForegroundWindow() or 0)
            self.samples += 1
            time.sleep(0.05)

    def finish(self):
        self.stop.set()
        self.thread.join()


class Run:
    """One launcher process with its stdout parsed as JSON events."""

    def __init__(self, *program, native=False, timeout=None):
        command = [sys.executable, "-B", str(LAUNCHER)]
        command += ["--native"] if native else []
        command += ["--timeout", str(timeout)] if timeout else []
        command += ["--", *map(str, program)]
        # The launcher itself gets no console window on the user's desktop.
        self.process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
        self.events = queue.Queue()
        self.stderr = ""
        self.readers = [threading.Thread(target=self.read_stdout, daemon=True),
                        threading.Thread(target=self.read_stderr, daemon=True)]
        for reader in self.readers:
            reader.start()

    def read_stdout(self):
        for line in self.process.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                self.events.put({"event": "text", "text": line.rstrip()})

    def read_stderr(self):
        self.stderr = self.process.stderr.read()

    def event(self, name, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                item = self.events.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                break
            if item.get("event") == name:
                return item
            if item.get("event") == "error":
                raise AssertionError(f"fixture error: {item}")
        raise AssertionError(f"no {name} event within {timeout}s; stderr={self.stderr!r}")

    def wait(self, timeout=30):
        code = self.process.wait(timeout)
        for reader in self.readers:
            reader.join(5)
        self.process.stdout.close()
        self.process.stderr.close()
        return code


def fixture(*args):
    return (sys.executable, "-B", FIXTURE, *args)


def hold(pid):
    """Handle to a process so its end is observed without PID reuse ambiguity."""
    handle = k.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
    if not handle:
        raise OSError(C.get_last_error(), f"OpenProcess {pid}")
    return handle


def ended(handle, timeout_ms=3000):
    try:
        return k.WaitForSingleObject(handle, timeout_ms) == 0
    finally:
        k.CloseHandle(handle)


def edge_path():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and Path(base, "Microsoft/Edge/Application/msedge.exe").is_file():
            return str(Path(base, "Microsoft/Edge/Application/msedge.exe"))
    return None


def processes_matching(text):
    """PIDs of Edge processes whose command line contains text (read-only CIM query)."""
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -and "
              f"$_.CommandLine.Contains('{text}') }} | ForEach-Object {{ $_.ProcessId }}")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=60).stdout
    return {int(line) for line in out.split() if line.strip().isdigit()}


@unittest.skipUnless(ENABLED, "set AGENTDESKTOP_INTEGRATION=1 for runtime qualification")
class IntegrationTests(unittest.TestCase):
    owned_pids = set()
    owned_titles = set()

    @classmethod
    def setUpClass(cls):
        cls.watch = HostWatch()

    @classmethod
    def tearDownClass(cls):
        cls.watch.finish()

    def title(self):
        title = MARKER + uuid.uuid4().hex[:10]
        self.owned_titles.add(title)
        return title

    def test_exit_status_both_modes(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = Run(*fixture("probe", "7"), native=native)
                self.owned_pids.add(run.event("probe")["pid"])
                self.assertEqual(run.wait(), 7, run.stderr)

    def test_station_and_desktop(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = Run(*fixture("probe"), native=native)
                probe = run.event("probe")
                self.owned_pids.add(probe["pid"])
                self.assertEqual(run.wait(), 0, run.stderr)
                self.assertTrue(probe["desktop"].startswith("AgentDesktop-"), probe)
                if native:
                    self.assertEqual(probe["station"].casefold(), "winsta0", probe)
                else:
                    self.assertNotEqual(probe["station"].casefold(), "winsta0", probe)

    def check_window_state(self, info, native):
        # A noninteractive station's desktop root window is never visible, so
        # IsWindowVisible() is False there even for a WS_VISIBLE window.
        self.assertTrue(info["style_visible"] and info["found_on_own_desktop"], info)
        self.assertEqual(info["visible"], native, info)
        self.assertEqual(info["desktop_root_visible"], native, info)

    def check_hidden_window(self, native):
        title = self.title()
        run = Run(*fixture("window", title, "2"), native=native, timeout=60)
        info = run.event("window")
        self.owned_pids.add(info["pid"])
        self.check_window_state(info, native)
        if native:
            desktop = u.OpenDesktopW(info["desktop"], 0, False, 0x0001)
            self.assertTrue(desktop, "native desktop should exist while the fixture runs")
            u.CloseDesktop(desktop)
        host_seen = False
        while run.process.poll() is None:
            host_seen |= bool(u.FindWindowW(None, title))
            self.assertNotEqual(u.GetForegroundWindow(), info["hwnd"])
            time.sleep(0.05)
        self.assertEqual(run.wait(), 0, run.stderr)
        self.assertFalse(host_seen, "fixture window was visible to the host desktop")
        if native:
            desktop = u.OpenDesktopW(info["desktop"], 0, False, 0x0001)
            if desktop:
                u.CloseDesktop(desktop)
            self.assertFalse(desktop, "native desktop should be destroyed after the run")
        return info

    def test_hidden_window_default(self):
        self.check_hidden_window(False)

    def test_hidden_window_native(self):
        self.check_hidden_window(True)

    def test_root_exit_ends_descendants(self):
        run = Run(*fixture("tree", "0.5"))
        info = run.event("tree")
        self.owned_pids.update((info["pid"], info["grandchild"]))
        grandchild = hold(info["grandchild"])
        self.assertEqual(run.wait(), 0, run.stderr)
        self.assertTrue(ended(grandchild), "grandchild survived root exit")

    def test_timeout_ends_process_tree(self):
        started = time.monotonic()
        run = Run(*fixture("tree", "300"), timeout=3)
        info = run.event("tree")
        self.owned_pids.update((info["pid"], info["grandchild"]))
        grandchild = hold(info["grandchild"])
        self.assertEqual(run.wait(), 124, run.stderr)
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("deadline expired", run.stderr)
        self.assertTrue(ended(grandchild), "grandchild survived timeout")

    def test_killed_launcher_ends_process_tree(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = Run(*fixture("tree", "300"), native=native)
                info = run.event("tree")
                self.owned_pids.update((info["pid"], info["grandchild"]))
                root, grandchild = hold(info["pid"]), hold(info["grandchild"])
                run.process.kill()  # abrupt TerminateProcess of the launcher
                run.wait()
                self.assertTrue(ended(root), "root survived launcher termination")
                self.assertTrue(ended(grandchild), "grandchild survived launcher termination")

    def test_default_mode_clipboard_separate_from_host(self):
        text = self.title()
        before = u.GetClipboardSequenceNumber()
        run = Run(*fixture("clipboard", text))
        info = run.event("clipboard")
        self.owned_pids.add(info["pid"])
        self.assertEqual(run.wait(), 0, run.stderr)
        after = u.GetClipboardSequenceNumber()
        self.assertEqual(info["roundtrip"], text)
        self.assertEqual(before, after, "host clipboard counter changed (or the user copied meanwhile)")

    def test_concurrent_runs(self):
        runs = []
        for native in (False, False, False, True, True):
            title = self.title()
            runs.append((title, Run(*fixture("window", title, "3"), native=native, timeout=60)))
        infos = [run.event("window") for _, run in runs]
        for info, native in zip(infos, (False, False, False, True, True)):
            self.check_window_state(info, native)
        self.owned_pids.update(info["pid"] for info in infos)
        while any(run.process.poll() is None for _, run in runs):
            for title, _ in runs:
                self.assertFalse(u.FindWindowW(None, title), title)
            time.sleep(0.05)
        self.assertEqual([run.wait() for _, run in runs], [0] * 5, [run.stderr for _, run in runs])
        self.assertEqual(len({info["desktop"] for info in infos}), 5, infos)

    @unittest.skipUnless(os.environ.get("AGENTDESKTOP_EDGE") == "1" and edge_path(), "set AGENTDESKTOP_EDGE=1 with Edge installed")
    def test_edge_disposable_profile(self):
        for native in (False, True):
            with self.subTest(native=native):
                self.check_edge(native)

    def check_edge(self, native):
        tag = self.title()
        with tempfile.TemporaryDirectory(prefix=tag) as work:
            profile = Path(work, "profile")
            page = Path(work, "page.html")
            page.write_text(
                "<!doctype html><title>loading</title><script>"
                "requestAnimationFrame(()=>requestAnimationFrame(()=>{"
                "document.title='agentdesktop-rendered:'+document.visibilityState+':'+innerWidth}))"
                "</script>", encoding="utf-8")
            # msedge.exe hands off to a new browser process and exits, so a
            # controller root keeps the job alive (see README: bootstrap programs).
            run = Run(*fixture("edge", edge_path(), profile, page.as_uri(), "300"),
                      native=native, timeout=None if native else 45)
            info = run.event("edge", timeout=45)
            edge = processes_matching(str(profile))
            self.owned_pids.update(edge | {info["pid"]})
            handles = []
            for pid in edge:
                try:
                    handles.append(hold(pid))
                except OSError:
                    pass  # already ended
            if native:
                run.process.kill()
                run.wait()
            else:
                self.assertEqual(run.wait(60), 124, run.stderr)
            self.assertTrue(info["title"].startswith("agentdesktop-rendered:visible:"), (info, run.stderr))
            self.assertGreater(len(edge), 2, "expected an Edge process tree")
            self.assertTrue(all(ended(handle, 10000) for handle in handles), "Edge process survived")
            self.assertFalse(processes_matching(str(profile)), "Edge processes remain")
            time.sleep(0.5)

    @unittest.skipUnless(os.environ.get("AGENTDESKTOP_EDGE") == "1" and edge_path(), "set AGENTDESKTOP_EDGE=1 with Edge installed")
    def test_edge_direct_launch_is_bootstrap(self):
        """Direct msedge.exe is an unsupported bootstrap: root exits, the launcher ends its workers."""
        tag = self.title()
        with tempfile.TemporaryDirectory(prefix=tag) as work:
            profile = Path(work, "profile")
            run = Run(edge_path(), f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", "--remote-debugging-port=0", "about:blank", timeout=60)
            self.assertEqual(run.wait(60), 0, run.stderr)
            time.sleep(1)
            self.assertFalse(processes_matching(str(profile)), "Edge processes remain after root exit")

    def test_zz_host_desktop_untouched(self):
        """Runs last (alphabetical order): no owned window appeared or took focus on the user's desktop."""
        time.sleep(0.3)
        new = dict(self.watch.new)
        owned = {hwnd: info for hwnd, info in new.items()
                 if info[0] in self.owned_pids or info[1].startswith(MARKER)}
        self.assertGreater(self.watch.samples, 10)
        self.assertEqual(owned, {}, f"owned windows on host desktop; all new windows: {new}")
        owners = set()
        for hwnd in self.watch.foreground - {0}:
            pid = W.DWORD()
            u.GetWindowThreadProcessId(hwnd, C.byref(pid))
            owners.add(pid.value)
        self.assertFalse(owners & self.owned_pids, "an owned process held the host foreground")


if __name__ == "__main__":
    unittest.main()
