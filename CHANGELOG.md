# Changelog

## 0.1.0 (2026-12-05)

Initial experimental release; runtime source unchanged from 0.1.0rc2 apart from the version.

- Add an opt-in runtime qualification suite (`AGENTDESKTOP_INTEGRATION=1`, optional `AGENTDESKTOP_EDGE=1`) with task-owned fixtures: station/desktop placement, host-desktop non-interference, native desktop destruction, process-tree cleanup on root exit, timeout and abrupt launcher termination, default-mode clipboard separation, concurrency and headed Edge with a disposable profile.
- Document that `IsWindowVisible` is false for all windows in default mode, and that `msedge.exe` can behave as a bootstrap program (installation-dependent), so browsers need a controller root.

## 0.1.0rc2 (unreleased)

- Request termination of remaining members of the owned job and check the active-process count before reporting ordinary completion.
- Reject abbreviated CLI options and known packaged-app execution aliases.
- Clarify process lifetime, unsupported UI scenarios, log-file failure behavior and executable resolution.
- Add focused unit coverage for cleanup accounting and error paths.
- Keep graphical and lifecycle integration qualification as a release gate.

## 0.1.0rc1 (unreleased)

- Extract a standalone, dependency-free Windows launcher from the private-desktop pilot.
- Separate desktop creation from process execution.
- Assign the process to a kill-on-close job at creation via extended startup attributes.
- Explicitly select standard handles; reject unsupported console handles rather than falling back.
- Add an exclusive combined log file option, finite positive timeout validation and version output.
- Document isolation limitations and test scope.

This is a release candidate, not a published or fully qualified release.
