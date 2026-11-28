// The night dome (#806): a sphere around the eye, kilometres out. What the fragment shader
// needs is the direction a point is SEEN in from the camera drawing it (the view's own, or
// a capture view's beside it): its world position, minus CAMERA_POSITION there - so the
// dome need not be centred on that camera exactly. Engine frame (x east, y up, z south).
VARYING vec3 vWorld;

void MAIN()
{
    vWorld = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
    POSITION = MODELVIEWPROJECTION_MATRIX * vec4(VERTEX, 1.0);
}
