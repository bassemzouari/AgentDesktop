# Release gate

Status for 0.1.0. Evidence is for the tested machine (Windows 11 build 26300, 64-bit Python 3.12.10, Edge 158); no compatibility or security guarantees are made beyond it.

- [x] Preserve the working launcher separately; develop a standalone release.
- [x] Distinguish the execution modes and explicitly document supported scope.
- [x] Add source-only distribution and basic CLI smoke tests.
- [x] Record source provenance: no identified third-party source files or license conflicts (not an independent legal clearance).
- [x] Qualify exit status, timeout and process-tree cleanup on root exit, timeout and abrupt launcher termination. Ctrl+C delivery remains unqualified.
- [x] Qualify hidden graphical execution in both modes, station membership, desktop visibility and native desktop destruction using task-owned fixtures.
- [x] Qualify default-mode clipboard separation (by change counter only) and five concurrent runs without interacting with personal application data.
- [x] Verify headed Edge rendering and cleanup with disposable profiles through a controller root; document direct msedge.exe as an unsupported bootstrap.
- [x] Independent review of the runtime source; review of the qualification harness before publication.
- [x] Verify Windows CI for the default suite.
- [x] Verify release contents contain no private workstation paths, evidence, profiles, credentials or third-party binaries.
- [ ] Tag and publish the verified experimental release.

Run the opt-in integration suite (see README) on each Windows version or application you intend to rely on. A predecessor's acceptance run is not a substitute for testing a revised launcher.
