## Case study: a bare tree in a green report (#839)

The winter PDF appeared to have 34,190 green pixels. A stale sprite or a lost
season in the PDF painter would have shown a leafy tree. The tagged paint trace
reported `foliage=False` on all six calls. `[EXPORT] 3 12 34190` singled out the
PDF and the rendered page showed bare branches above a green footer. The default
TREE tint also shifted a pink petal's blue channel just below green
(`[PIGMENTS] 384 47 118 -2`). Measure the tree's region and sample the painted
colours after the wash. See `tests/integration/test_seasonal_sprites.py`.

An extreme finite harvest offset also reached paint. The traceback ended in
`math.ceil(hi * 7)` with `OverflowError: cannot convert float infinity to integer`.
A finite input alone cannot guarantee a finite result. Check the conversion to
days before rounding it in the shared phenology evaluator.

### Case study — calendar windows without geometry and redundant redraws

A tomato in the June plan had white tree blossoms even though the calendar
agreed with 3D. A probe over all 130 recipes logged `[ACCENT] tomato False True`
with only foliage, fruits and wood in the mesh. The white default turned a
missing blossom into a colour choice. Check the actual parts and the pixel
difference when each accent is removed.

The allotment also repainted mature plants on each animated tick. Over 365
days the trace counted 78,140 updates for unchanged radii. After checking
organ presence and comparing discrete states, `[TIMELINE] 216 78140 242 242 0`
showed 242 updates for 242 changes and zero missed changes. This counts 2D
item updates, a separate measurement from 3D regrowth passes.
