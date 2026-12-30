// Water (ported from the L0 spike, ADR-048): the water colour keeps its HUE in
// every mood - the sun and the sky set only its BRIGHTNESS (their luminance) -
// and the sky reflection is scaled by uReflect.
//
// albedo = vertex colour x the part's tint, both linear (the spike read one colour
// for every pond from a uniform; here the mesh carries it, like every other kind).
// When the part carries the plan's water picture (uHasFill: ground ponds and raised
// pools since #1273, #627) that picture is the albedo, weighted by the mesh's own
// shade (the natural pond's olive multiplier keeps its hue).
//
// #1273: gentle wind ripples (three directions in plan space, slow drift on the
// wind clock) tilt the normal used by the sun, the glint and the sky probe; a subtle
// tone ripple keeps the surface alive when the reflection is not facing the viewer.
// The sky reflection is a Fresnel term over the plan's own probe (so sun, moon and
// sky colour stay truthful) with soft cloud-like patches drifting across it, and a
// steady F0 so the sky reads at ordinary viewing angles as well as at grazing ones.
// Settled at wind time 0 in stills: the ripples are deterministic.
//
// Why not a PrincipledMaterial (measured on the spike's bench board, golden hour):
// its image-based sky reflection turned the pond lavender (hue 284 vs the 2D
// 205.5); specularAmount, fresnelScale and fresnelPower do not reach that
// reflection, roughness 0.3 only got to 239 and blew the morning sun glint over the
// whole pond, and even a matte pond is tinted to 225 by the blue sky fill.
//
// qt_sampleDiffuse / qt_sampleGlossy are Qt Quick 3D's own probe samplers
// (orientation, RGBE decode and probe exposure included); re-check them after any
// Qt upgrade. This shader ships ONLY with the Qt-message check of the render tier
// active: a shader that does not compile is a warning, and the frame still renders.
float waterLuma(vec3 c)
{
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

// #1320: the item's effective pattern transform (angle_deg, scale, offset_x, offset_y):
// matches the 2D canvas brush and the Texture UV mapping of the principled path.
// Identity (0, 1, 0, 0) is exactly the raw UV0. Only the fill picture uses it; the
// water's ripples and normal stay in plan-space UV0.
vec2 fillUV(vec2 uv)
{
    float angle = radians(uFillTransform.x);
    float c = cos(angle);
    float s = sin(angle);
    vec2 p = uv * 256.0 - uFillTransform.zw;
    return vec2(c * p.x + s * p.y, -s * p.x + c * p.y) / (max(uFillTransform.y, 1e-6) * 256.0);
}

// #1273: the ripple field - three travelling waves whose wavelengths are ~69, 43
// and 30 cm in plan space (UV0 is in 256 cm tiles), weighted 0.38 / 0.34 / 0.28 so
// the first wave does not stripe a SOLID pond (3D review round 1). Returns the slope
// (gradient of the height field) so the normal leans with the crests.
// The angular speeds are whole cycles per the 3600 s wind-clock wrap (401, -487 and
// 659 cycles; waterCloud 10 cycles on each axis, so its 2.3 / 1.7 / 3.1 / 1.1 / 4.7
// harmonics are the whole cycles 23 / 17 / 31 / 11 / 47), so the phases are seamless.
vec2 waterRippleSlope(vec2 uv, float time)
{
    vec2 p = uv * 6.2831853;
    vec2 g = vec2(0.0);
    g += vec2(0.84, 0.54) * cos(dot(p, vec2(0.84, 0.54)) * 3.7 + time * 0.69987703) * 0.38;
    g += vec2(-0.47, 0.88) * cos(dot(p, vec2(-0.47, 0.88)) * 5.9 - time * 0.84997535 + 1.3) * 0.34;
    g += vec2(0.62, -0.78) * cos(dot(p, vec2(0.62, -0.78)) * 8.6 + time * 1.15017198 + 4.1) * 0.28;
    return g;
}

float waterRippleHeight(vec2 uv, float time)
{
    vec2 p = uv * 6.2831853;
    float h = sin(dot(p, vec2(0.84, 0.54)) * 3.7 + time * 0.69987703) * 0.38;
    h += sin(dot(p, vec2(-0.47, 0.88)) * 5.9 - time * 0.84997535 + 1.3) * 0.34;
    h += sin(dot(p, vec2(0.62, -0.78)) * 8.6 + time * 1.15017198 + 4.1) * 0.28;
    return h;
}

// The water's normal: the mesh's up-facing normal tilted by the ripple slopes (about
// 4 degrees at their steepest - subtle at the product's ordinary 3D distances). UV0 is
// the plan-space tile coordinate; it is passed in from MAIN (the varying is only in
// scope there), and the tilted normal is written back to NORMAL for every lighting
// function.
vec3 waterNormal(vec3 n, vec2 uv, float time)
{
    vec2 slope = waterRippleSlope(uv, time) * 0.075;
    return normalize(vec3(n.x + slope.x, n.y, n.z - slope.y));
}

// Soft cloud-like patches in the reflected sky, anchored to the reflected direction
// (so they move with the waves and with the viewing angle). Multiplies the probe's
// own radiance, keeping its hue and the time of day.
float waterCloud(vec2 plane, float time)
{
    vec2 q = plane * 2.4 + vec2(time * 0.01745329, time * 0.01745329);
    float c = sin(q.x * 2.3 + sin(q.y * 1.7 + 0.6)) * 0.55
            + sin(q.y * 3.1 - q.x * 1.1 + 2.1) * 0.30
            + sin((q.x + q.y) * 4.7 + 4.3) * 0.15;
    return smoothstep(-0.45, 0.45, c);
}

// The screen door of a faded part (L2.4, #386): the same 4 x 4 ordered dither as
// screen.frag. A COPY of water.frag with this block and the discard in MAIN added
// (test_quick3d_qml pins it): the look shader carries no discard, so nothing changes
// while no part fades.
float screenDoor2(vec2 a)
{
    a = floor(a);
    return fract(dot(a, vec2(0.5, a.y * 0.75)));
}

float screenDoor(vec2 a)
{
    return screenDoor2(0.5 * a) * 0.25 + screenDoor2(a);
}

void MAIN()
{
    if (screenDoor(FRAGCOORD.xy) >= uOpacity)
        discard;
    // the plan's own water picture when the part has one (a ground pond or raised
    // pool, #627/#1273); its sRGB bytes are linearised with the ground's own
    // polynomial and weighted by the mesh's shade (natural ponds are olive-green)
    vec3 base = VAR_COLOR.rgb * uTint;
    if (uHasFill > 0.5)
    {
        vec3 srgb = texture(uFill, fillUV(UV0)).rgb;
        base = srgb * (srgb * (srgb * 0.305306011 + 0.682171111) + 0.012522878)
               * VAR_COLOR.rgb;
    }
    // subtle crest/trough tonal variation, zero-mean so the fill's mean hue holds
    base *= 1.0 + 0.05 * waterRippleHeight(UV0, uTime);
    BASE_COLOR = vec4(base, 1.0);   // linear
    NORMAL = waterNormal(NORMAL, UV0, uTime);
    // #958: Qt's Ultra SSR pass reads ROUGHNESS; keeping it above the sharp-mirror
    // threshold avoids mirror-like house reflections on pools while SPECULAR_LIGHT
    // and IBL_PROBE below still use uRough for crisp sun glints and sky Fresnel.
    ROUGHNESS = uSsrRough;
    METALNESS = 0.0;
    SPECULAR_AMOUNT = 0.5;
}

void DIRECTIONAL_LIGHT()
{
    DIFFUSE += BASE_COLOR.rgb * uBody * waterLuma(LIGHT_COLOR) * SHADOW_CONTRIB
             * max(dot(NORMAL, TO_LIGHT_DIR), 0.0);
}

// THE SUN'S GLINT (#803): the direct light's specular, GGX with Schlick's Fresnel for
// water (F0 0.02), its peak soft-capped at uGlintCap (linear radiance before the look's
// exposure): Qt's own glint at roughness 0.02 clipped a white blob over 3-6 % of a
// pond seen at the mirror angle of a morning sun. Above the cap the glint saturates
// smoothly instead of clipping; below it, it is GGX as before.
void SPECULAR_LIGHT()
{
    vec3 halfway = normalize(TO_LIGHT_DIR + VIEW_VECTOR);
    float ndl = max(dot(NORMAL, TO_LIGHT_DIR), 0.0);
    float ndv = max(dot(NORMAL, VIEW_VECTOR), 1e-4);
    float ndh = max(dot(NORMAL, halfway), 0.0);
    float alpha = uRough * uRough;
    float alpha2 = alpha * alpha;
    float denom = ndh * ndh * (alpha2 - 1.0) + 1.0;
    float distribution = alpha2 / (3.14159265 * denom * denom);
    float k = 0.5 * alpha;
    float visibility = 0.25 / ((ndl * (1.0 - k) + k) * (ndv * (1.0 - k) + k));
    float fresnel = 0.02 + 0.98 * pow(1.0 - clamp(dot(halfway, VIEW_VECTOR), 0.0, 1.0), 5.0);
    vec3 glint = LIGHT_COLOR * SHADOW_CONTRIB * (distribution * visibility * fresnel * ndl);
    float peak = max(max(glint.r, glint.g), glint.b);
    float capped = uGlintCap * (1.0 - exp(-peak / uGlintCap));
    SPECULAR += glint * (peak > 1e-6 ? capped / peak : 0.0);
}

void IBL_PROBE()
{
    // compiled without a light probe too (L1.2 sets none; L1.4 adds the sky): the
    // samplers exist only when Qt includes its probe library
    // L7 (#391): a SkyMaterial lights the scene through IBL_PROBE() too, but Qt 6.12
    // leaves QSSG_ENABLE_LIGHT_PROBE false then - the pond went black under the
    // atmosphere sky. SAMPLE_PROBE_GLSLLIB is the include guard of Qt's probe
    // samplers: defined exactly when qt_sampleDiffuse / qt_sampleGlossy exist
#if QSSG_ENABLE_LIGHT_PROBE || defined(SAMPLE_PROBE_GLSLLIB)
    DIFFUSE += BASE_COLOR.rgb * uBody * waterLuma(qt_sampleDiffuse(NORMAL).rgb) * AO_FACTOR;
    float ndv = clamp(dot(NORMAL, VIEW_VECTOR), 0.0, 1.0);
    // #1273: a gentle Fresnel (F0 0.12, power 4, cap 0.50) over the plan's probe, with a
    // wider cloud-tone band (0.55..1.45) so the soft sky patches read at ordinary viewing
    // angles; still the probe's own hue and the day's own light. 3D review round 1: the
    // 0.07+0.93 curve with uReflect 0.60 turned golden-hour ponds grey-lavender
    float fresnel = 0.12 + 0.38 * pow(1.0 - ndv, 4.0);
    vec3 reflected = reflect(-VIEW_VECTOR, NORMAL);
    vec3 sky = qt_sampleGlossy(NORMAL, VIEW_VECTOR, uRough).rgb;
    sky *= mix(0.55, 1.45, waterCloud(reflected.xz, uTime));
    SPECULAR += uReflect * fresnel * sky;
#endif
}
