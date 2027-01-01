## Case study: preflight tried to resolve a fake fixture SHA

The compact reporting test ran Git before checking presentation. A JSON fence
error would have stopped parsing first. A disposable probe logged
`[PREP] same selection? False` and Git resolving the fixture ref b.
Preflight imported the function by value while the fixture patched the history
module. Resolve the selection through that module so replay and preparation
use the same source. Keep a real bare-remote test alongside the protocol fixture.

Evidence: https://github.com/cofade/open-garden-planner/issues/1347
