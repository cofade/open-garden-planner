# Case study: a fullscreen grab already had the new size (PR #1178)

- **Symptom:** Both Windows fullscreen lifecycle tests failed at `('fullscreen_at_once', 'grab')` on the PR and on its base.
- **Wrong theory:** A synchronous window resize always leaves the render target one frame behind.
- **Key observation:** The immediate grabs measured 5120 × 1440 standalone and 2557 × 1440 embedded, with the probe in the expected position.
- **Root cause:** The test required a stale-target refusal solely because the window had resized. Qt had already rendered the new size.
- **Lesson:** Judge the frame, pick and projection against the new window size, or require the stale-target refusal. Count stale reads within each immediate look. The paint-blocking scenarios still exercise the stale-target path directly.
