# AgentDesktop

Launch trusted, compatible Windows executables on a private graphical desktop for development and testing. Brokered, packaged, or system-spawned UI can still appear on the interactive desktop.

AgentDesktop is a small, tool-independent Python command-line launcher. It uses Win32 window stations, desktop objects and Job Objects rather than a VM, Remote Desktop session or GUI interaction engine. It has no third-party Python runtime dependencies.

**Status:** experimental initial release (0.1.0). Qualified on Windows 11 (build 26300) with 64-bit Python 3.12 by the opt-in integration suite described under Tests; other Windows versions and broad application compatibility are not qualified.

## Requirements

- 64-bit Python (3.12 is the initial tested interpreter).
- Windows 10/11 or Windows Server 2016+ with the required Win32 process-creation APIs. Windows 11 is the initial test platform; other versions are not yet qualified.
- A session with permission to create the requested desktop and process. No service, additional sign-in or elevation is requested by the launcher.

## Usage

Download or clone this repository. Invoke the script directly; installation is unnecessary.

From an ordinary terminal, use a fresh log file. The child receives EOF on stdin and stdout/stderr go to the log:

```powershell
python agent_desktop.py --log run.log --timeout 120 -- "C:\Path\To\Python\python.exe" -c "print('hello')"
```

With a parent process that supplies redirected pipes or files, omit `--log` to inherit those streams. Example:

```python
import subprocess
import sys

result = subprocess.run(
    [sys.executable, "agent_desktop.py", "--timeout", "30",
     "--", sys.executable, "-c", "print('hello')"],
    input="", capture_output=True, text=True,
)
print(result.returncode, result.stdout)
```

Use absolute paths to trusted executables in automation (replace the example path with your interpreter path). Bare names use Python's Windows executable search, which may include the current directory; the child receives the resolved absolute path as argv[0]. The launcher accepts direct .exe targets, including interpreter executables; batch files, shell links, known packaged-app execution aliases and protocol activation are outside its supported contract.

| Option | Meaning |
| --- | --- |
| `--native` | Use a new desktop in the interactive window station (WinSta0); the host clipboard is shared. |
| `--timeout SECONDS` | Positive finite timeout, measured after child resume; the cleanup confirmation can add up to five seconds. |
| `--log PATH` | Create a new combined output file; refuse to overwrite; stdin is NUL. |
| `--version` | Print the candidate version. |
| `--help` | Show CLI usage. |

The launcher normally propagates the child exit code; launcher errors return 2, timeout returns 124, and Ctrl+C returns 130. A child can itself return one of these values, so the exit code alone does not distinguish all causes. Diagnostic messages are sent to stderr. If the launcher cannot confirm that job accounting reaches zero active processes within five seconds after requesting cleanup, it reports an error (exit 2) rather than successful cleanup. An output log may remain if launch fails before the child starts; a retry must use a new path.

## Execution modes

- **Default:** a unique desktop in a noninteractive window station named by Windows for the logon session. Its clipboard is separate from the interactive station's clipboard, but concurrent runs can share a noninteractive window station and its clipboard. This is not per-run clipboard isolation.
- **Native:** a unique desktop in WinSta0 for compatible native GUI automation. Native mode shares the interactive clipboard. Do not copy, cut or paste if preserving the user's clipboard is required.

The launcher uses creation-time job assignment and a kill-on-close Job Object, and explicitly lists inherited standard handles. It does not intentionally fall back to the visible desktop after a launch error.

In default mode, windows are created and rendered (Edge reports `document.visibilityState` as `visible`), but `IsWindowVisible` returns false for every window because the desktop root window of a noninteractive station is never visible. Tools that filter windows by that flag may skip them; native mode reports normal visibility.

## Scope and limitations

AgentDesktop is **not a security sandbox**. A child runs with the caller's account and access rights. It can access files, the network, other processes and other desktop objects if Windows permits it. Use only trusted executables and task-owned application profiles. Do not use it as an access-control boundary.

