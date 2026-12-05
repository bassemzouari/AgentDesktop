# Release gate

The standalone candidate is intentionally not a qualified public release yet.

- [x] Preserve the working launcher separately; develop a standalone candidate.
- [x] Distinguish the execution modes and explicitly document supported scope.
- [x] Add source-only distribution and basic CLI smoke tests.
- [ ] Establish exact source provenance and redistribution review.
- [ ] Qualify the exact candidate's exit/timeout/cancellation and process-tree cleanup under normal and abnormal termination.
- [ ] Qualify hidden graphical execution in both modes, station membership and desktop visibility using task-owned fixtures.
- [ ] Qualify clipboard behavior, concurrent runs and resource cleanup without interacting with personal application data.
- [ ] Verify desktop and browser compatibility using dedicated disposable profiles.
- [ ] Complete independent review of the exact source and resolve material findings.
- [ ] Verify Windows CI for the supported scope.
- [ ] Verify release contents contain no private workstation paths, evidence, profiles, credentials or third-party binaries.
- [ ] Tag and publish the verified experimental release.

A prior acceptance run of the predecessor is useful evidence of feasibility, not a substitute for testing the revised candidate. No public compatibility or security guarantees are made beyond observed evidence.
