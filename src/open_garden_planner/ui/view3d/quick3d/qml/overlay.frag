// The analysis overlays (Phase 17 L2, #386): unlit vertex colour. An Unshaded
// material still goes through the view's exposure and tone curve (ogp-3d-renderer
// 16), so the colour is divided by the exposure here: the arcs and the hours-of-sun
// ramp keep their colour from noon to night (3D review of #386: at night's exposure
// 2.4 they washed out to near white). uExposure is 1 for the shade layer, whose
// colour is a MULTIPLIER of what lies under it (Garden.qml), not a light.
//
// The hours-of-sun drape outside the truth view (uLegendTrue 1, #808): Qt blends a
// translucent material in scene-linear light BEFORE its filmic tone curve, and the curve
// lifts an unlit colour - an opaque drape at share 0.25 read (63, 122, 189) for its legend
// (52, 88, 141), and the compressed bright red of a sunlit deck stayed under a blue drape:
// lavender (ADR-063 addendum). So the drape writes the radiance whose picture IS its legend
// colour - a FIT of the measured curve (Hejl-Burgess-Dawson of 1.65 x the radiance, then
// the view's saturation and contrast), not Qt's own formula - and covers a quarter more:
// blended before the curve, a legend alpha let the ground through too much. Measured: a
// decking slab under the drape 8.0 Lab units from the 2D map's composite (was 14.0).
VARYING vec4 vColor;

// the radiance whose picture is the legend colour (linear, its own sRGB: the 2D map's)
vec3 legendRadiance(vec3 legend, float saturation, float contrast)
{
    vec3 c = max(legend, vec3(0.0));
    vec3 s = mix(12.92 * c, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
    s = (s - 0.5) / contrast + 0.5;
    float l = dot(s, vec3(0.2126, 0.7152, 0.0722));
    vec3 y = clamp(l + (s - l) / saturation, 1.0e-4, 0.999);
    vec3 a = 6.2 * (y - 1.0);
    vec3 b = 1.7 * y - 0.5;
    vec3 x = (-b - sqrt(max(b * b - 0.24 * a * y, 0.0))) / (2.0 * a) + 0.004;
    return min(x / 1.65, vec3(1.0));
}

void MAIN()
{
    vec3 color = vColor.rgb;
    float alpha = vColor.a;
    if (uLegendTrue > 0.5) {
        color = legendRadiance(color, uGradeSaturation, uGradeContrast);
        alpha = min(alpha * 1.25, 1.0);
    }
    FRAGCOLOR = vec4(color / uExposure, alpha);
}