- No screenshots, accessibility tree, click automation or physical input injection are implemented. Run a compatible automation controller as the launched executable; its compatible task-owned children normally inherit its desktop; that behavior is not yet qualified for the revised launcher. Cross-station GUI access is not a supported interface.
- Shell activation, packaged apps, existing single-instance applications, external brokers, crash reporters, system dialogs and child processes that request new consoles can create visible UI or side effects outside the launcher-controlled process tree. Do not use this utility where such effects are unacceptable. These cases are not qualified; no crash-reporting or desktop security settings are changed.
- Direct console handles are deliberately refused in this candidate; use `--log` or redirect all standard streams. No fallback to a visible console.
- Windows lock, sleep, hibernation, Ctrl+C delivery, extended workloads, nested restricted jobs and broad framework compatibility remain unqualified. Sleep suspends execution.
- The lifetime of the job is tied to the initial executable, not to the last descendant. When that executable exits, or on timeout or interruption, the launcher requests termination of remaining members of its own job and checks job accounting. Bootstrap programs that exit before their workers finish are not supported. For example, on the tested Windows 11 machine `msedge.exe` (Edge 158) started a separate browser process and exited at once, so a direct launch returned 0 and the browser was terminated with it; on a GitHub-hosted runner the same command kept its root process as the browser. Behavior depends on the installation, so launch a controller instead, such as a script that starts the browser and drives it over CDP; the integration suite does this. Abrupt launcher termination, interruption during setup, or another interruption during cleanup relies on kill-on-close without synchronous confirmation. The returned status describes the initial executable, not the success of its descendants; forced termination may use that same status, even zero. A zero accounting count is not an application-level graceful shutdown, proof of all external side effects ending, or a transaction rollback.
- The launcher is a single-process CLI, not a thread-safe library or a persistent service.

## Related projects

[Offstage Windows](https://github.com/LippInc/offstage-windows) focuses on hidden Windows GUI tests; [hidden-desktop](https://github.com/xyjk0511/hidden-desktop) includes private-desktop automation helpers. These projects already implement overlapping private-desktop and lifecycle capabilities. AgentDesktop focuses on a minimal dependency-free launcher with explicit default and native modes, rather than replacing their automation features.

Win32 references: [window stations](https://learn.microsoft.com/en-us/windows/win32/winstation/window-stations), [CreateWindowStationW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createwindowstationw), [desktop creation](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createdesktopexw), [process attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute), [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

## Tests and development

```powershell
python -B -m unittest discover -s tests -v
```

The default suite (also run in CI) covers CLI and redirected-I/O smoke checks, static 64-bit Win32 structure layout assertions, and mocked job-accounting and executable-validation unit tests.

The runtime qualification suite is opt-in because it creates desktops and processes in the signed-in session. Run it from an unlocked session on `WinSta0\Default` (it refuses to run elsewhere):

```powershell
$env:AGENTDESKTOP_INTEGRATION = "1"; $env:AGENTDESKTOP_EDGE = "1"
python -B -m unittest discover -s tests -v
```

It launches only task-owned fixtures (and, with `AGENTDESKTOP_EDGE`, Edge with a temporary profile) and checks: exit status, window station and desktop in both modes, windows that never appear on or take focus from the user's desktop, destruction of the native desktop, process-tree cleanup on root exit, timeout and abrupt launcher termination, default-mode clipboard separation (by change counter only; the user's clipboard is never read or written), five overlapping concurrent runs, and headed Edge rendering and cleanup. The user's desktop is sampled every 50 ms: no window owned by the tests may appear or take focus, and the input desktop must not change; unrelated new windows are reported but not attributed. It is evidence for the tested machine, not a compatibility guarantee. See RELEASE-CHECKLIST.md for the release gate. No third-party automation binaries, personal profiles or workstation evidence are included.

License: MIT.
