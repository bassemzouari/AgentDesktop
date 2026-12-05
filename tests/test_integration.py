"""Opt-in runtime qualification of the launcher in a signed-in Windows session.

Set AGENTDESKTOP_INTEGRATION=1 to run from an unlocked session on WinSta0\\Default.
Every launched program is a task-owned fixture (tests/integration_fixture.py) or,
when AGENTDESKTOP_EDGE=1, Edge with a disposable temporary profile. The host
clipboard is observed only through its change counter, never read or written;
native-mode runs never touch any clipboard.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "agent_desktop.py"
FIXTURE = Path(__file__).resolve().parent / "integration_fixture.py"
ENABLED = os.name == "nt" and os.environ.get("AGENTDESKTOP_INTEGRATION") == "1"
EDGE = os.environ.get("AGENTDESKTOP_EDGE") == "1"
MARKER = "AgentDesktopQual-"
RENDERED = "agentdesktop-rendered"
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
    u.OpenInputDesktop.restype = W.HANDLE
    u.OpenInputDesktop.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    u.CloseDesktop.argtypes = [W.HANDLE]
    u.GetProcessWindowStation.restype = W.HANDLE
    u.GetThreadDesktop.restype = W.HANDLE
    u.GetThreadDesktop.argtypes = [W.DWORD]
    u.GetUserObjectInformationW.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
    k.OpenProcess.restype = W.HANDLE
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k.CloseHandle.argtypes = [W.HANDLE]
    ENUM = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def object_name(handle):
    buf = C.create_unicode_buffer(256)
    u.GetUserObjectInformationW(handle, 2, buf, C.sizeof(buf), None)
    return buf.value


def input_desktop():
    """Name of the desktop receiving user input, or None (locked or secure desktop)."""
    handle = u.OpenInputDesktop(0, False, 0x0001)
    if not handle:
        return None
    try:
        return object_name(handle)
    finally:
        u.CloseDesktop(handle)


def window_owner(hwnd):
    pid = W.DWORD()
    u.GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value


def visible_windows():
    found = {}

    def callback(hwnd, _):
        if u.IsWindowVisible(hwnd):
            title = C.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, title, 256)
            found[hwnd] = (window_owner(hwnd), title.value)
        return True

    u.EnumWindows(ENUM(callback), 0)
    return found


class HostWatch:
    """Samples the user's desktop: new visible top-level windows, the foreground
    window's owner and the input desktop. Owners are resolved at sampling time."""

    def __init__(self):
        self.baseline = set(visible_windows())
        self.new = {}
        self.foreground = set()
        self.input_desktops = set()
        self.samples = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            for hwnd, info in visible_windows().items():
                if hwnd not in self.baseline:
                    self.new.setdefault(hwnd, info)
            foreground = u.GetForegroundWindow()
            if foreground:
                self.foreground.add((foreground, window_owner(foreground)))
            self.input_desktops.add(input_desktop())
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

    def running(self):
        return self.process.poll() is None

    def wait(self, timeout=30):
        code = self.process.wait(timeout)
        for reader in self.readers:
            reader.join(5)
        self.process.stdout.close()
        self.process.stderr.close()
        return code


def fixture(*args):
    return (sys.executable, "-B", FIXTURE, *args)


def edge_path():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and Path(base, "Microsoft/Edge/Application/msedge.exe").is_file():
            return str(Path(base, "Microsoft/Edge/Application/msedge.exe"))
    return None


def edge_processes(profile):
    """PIDs of Edge processes whose command line contains the profile path (read-only CIM query)."""
    text = str(profile).lower().replace("'", "''")
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -and "
              f"$_.CommandLine.ToLowerInvariant().Contains('{text}') }} | ForEach-Object {{ $_.ProcessId }}")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=60).stdout
    return {int(line) for line in out.split() if line.strip().isdigit()}


def edge_page(work):
    page = Path(work, "page.html")
    page.write_text(
        "<!doctype html><title>loading</title><script>"
        "requestAnimationFrame(()=>requestAnimationFrame(()=>{"
        f"document.title='{RENDERED}:'+document.visibilityState+':'+innerWidth}}))"
        "</script>", encoding="utf-8")
    return page.as_uri()


