// The night dome (#806): the plan's own moon with its true phase, and the stars, ADDED
// to the sky behind them (One/One blending; the view's exposure and tone curve follow,
// as for every unlit surface). Nothing is drawn below the horizon.
//
// THE MOON. uMoonDir points at it, uSunDir at the sun (below the horizon at night):
// the disc is a sphere lit from uSunDir, so its phase AND the tilt of its terminator
// are the geometry of that night - a waxing moon is lit on the sunset side, and the
// southern hemisphere sees it the other way up by construction. Its size is its true
// apparent radius (uMoonRadius, degrees). The dark side keeps a trace of earthshine.
//
// THE STARS. A fixed procedural field on the celestial sphere: a direction is turned
// into celestial coordinates through the star axes (RA 0h, RA 6h, the north pole, in
// the engine frame), so the field turns with the sidereal time about the pole at the
// place's latitude. Each cell of a cube grid holds at most one star (a hash, no
// texture); a star is a Gaussian about a pixel wide, measured in angle, so it neither
// grows with the picture nor crawls while the camera moves.
VARYING vec3 vWorld;

float hash13(vec3 p3)
{
    p3 = fract(p3 * 0.1031);
    p3 += dot(p3, p3.zyx + 31.32);
    return fract((p3.x + p3.y) * p3.z);
}

vec3 hash33(vec3 p3)
{
    p3 = fract(p3 * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yxz + 33.33);
    return fract((p3.xxy + p3.yxx) * p3.zyx);
}

// celestial direction of a cube-grid point: face (0..5), uv in [-1, 1]
vec3 faceDir(float face, vec2 uv)
{
    if (face < 0.5) return normalize(vec3(1.0, uv.x, uv.y));
    if (face < 1.5) return normalize(vec3(-1.0, uv.x, uv.y));
    if (face < 2.5) return normalize(vec3(uv.x, 1.0, uv.y));
    if (face < 3.5) return normalize(vec3(uv.x, -1.0, uv.y));
    if (face < 4.5) return normalize(vec3(uv.x, uv.y, 1.0));
    return normalize(vec3(uv.x, uv.y, -1.0));
}

vec3 stars(vec3 c, float pixel)
{
    vec3 a = abs(c);
    float face;
    vec2 uv;
    if (a.x >= a.y && a.x >= a.z) {
        face = c.x > 0.0 ? 0.0 : 1.0;
        uv = c.yz / a.x;
    } else if (a.y >= a.z) {
        face = c.y > 0.0 ? 2.0 : 3.0;
        uv = c.xz / a.y;
    } else {
        face = c.z > 0.0 ? 4.0 : 5.0;
        uv = c.xy / a.z;
    }
    const float CELLS = 180.0;          // per face edge: about 0.5 degrees a cell
    vec2 grid = (uv * 0.5 + 0.5) * CELLS;
    vec2 cell = floor(grid);
    vec3 h = hash33(vec3(cell, face * 17.0 + 3.0));
    if (h.x > 0.075)                    // most cells are empty
        return vec3(0.0);
    vec2 at = (cell + 0.2 + 0.6 * h.yz) / CELLS * 2.0 - 1.0;
    vec3 star = faceDir(face, at);
    float angle = acos(clamp(dot(star, c), -1.0, 1.0));
    float sigma = 0.6 * pixel;
    float shape = exp(-0.5 * angle * angle / (sigma * sigma));
    // magnitudes: many faint, a few bright (a steep power of a uniform hash)
    float m = hash13(vec3(cell.yx, face + 7.0));
    float brightness = 0.025 + 0.9 * pow(m, 9.0);
    vec3 tint = mix(vec3(0.78, 0.85, 1.0), vec3(1.0, 0.9, 0.76), hash13(vec3(cell, face + 11.0)));
    return tint * brightness * shape;
}

float blob(vec2 p, vec2 at, float radius)
{
    float d = length(p - at) / radius;
    return 1.0 - smoothstep(0.55, 1.0, d);
}

// the moon's dark seas, roughly where the near side shows them (disc coordinates:
// x to the viewer's right, y towards the celestial pole), as a soft shade on the disc
float maria(vec2 p)
{
    float shade = 0.0;
    shade = max(shade, blob(p, vec2(-0.28, 0.45), 0.25));   // Imbrium
    shade = max(shade, blob(p, vec2(0.18, 0.40), 0.15));    // Serenitatis
    shade = max(shade, blob(p, vec2(0.33, 0.12), 0.20));    // Tranquillitatis
    shade = max(shade, blob(p, vec2(0.66, 0.30), 0.10));    // Crisium
    shade = max(shade, blob(p, vec2(-0.58, 0.05), 0.33));   // Procellarum
    shade = max(shade, blob(p, vec2(-0.18, -0.33), 0.16));  // Nubium
    shade = max(shade, blob(p, vec2(0.58, -0.08), 0.13));   // Fecunditatis
    return shade;
}

void MAIN()
{
    vec3 d = normalize(vWorld - CAMERA_POSITION);
    vec3 color = vec3(0.0);
    float pixel = max(length(fwidth(d)) * 0.7071, 1e-5);   // radians a pixel spans
    // the air near the horizon dims what is behind it
    float above = smoothstep(0.0, 0.08, d.y);
    if (uStars > 0.0 && d.y > 0.0) {
        vec3 c = vec3(dot(d, uStarX), dot(d, uStarY), dot(d, uStarZ));
        color += stars(c, pixel) * uStars * above;
    }
    if (uMoon > 0.0) {
        vec3 m = normalize(uMoonDir);
        vec3 s = normalize(uSunDir);
        float radius = radians(uMoonRadius);
        float along = dot(d, m);
        vec3 off = d - m * along;                       // its length is sin(angle)
        vec3 p3 = off / sin(radius);                    // in disc radii
        float r = length(p3);
        float edge = pixel / radius;
        float cover = 1.0 - smoothstep(1.0 - edge, 1.0 + edge, r);
        if (along > 0.0 && cover > 0.0 && d.y > -radius) {
            vec3 normal = p3 - m * sqrt(max(0.0, 1.0 - min(r * r, 1.0)));
            float lit = smoothstep(-0.04, 0.06, dot(normal, s));
            vec3 up = normalize(uStarZ - m * dot(uStarZ, m));
            vec3 right = cross(m, up);
            vec2 face = vec2(dot(p3, right), dot(p3, up));
            float albedo = 1.0 - 0.33 * maria(face);
            // low in the sky the moon is dimmer and warmer, as the sun is
            float height = smoothstep(-0.01, 0.25, m.y);
            vec3 air = mix(vec3(1.0, 0.72, 0.45) * 0.55, vec3(1.0), height);
            vec3 surface = vec3(0.98, 0.96, 0.91) * albedo * (lit + 0.015) * 0.30;
            color += surface * air * cover * uMoon * step(0.0, d.y);
        }
        // a faint aureole by the lit share of the disc (1 - m.s) / 2
        float angle = acos(clamp(along, -1.0, 1.0));
        float lit_share = 0.5 * (1.0 - dot(m, s));
        float halo = 0.012 * lit_share * exp(-max(angle - radius, 0.0) / (5.0 * radius));
        color += vec3(0.75, 0.82, 1.0) * halo * uMoon * above * step(radius, angle);
    }
    FRAGCOLOR = vec4(color, 0.0);
}
