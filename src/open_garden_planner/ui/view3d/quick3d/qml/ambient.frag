// The garden's life (Phase 17 L5.2, L5.4): unlit. Leaves and butterflies are lit by
// uLight (the key light and the sky's, linear); fireflies and the bulbs of the garden
// lights GLOW - their colour is light of their own, bright enough for the bloom.
VARYING vec4 vColor;
VARYING vec2 vUV;
VARYING float vKind;
VARYING float vGlow;

void MAIN()
{
    int kind = int(vKind + 0.5);
    vec2 p = vUV - vec2(0.5);
    if (kind == 0) {          // a leaf: an ellipse with a midrib
        if (p.x * p.x / 0.25 + p.y * p.y / 0.11 > 1.0)
            discard;
        float rib = 1.0 - 0.25 * (1.0 - smoothstep(0.0, 0.05, abs(p.y)));
        FRAGCOLOR = vec4(vColor.rgb * uLight * rib, vColor.a);
    } else if (kind == 1) {   // a wing pair (#808): a forewing and a hindwing on the body
        // vUV: x from the wing's rear (0) to its front (1), y from the body out (0..1);
        // one rounded oval per wing read as a chevron
        // squares as dot products: pow() of a negative base is undefined in GLSL
        vec2 f = (vUV - vec2(0.60, 0.50)) / vec2(0.34, 0.50);
        vec2 h = (vUV - vec2(0.30, 0.30)) / vec2(0.28, 0.30);
        float fore = dot(f, f);
        float hind = dot(h, h);
        if (min(fore, hind) > 1.0)
            discard;
        float root = mix(0.55, 1.0, smoothstep(0.0, 0.5, vUV.y));
        // the forewing's tip is darker (a white's black tip, a peacock's dark apex)
        float tip = fore < hind ? smoothstep(0.55, 0.95, fore) * smoothstep(0.55, 0.85, vUV.y) : 0.0;
        vec3 wing = vColor.rgb * root * (1.0 - 0.55 * tip);
        // the body: a dark line along the hinge
        if (vUV.y < 0.07 && vUV.x > 0.12 && vUV.x < 0.96)
            wing = vec3(0.05, 0.045, 0.04);
        FRAGCOLOR = vec4(wing * uLight, vColor.a);
    } else {                  // a firefly or a bulb: a soft glow
        float r = length(p) * 2.0;
        float core = smoothstep(1.0, 0.0, r);
        // a bulb: a small hot centre in a warm halo that stays under the tone curve's
        // shoulder - one bright colour all over drew the lantern heads white at night
        // exposure (3D review of L5)
        vec3 light = kind == 2 ? vec3(1.3, 1.9, 0.35) * 2.2
                   : mix(vec3(1.0, 0.48, 0.13), vec3(2.6, 1.7, 0.75) * 1.6, smoothstep(0.35, 0.0, r));
        float alpha = core * core * vGlow;
        if (alpha <= 0.002)
            discard;
        FRAGCOLOR = vec4(light, alpha);
    }
}
