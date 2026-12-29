+++
id = "shadows"
title = "Separate geometry from shadow artifacts"
topic = "visual"
roles = ["3d","creator","senior","author"]
paths = ["**/scene3d/**","**/view3d/**","**/*.frag"]
trigger = "Repeating shadow edges, lighting or height variation"
source = "Issue #734"
related = ".agents/skills/ogp-lush-cinematic/references/013-low-sun-shadow-edges-734.md"
+++

## Mechanism

A grazing sun magnifies small repetitive height offsets.

## Check

Hold camera and sun fixed, compare presets and map sizes. Compare step positions with caster heights, then vary elevation.

## Expected

Explain whether steps track object geometry or map resolution before prescribing a change.
