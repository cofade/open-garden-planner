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
  (Budget 0 → unknown). `CAPTURE_BYTES_PER_PIXEL` = 96 (ADR-072: +650 MB held for a 4K capture).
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
