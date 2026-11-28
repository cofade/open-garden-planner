## 30. Pictures that fail loudly, an agent's unseen engine, a ground tile in slices (#809, #736, #475)

Concept: docs §8.29.15 (pictures), §8.29.5 (ground bake); decisions: ADR-072 addendum (#809),
ADR-034 addendum (#736); lessons: PF-E3D-36 (and the entries beside it). Measured on the dev box
(NVIDIA GeForce RTX 3090, Direct3D 11; PyQt6 / PyQt6-Qt6 6.12.0), 2026-11-28, with five other
agents sharing the GPU.

**A lost device (#809)**

- **Qt 6.12's Direct3D 11 backend has no switch that loses the device on demand.** The strings
  of `Qt6Gui.dll` and `Qt6Quick.dll` name `QT_D3D_ADAPTER_INDEX`, `QT_D3D_DEBUG_BREAK`,
  `QT_D3D_FLIP_DISCARD`, `QT_D3D_MAX_FRAME_LATENCY`, `QT_D3D_NO_FLIP`, `QT_D3D_NO_SUBALLOC`,
  `QT_D3D_NO_VBLANK_THREAD`, `QT_D3D_STABLE_POWER_STATE` and "Device loss detected in
  Present() / ResizeBuffers() / during swapchain creation" — nothing that simulates one. A
  driver reset (TDR, `dxcap -forcetdr`) hits every process on the card: never on a shared GPU.
  So tests emit Qt's own `QQuickWindow.sceneGraphInvalidated` inside a real frame
  (`tests/integration/capture_device_loss_child.py`); what is pinned is the host's handling.
- **What reaches the GUI thread safely:** `sceneGraphInvalidated` and `sceneGraphError`,
  queued (`Quick3DHost._DeviceWatch`). `QCoreApplication.sendPostedEvents(watch,
  QEvent.Type.MetaCall.value)` delivers exactly that receiver's queued calls — no other slot
  of the app runs — so `capture` asks before and after its frame whether the device was lost.
  Never a Qt message handler beside a shown window (`qt_messages.py`: it deadlocks).
- **A 4K readback without memory is fatal inside Qt** (seen in #743's work: "Failed to create
  readback staging texture … 0x8007000e", then an access violation). Nothing can catch it, so
  a picture that does not fit is not asked for: `Quick3DHost.memory_headroom()` = min(DXGI 1.4
  `IDXGIAdapter3::QueryVideoMemoryInfo` local Budget − CurrentUsage (vtable entry 14), the
  system's `ullAvailPageFile`). Measured with no device open in the process: Budget 23,344 MB,
  CurrentUsage 0 on the RTX 3090; the Microsoft Basic Render Driver has no local segment
  (Budget 0 → unknown). `capture_need_bytes` = 1.25 × the targets' line through 320 MiB at 1080p and 520 MiB at 4K (reference 021's +450 / +650 MB less the +130 MB kept without them) + 16 B/px readback: 431 MiB at 1080p, 776 MiB at 4K. One rate from the 4K point alone (96 B/px) under-asked 1080p by half.
- **A readback of a target nothing was drawn into is all black.** A plain sky (compatibility
  mode) is ONE colour but not black: `_nothing_drawn` tests black, not "one colour".

**A ground tile in slices (#475)** — QPainter's raster engine, not the engine, but the 3D
ground's: a clip rect does NOT shorten rasterising (a comb of 4,096 vertices: 1.36 s whole,
10.9 s in clipped bands of 64 rows); a band VIEW (a `QImage` over the band's rows of the same
bytes, `sip.voidptr(address + row * stride)`) splits the price by rows, bit for bit. A
`QPicture` recorded once and replayed per band is bit for bit the direct paint for fills and
plain, wide and textured strokes — not for a translucent styled path's rim (device-tiled masks).
A hairline and a dashed pen are clipped and stepped at the DEVICE's edge: painted on a device
that holds the whole record on the plan, the tile is the canvas's pixels (0 px off, from 664 and
720).

**An agent's unseen engine (#736)** — measured with `probe`-style children and the render tier
(`view3d_capture_driver.py` `agent_unseen`, `agent_detail`):

- **A hidden window renders no picture.** Embedded in a hidden pane, or a top-level window hidden
  after it was shown: `HIDDEN`, `isExposed()` False, `isSceneGraphInitialized()` True — and
  `captureItem.grabToImage(...)` returns None; `grabWindow()` returns the window's own frame
  (360 × 260, 320 × 240), not the capture view. Do not route a picture through it.
- **An unseen tool window renders like a shown one.** Flags `Tool | FramelessWindowHint |
  WindowTransparentForInput | WindowDoesNotAcceptFocus | WindowStaysOnBottomHint`,
  `_q_showWithoutActivating`, opacity 0, at (-30000, -30000): `wait_ready` True, `LIVE`, exposed,
  1280 × 720 captures 42–98 ms. A `release_cached_resources()` and a hide/show count no
  `sceneGraphInvalidated`. A sky-only shot there reads mean 189.8, std 10.4 (not black).
- **A warm unseen engine's memory plateaus:** 100 agent pictures (640 × 360) in the real app:
  committed 1,566 → 1,822 MB over the first 40, then flat (1,814 MB at 100); only 5 frames were
  presented in that time (13 → 18). DXGI `CurrentUsage` for the process read 10–120 MB meanwhile —
  it does not track Qt's device here, so the headroom's GPU half is about the budget alone.
- **The darkest real pictures are not black:** a December 02:00 night 640 × 360: mean 29.0, 0.1 %
  black pixels; with photo mode at -2 EV and vignette 1: mean 5.7, 1.9 % black —
  `_nothing_drawn` False for both.
- **Where its first start's freeze goes** (`QT_LOGGING_RULES=qt.scenegraph.time.renderloop=true`,
  `QT_FORCE_STDERR_LOGGING=1`, every workspace/host/sync/forge/look call timed): our Python 0.14 s
  (engine start) + 0.55–0.69 s (first pass); Qt's render thread 2.0–2.4 s (first frame) and
  7.9–9.5 s (first full scene: `time in renderer: preprocess=…`), which the GUI thread waits for
  at a sync (`Frame prepared … blockedForSync=8526 ms`). With every producer of ours frozen, an
  `UpdateRequest` still reached the window 0.2 s into the long frame (an event filter on the
  view sees it): Qt Quick's own. Holding `UpdateRequest` while a frame the GUI started
  (`afterAnimating`, GUI thread) is not presented (`frameSwapped`), and `requestUpdate()` once it
  is (`host._UnseenPacer`): longest stall 6.9–7.2 s → 2.40–2.53 s, stalls summed 11.3–11.9 s →
  4.1–4.2 s (A/B interleaved, three each); the first exposure's 2.0–2.5 s remains (an Expose
  cannot be held).
- **Upgrade-only plant detail** (`ForgeWorker.agent_eyes`): a close agent camera far from the view,
  against the view moved there: 17.46 levels mean (p99 149) before, 0.0 after; 44 plants finer,
  none coarser.
