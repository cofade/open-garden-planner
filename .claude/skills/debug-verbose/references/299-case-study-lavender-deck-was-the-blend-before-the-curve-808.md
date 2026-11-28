# Case study: the lavender deck was a blend before the tone curve (#808)

**Symptom.** Under the hours-of-sun drape the 3D decking read lavender: the board's noon
shot (bench plan, High) gave (166, 160, 171), Lab a* +4.3 / b* -4.9, where the 2D map lays a
slate blue over the same deck. The lawn under the same drape read cyan.

**Wrong theories.**

1. *The deck's material (wood specular, SSR).* Not touched by the drape; the bare frame's
   deck is tan. Never needed a toggle once the probes below explained the pixels.
2. *Linear-light alpha blending alone* (`lerp(ground, ramp, alpha)` in linear, then the
   curve). Refuted by the first probe: at a share of 0.25 the deck read B 171 and the lawn
   B 155, both ABOVE the ramp's 141 and their own bases - no alpha blend of those two
   colours can make that. The colour the drape delivers was not the ramp colour.
3. *The depth fog (a bluish grey).* Fog on and off read alike at every probe patch (the
   frames differ only farther away).

**Key evidence.** Swap the drape's look-up table, nothing else: an OPAQUE drape of the
share-0.25 colour read (63, 122, 189) for its legend (52, 88, 141) - the overlay colour is
lifted by the tone curve (`overlay.frag` cancelled the exposure only). Black at alpha 0.5
kept 0.65 of a sunlit deck's red but 0.47 of its blue: the blend happens before the
compressive curve, so a bright warm surface's red survives under a blue drape. The
top-down truth view (no curve) read the ramp's linear values, as designed.

**Root cause.** Qt blends a translucent material in scene-linear light before the filmic
curve; an unlit overlay colour is therefore not its legend colour, and the 2D map's sRGB
composite cannot be reproduced by an alpha blend.

**Fix.** Outside the truth view the drape writes the radiance whose picture is its legend
(the inverse of a FIT of the measured curve) and covers 1.25 x its alpha (ADR-063
addendum). Opaque (54, 85, 137); a decking slab 8.0 Lab units from the 2D composite (14.0
before); a residual mauve on a sunlit deck is recorded. `SCREEN_TEXTURE` - the only
display-space blend - builds the IBL cube that crashes 6.12 (PF-E3D-17).

**Lesson.** Before blaming what lies under an overlay, measure the overlay ALONE (opaque)
and the blend's keep (black at alpha 0.5) at fixed patches - two frames that separate
"what colour arrives" from "how it mixes". A fitted model of the pipeline missed a sunlit
deck by 25 levels; the probe of the candidate fix, not the model, decided it.
