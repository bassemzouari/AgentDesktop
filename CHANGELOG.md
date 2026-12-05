# Changelog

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
