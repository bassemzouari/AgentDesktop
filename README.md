# AgentDesktop

Run trusted Windows executables on a private graphical desktop without switching your visible workspace.

AgentDesktop is a small, tool-independent Python command-line launcher. It uses Win32 window stations, desktop objects and Job Objects rather than a VM, Remote Desktop session or GUI interaction engine. It has no third-party Python runtime dependencies.

**Status:** experimental release candidate. The original local launcher was tested on Windows 11; this revised implementation requires its own lifecycle, graphical and clipboard qualification before release.

## Requirements

- 64-bit Python (3.12 is the initial tested interpreter).
- Windows 10/11 or Windows Server with the required Win32 process-creation APIs. Windows 11 is the initial test platform; other versions are not yet qualified.
- A session with permission to create the requested desktop and process. No service, additional sign-in or elevation is requested by the launcher.

## Usage

Download or clone this repository. Invoke the script directly; installation is unnecessary.

From an ordinary terminal, use a fresh log file. The child receives EOF on stdin and stdout/stderr go to the log:

```powershell
python agent_desktop.py --log run.log --timeout 120 -- python.exe -c "print('hello')"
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

Use absolute paths to trusted executables in automation. The launcher accepts direct .exe targets, including interpreter executables; batch files, shell links and protocol activation are outside its supported contract.

| Option | Meaning |
| --- | --- |
| `--native` | Use a new desktop in the interactive window station (WinSta0); the host clipboard is shared. |
| `--timeout SECONDS` | Positive finite timeout, measured after child resume. |
| `--log PATH` | Create a new combined output file; refuse to overwrite; stdin is NUL. |
| `--version` | Print the candidate version. |
| `--help` | Show CLI usage. |

The launcher normally propagates the child exit code; launcher errors return 2, timeout returns 124, and Ctrl+C returns 130. A child can itself return one of these values, so the exit code alone does not distinguish all causes. Diagnostic messages are sent to stderr.

## Execution modes

- **Default:** a unique desktop in a noninteractive window station named by Windows for the logon session. Its clipboard is separate from the interactive station's clipboard, but concurrent runs can share a noninteractive window station and its clipboard. This is not per-run clipboard isolation.
- **Native:** a unique desktop in WinSta0 for compatible native GUI automation. Native mode shares the interactive clipboard. Do not copy, cut or paste if preserving the user's clipboard is required.

The candidate uses creation-time job assignment and a kill-on-close Job Object, and explicitly lists inherited standard handles. It does not silently fall back to the visible desktop. The graphical behavior of the original implementation is not proof of the revised implementation's compatibility.

## Scope and limitations

AgentDesktop is **not a security sandbox**. A child runs with the caller's account and access rights. It can access files, the network, other processes and other desktop objects if Windows permits it. Use only trusted executables and task-owned application profiles. Do not use it as an access-control boundary.

- No screenshots, accessibility tree, click automation or physical input injection are implemented. Use an appropriate external automation tool for compatible apps.
- Shell activation, packaged apps, existing single-instance applications, and external brokers can create windows or side effects outside the launcher-controlled process tree. They are not supported as isolation guarantees.
- Direct console handles are deliberately refused in this candidate; use `--log` or redirect all standard streams. No fallback to a visible console.
- Windows lock, sleep, hibernation, extended workloads, nested restricted jobs and broad framework compatibility remain unqualified. Sleep suspends execution.
- A kill-on-close job requests termination when its last handle closes; it is not application-level graceful shutdown or a transaction rollback.
- The launcher is a single-process CLI, not a thread-safe library or a persistent service.

## Related projects

[Offstage Windows](https://github.com/LippInc/offstage-windows) focuses on hidden Windows GUI tests; [hidden-desktop](https://github.com/xyjk0511/hidden-desktop) includes private-desktop automation helpers. These projects already implement overlapping private-desktop and lifecycle capabilities. AgentDesktop focuses on a minimal dependency-free launcher with explicit default and native modes, rather than replacing their automation features.

Win32 references: [window stations](https://learn.microsoft.com/en-us/windows/win32/winstation/window-stations), [CreateWindowStationW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createwindowstationw), [desktop creation](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createdesktopexw), [process attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute), [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

## Tests and development

```powershell
python -B -m unittest discover -s tests -v
```

The current suite is a CLI and basic redirected-I/O smoke suite, not a complete desktop acceptance suite. See RELEASE-CHECKLIST.md for the release gate. No third-party automation binaries, personal profiles or workstation evidence are included.

License: MIT.
