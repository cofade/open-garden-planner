# Plant Forge control cost table (#1229, control #1230)

Measured row from the paired benchmark summary; unknown hardware rows are explicitly `untested`.

| hardware | status | driver | size | wind | ao | cold_creation_p50_ms | cold_creation_p90_ms | warm_lookup_median_ms | edit_p95_ms | presentation_gap_p50_ms | presentation_gap_p95_ms | peak_resident_mesh_bytes | swap_count | note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Intel64 Family 6 Model 183 Stepping 1, GenuineIntel / NVIDIA GeForce RTX 4070 | measured | Direct3D11 / Qt 6.12.0 | 960x540 | running (strength 2.5) | on (bias 1.4 cm) | 8.099 | 23.894 | 0.327 | 58.919 | 16.951 | 37.235 | 50319984 | 97 | paired with base/candidate ratios in paired_benchmark; presentation timing is visible frame gaps; base cold p50/p90 8.2718/23.6665 ms |
| low-power laptop / integrated GPU (untested) | untested | unknown | untested | unknown | unknown | untested | untested | untested | untested | untested | untested | untested | untested | unknown hardware: not available for this run; #1229 requires measurement on real low-power hardware |
| software adapter WARP/llvmpipe (untested) | untested | unknown | untested | unknown | unknown | untested | untested | untested | untested | untested | untested | untested | untested | unknown hardware: compatibility adapter not measured for the live sweep |
| other hardware/driver (untested) | untested | unknown | untested | unknown | unknown | untested | untested | untested | untested | untested | untested | untested | untested | unknown hardware: not measured on this machine |
