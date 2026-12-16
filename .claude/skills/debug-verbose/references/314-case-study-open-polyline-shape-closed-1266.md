# Case study: an open path polyline hit-tested its enclosed polygon (#1266)

The owner's plan had a `Kiesweg` PATH polyline (9 points) looping around a
4-vertex `GENERIC_POLYGON`. Double-clicking the polygon selected the path and
opened its vertex editor; the click was nowhere near the visible stroke.

- **Wrong theories.** Z-order or the polygon's own hit shape; the path's pen
  width; a stale bounding-rect cache. None held: the path was added after and
  above the polygon, and the click point was only inside the loop.
- **Evidence.** `PolylineItem.shape()` returned `super().shape()` for ordinary
  polylines; the dense-polyline branch built a `QPainterPathStroker` shape,
  the normal branch did not. Qt's `QGraphicsPathItem.shape()` closes an open
  subpath and returns a filled region, so the whole loop interior answered
  `contains()` (the same trap already noted for the sun map).
- **Cause.** Hit-testing used Qt's default path shape instead of the visible
  stroke.
- **Fix.** `PolylineItem.shape()` always builds the stroker-shaped cache for
  the current path and width, with the width widened by the painted path/fence
  style reach (`STYLES_PAINTED`) and the string-light reach where they apply;
  the cache key includes path and effective width. The dense branch reuses the
  same geometry.
- **Lesson.** For a custom QGraphicsPathItem, `shape()` is a hit-test contract,
  not a paint detail: an open subpath's Qt default is a filled region. Pin the
  view-level click with the overlay item added *first* (so the path sits on
  top); adding the polygon last makes the test pass with or without the fix.
- **Regression pins.** `tests/unit/test_polyline_hit_testing.py`
  (interior vs stroke, closed loop, painted style/string-light reach and the
  z-ordered `CanvasView.itemAt` case), and the updated sun-map label
  expectation in `tests/integration/test_sun_map_labels.py`.