@unittest.skipUnless(ENABLED, "set AGENTDESKTOP_INTEGRATION=1 for runtime qualification")
class IntegrationTests(unittest.TestCase):
    owned_pids = set()

    @classmethod
    def setUpClass(cls):
        # Host-side checks are meaningful only from the user's own unlocked desktop.
        station = object_name(u.GetProcessWindowStation())
        desktop = object_name(u.GetThreadDesktop(k.GetCurrentThreadId()))
        if (station.casefold(), desktop.casefold(), (input_desktop() or "").casefold()) != ("winsta0", "default", "default"):
            raise AssertionError(f"run from an unlocked WinSta0\\Default session; station={station!r} "
                                 f"desktop={desktop!r} input={input_desktop()!r}")
        cls.watch = HostWatch()

    @classmethod
    def tearDownClass(cls):
        cls.watch.finish()

    def setUp(self):
        self.runs, self.handles = [], []

    def tearDown(self):
        # Killing a launcher closes its kill-on-close job, so no tree outlives a failed test.
        for run in self.runs:
            if run.running():
                run.process.kill()
                run.wait()
        for handle in self.handles:
            k.CloseHandle(handle)

    def launch(self, *program, native=False, timeout=None):
        run = Run(*program, native=native, timeout=timeout)
        self.runs.append(run)
        return run

    def hold(self, pid):
        """Process handle, so its end is observed without PID-reuse ambiguity."""
        handle = k.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
        if not handle:
            raise OSError(C.get_last_error(), f"OpenProcess {pid}")
        self.handles.append(handle)
        return handle

    @staticmethod
    def ended(handle, timeout_ms):
        return k.WaitForSingleObject(handle, timeout_ms) == 0

    def title(self):
        return MARKER + uuid.uuid4().hex[:10]

    def test_exit_status_both_modes(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = self.launch(*fixture("probe", "7"), native=native)
                self.owned_pids.add(run.event("probe")["pid"])
                self.assertEqual(run.wait(), 7, run.stderr)

    def test_station_and_desktop(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = self.launch(*fixture("probe"), native=native)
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
        run = self.launch(*fixture("window", title, "2"), native=native, timeout=60)
        info = run.event("window")
        self.owned_pids.add(info["pid"])
        self.check_window_state(info, native)
        if native:
            desktop = u.OpenDesktopW(info["desktop"], 0, False, 0x0001)
            self.assertTrue(desktop, "native desktop should exist while the fixture runs")
            u.CloseDesktop(desktop)
        host_seen = False
        while run.running():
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

    def test_hidden_window_default(self):
        self.check_hidden_window(False)

    def test_hidden_window_native(self):
        self.check_hidden_window(True)

    def test_root_exit_ends_descendants(self):
        run = self.launch(*fixture("tree", "0.5"))
        info = run.event("tree")
        self.owned_pids.update((info["pid"], info["grandchild"]))
        grandchild = self.hold(info["grandchild"])
        self.assertEqual(run.wait(), 0, run.stderr)
        # The launcher confirms zero active job processes before it exits.
        self.assertTrue(self.ended(grandchild, 100), "grandchild alive after launcher exit")

    def test_timeout_ends_process_tree(self):
        started = time.monotonic()
        run = self.launch(*fixture("tree", "300"), timeout=3)
        info = run.event("tree")
        self.owned_pids.update((info["pid"], info["grandchild"]))
        grandchild = self.hold(info["grandchild"])
        self.assertEqual(run.wait(), 124, run.stderr)
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("deadline expired", run.stderr)
        self.assertTrue(self.ended(grandchild, 100), "grandchild alive after launcher exit")

    def test_killed_launcher_ends_process_tree(self):
        for native in (False, True):
            with self.subTest(native=native):
                run = self.launch(*fixture("tree", "300"), native=native)
                info = run.event("tree")
                self.owned_pids.update((info["pid"], info["grandchild"]))
                root, grandchild = self.hold(info["pid"]), self.hold(info["grandchild"])
                self.assertFalse(self.ended(grandchild, 0))
                run.process.kill()  # abrupt TerminateProcess of the launcher
                run.wait()
                # No synchronous confirmation here: kill-on-close is asynchronous.
                self.assertTrue(self.ended(root, 3000), "root survived launcher termination")
                self.assertTrue(self.ended(grandchild, 3000), "grandchild survived launcher termination")

    def test_default_mode_clipboard_separate_from_host(self):
        # A leak would move the host counter on every attempt; unrelated copies
        # elsewhere in the session move it only occasionally, so allow retries.
        deltas = []
        for _ in range(3):
            text = self.title()
            before = u.GetClipboardSequenceNumber()
            if before == 0:
                # Zero means no clipboard access or no clipboard use yet in this
                # session (fresh CI runners): an unchanged zero would prove nothing.
                self.skipTest("host clipboard counter is 0; separation cannot be observed")
            run = self.launch(*fixture("clipboard", text))
            info = run.event("clipboard")
            self.owned_pids.add(info["pid"])
            self.assertEqual(run.wait(), 0, run.stderr)
            deltas.append(u.GetClipboardSequenceNumber() - before)
            self.assertEqual(info["roundtrip"], text)
            if deltas[-1] == 0:
                break
        self.assertEqual(deltas[-1], 0, f"host clipboard counter changed on every attempt: {deltas}")

    def test_clipboard_fixture_refuses_interactive_station(self):
        before = u.GetClipboardSequenceNumber()
        run = self.launch(*fixture("clipboard", self.title()), native=True)
        with self.assertRaisesRegex(AssertionError, "refusing clipboard write"):
            run.event("clipboard")
        self.assertEqual(run.wait(), 3, run.stderr)
        self.assertEqual(before, u.GetClipboardSequenceNumber())

    def test_concurrent_runs(self):
        modes = (False, False, False, True, True)
        runs = []
        for native in modes:
            title = self.title()
            runs.append((title, self.launch(*fixture("window", title, "3"), native=native, timeout=60)))
        infos = [run.event("window") for _, run in runs]
        self.assertTrue(all(run.running() for _, run in runs), "runs did not overlap")
        for info, native in zip(infos, modes):
            self.check_window_state(info, native)
        self.owned_pids.update(info["pid"] for info in infos)
        while any(run.running() for _, run in runs):
            for title, _ in runs:
                self.assertFalse(u.FindWindowW(None, title), title)
            time.sleep(0.05)
        self.assertEqual([run.wait() for _, run in runs], [0] * 5, [run.stderr for _, run in runs])
        self.assertEqual(len({info["desktop"] for info in infos}), 5, infos)

    @unittest.skipUnless(EDGE and edge_path(), "set AGENTDESKTOP_EDGE=1 with Edge installed")
    def test_edge_disposable_profile(self):
        for native in (False, True):
            with self.subTest(native=native):
                self.check_edge(native)

    def check_edge(self, native):
        with tempfile.TemporaryDirectory(prefix=self.title(), ignore_cleanup_errors=True) as work:
            profile = Path(work, "profile")
            page = edge_page(work)
            # A controller root keeps the job alive even where msedge.exe hands off
            # to a new browser process and exits (see README: bootstrap programs).
            run = self.launch(*fixture("edge", edge_path(), profile, page, "300"),
                              native=native, timeout=None if native else 45)
            info = run.event("edge", timeout=45)
            edge = edge_processes(profile)
            self.owned_pids.update(edge | {info["pid"]})
            handles = []
            for pid in edge:
                try:
                    handles.append(self.hold(pid))
                except OSError:
                    pass  # already ended
            if native:
                run.process.kill()
                run.wait()
            else:
                self.assertEqual(run.wait(60), 124, run.stderr)
            self.assertTrue(info["title"].startswith(RENDERED + ":visible:"), (info, run.stderr))
            self.assertGreater(len(handles), 2, "expected a live Edge process tree")
            self.assertTrue(all(self.ended(handle, 10000) for handle in handles), "Edge process survived")
            self.assertFalse(edge_processes(profile), "Edge processes remain")

    @unittest.skipUnless(EDGE and edge_path(), "set AGENTDESKTOP_EDGE=1 with Edge installed")
    def test_edge_direct_launch_leaves_nothing(self):
        """Direct msedge.exe: whether its root hands off and exits (status 0) or stays (timeout 124),
        no Edge process outlives the launcher."""
        with tempfile.TemporaryDirectory(prefix=self.title(), ignore_cleanup_errors=True) as work:
            profile = Path(work, "profile")
            run = self.launch(edge_path(), f"--user-data-dir={profile}", "--no-first-run",
                              "--no-default-browser-check", "--remote-debugging-port=0",
                              edge_page(work), timeout=15)
            deadline = time.monotonic() + 15
            while run.running() and time.monotonic() < deadline and not (profile / "Local State").exists():
                time.sleep(0.1)
            self.owned_pids.update(edge_processes(profile))
            code = run.wait(40)
            self.assertIn(code, (0, 124), run.stderr)
            if code == 124:
                # The root stayed as the browser: it must have really started.
                self.assertTrue((profile / "Local State").exists(), "Edge never initialized its profile")
            # With status 0 the root handed off and exited; the launcher ended the job
            # before the new browser process produced observable state.
            self.assertFalse(edge_processes(profile), "Edge processes outlived the launcher")
            print(f"\n  direct msedge.exe launcher status: {code} (0 = root handed off and exited)",
                  file=sys.stderr)

    def test_zz_host_desktop_untouched(self):
        """Runs last (alphabetical order): no owned window appeared or took focus on the user's desktop."""
        time.sleep(0.3)
        watch = self.watch
        new = dict(watch.new)
        owned = {hwnd: info for hwnd, info in new.items()
                 if info[0] in self.owned_pids or info[1].startswith((MARKER, RENDERED))}
        self.assertGreater(watch.samples, 10)
        self.assertEqual(owned, {}, f"owned windows on host desktop; all new windows: {new}")
        self.assertFalse({pid for _, pid in watch.foreground} & self.owned_pids,
                         "an owned process held the host foreground")
        self.assertEqual(watch.input_desktops, {"Default"}, "input desktop changed or was unavailable")


if __name__ == "__main__":
    unittest.main()
