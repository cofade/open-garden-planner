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
