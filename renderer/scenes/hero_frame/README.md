# Hero frame: Golden Chicken Phase 2 in the ramen shop

One still frame, 2560x1440, rendered 2026-11-16 on PS5Killer with
the verified Windows CPU PBRT build. The rendered PNG/EXR are NOT
in this repo; they live in the workspace. This directory holds the
scene sources and the render record.

## Shot

- Subject: Golden Chicken Phase 2 (Blackflame Phoenix), 3/4 view,
  center-frame, head turned slightly toward camera, black flame
  shroud coating the body (pitch-black jagged upward-licking
  tongues, dense clustering, faint violet edges).
- Pose: FROZEN. Clip `black_flame_burst`, key 2, t = 0.70 s.
- Camera: perspective + thin-lens DOF (schema type `thinlens`),
  position [-3.915, 2.968, 4.311], lookAt [0, 1.75, -0.3], fov 40,
  lensradius 0.15, focal distance on the eye (eye centroid
  (0.184, 2.543, 0.58), focal distance about 5.56).
- Setting: the ramen shop. Warm lantern practicals behind, cool
  rim light, steam shafts, wooden counter and floor, shallow DOF.
- Standing rule: no text anywhere. Lanterns plain solid red and
  blank. Verified visually in the final frame.

## Scene sources

- `../gen_hero_frame.py` — the generator. Deterministic:
  re-running reproduces `hero_frame.json` byte-identically
  (verified). Tuning knobs are at the top of the file.
- `../hero_frame.json` — the generated scene (118 meshes,
  63 materials, 10 textures). SHA-256
  `98f10e940877f6448e55d0398c50a2e68e28911689dbb60fcee240779451e530`
  (spp 1024, the rendered configuration).
- `cages.json` — loop-subdivision cages for the 9 subdivided
  parts. SHA-256
  `b1e8755e64fe0066fced7fe259637eb3fe8f80d800f3b49d6b3ea0ad09b1b5ab`.
- `materials.json` — the 42-part material plan (diffuse +
  coateddiffuse only; colors from the Forge sidecar). SHA-256
  `cfba454ff8b2c5eb745c4cff3426485e4a0d1f43ff810823cb37cb9c5f7d2a43`.
- `parts/*.ply` — 42 ASCII per-part PLYs from the Forge export
  (442 cage tris, 3,934 output tris).
- `make_textures.py`, `make_flame_emission.py` — regenerate the
  texture maps byte-identically. The maps themselves are NOT
  committed (see below).

Asset paths in `hero_frame.json` are relative (`hero_frame/parts/…`,
`hero_frame/textures/…`); the converter resolves them against the
scene file's directory and emits absolute paths in the `.pbrt`.

## Texture maps (regenerated, not committed)

Run the two scripts in this directory to regenerate the maps.
Regeneration was verified byte-identical twice (from the detail
directory and from this committed layout). Expected SHA-256:

| Map | SHA-256 |
| --- | --- |
| `feather_bump.png` | `c61816f13f60cad2c7dd85d2721c4f3c84a1922a3f4d0da6667491a198c99630` |
| `feather_mix.png` | `4bea2253379ad8c9e37ca305c552360e8002a672c64e86fae624d01afb59c28e` |
| `flame_emit_A.png` | `61030572ae827c3e34eff9dd6b7367dbed7a19a9e9c944384a69a32c2bee49f4` |
| `flame_emit_B.png` | `8d752f1be9fb4b8b57c7a279dc44918693e036134ca92f56d57403edaa7432f9` |
| `scale_bump.png` | `3246c0ed99122f7f130b0174d9d25474caa96e8ceb25632e2ebe248f03d12190` |
| `skin_bump.png` | `d7e4b0deb09192b9ecd9d3984384428eac99271df036dab1790cb75b99dd2d34` |

Material rules (verified): subdivided parts get 3D fbm bump only
(`loopsubdiv` returns no UVs; imagemaps on them repeat per
triangle). Imagemaps only on the 33 plymesh parts. True
displacement rejected (splits seams). Bump amplitudes 0.03
(imagemaps), 0.06 (fbm). No roughness imagemaps are used, so the
converter's roughness guard is moot for this scene.

Flame design (verified in isolation, then in the full frame):
near-black diffuse + image-modulated TWO-SIDED area lights
(scale 6.0, tuned down from 8 against violet spill in the lit
shop) + violet rim lights. Emission images are geometry-derived
from the plate UVs. Rejected with evidence: rim-only, uniform
emission, volume, subdividing plates.

## Render record (the frame as rendered)

| Item | Value |
| --- | --- |
| Machine | PS5Killer, AMD Ryzen 9 5900X, 24 threads, 64 GB RAM |
| Binary | `C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe` (CPU-only; banner "built Nov 16 2026 at 14:01:18"; no `--gpu` flag exists in this build) |
| PBRT source | `mmp/pbrt-v4` at `20e41fd83789f12550e2c31b2047898c9e20e46c` (see `pbrt.lock.json`) |
| Command | `pbrt.exe --seed 0 --nthreads 24 --spp 1024 --outfile hero_frame.exr --write-partial-images hero_final.pbrt` |
| Resolution | 2560x1440 |
| spp | 1024 (chosen by the ladder below) |
| Integrator | `volpath`, maxdepth 5 (volumes required: bounded steam media) |
| Denoiser | none (no denoiser exists on the CPU path; convergence from spp alone) |
| Seed | 0 |
| Render time | 2662.53 s PBRT-reported (44m 22s); wall 44m 25s (14:51:05 to 15:35:30 EST, 2026-11-16) |
| Output | `hero_frame.exr`, 13,221,683 bytes, Half, 0 infinite, 0 NaN. SHA-256 `cad0502ab868559d5adc05b0d92543c0d48d873c563d452309bda7e5cfce2741` |
| Peak memory | not observed (no memory probe was run during the render) |

Staging: the converter runs on the VM (Python is absent on the
PC); only the `.pbrt` + `parts/*.ply` + regenerated `textures/*.png`
transfer to the PC (under `C:\Users\muse-build.PS5KILLER\hero-frame\`,
never project trees or shared folders). The emitted `.pbrt`'s
absolute VM asset prefix is rewritten to the PC staging prefix
before transfer (50 asset refs: 33 PLY + 5 imagemap + 12 flame
files). Renders run in a foreground SSH session (detached launches
die when the session ends: sshd job-object reaping); outcome is
verified from log + status-marker files.

## Tonemap

```
imgtool convert --aces-filmic --outfile hero_frame.png hero_frame.exr
```

VM `imgtool` (same PBRT commit). No `--scale`, no `--maxluminance`:
the PBRT-v4 ACES filmic curve as implemented, unmodified. Result:
2560x1440 RGB, 0 pure-white pixels (no clipped whites), 2640
pure-black pixels (0.07%, the flame interiors, intended).
SHA-256 `1f968048b54066bc878fefca0c86e6ed44678e9d40d446b7ee170dda66ec1459`.

## SPP ladder (640x360, volpath, seed 0, 24 threads)

| spp | PBRT render time | Wall | MSE vs 1024 | MRSE vs 1024 |
| --- | --- | --- | --- | --- |
| 16 | 2.63 s | 4.27 s | 0.021674111 | 1.8293191 |
| 64 | 10.47 s | 12.49 s | 0.004745444 | 0.05550309 |
| 64 (repeat) | 10.55 s | 12.32 s | determinism repeat, see below | |
| 256 | 42.13 s | 43.96 s | 0.0023728479 | 0.009972929 |
| 1024 | 169.52 s | 171.51 s | reference | reference |

Choice: 1024 spp. At 256 spp the steam region still showed visible
volumetric speckle in a 2x crop; at 1024 spp the same crop is
clean (fine uniform grain only, reading as atmosphere). Noise is
per-pixel, so the 640x360 comparison transfers to 1440p. The
extrapolated 1440p cost (169.52 s x 16 = 2712 s) matched the
measured 2662.53 s within 2%. Going beyond 1024 would be
gold-plating: the 1024 crop is already clean.

A 720p composition check (1280x720, 64 spp, volpath, 41.2 s)
preceded the ladder and fixed framing, lantern color, rim-light
wash, and DOF before the final render.

## Determinism check

Two reduced-res renders at the same spp on the same PC
(`ladder64` / `ladder64b`, 640x360, 64 spp): pixel-identical.
`imgtool diff --metric MSE` reports no differences, and the
ACES-tonemapped PNGs hash identically
(`e3fafbc204d80bce4be3c078b58f64b7d75aa1f2229b6f0b986841d051630794`).
The EXR file hashes differ because the header embeds render-time
metadata; the pixels do not. A second full 1440p render was not
run (not required).

## Verification checklist (final PNG, visual)

- Chicken reads as Golden Chicken Phase 2: yes.
- Flames coat the body with violet edges: yes, dense black
  tongues with violet edges, clinging.
- No text anywhere; lanterns blank: yes.
- No geometry holes: yes.
- Noise justified by spp: yes, fine uniform grain in haze only,
  no fireflies.
- Crest readable: yes (full-res crop).
- DOF reads shallow: yes (foreground stool and background soft,
  head/eye sharp).

## GPU orbit clip (2026-11-17)

A 10 s path-traced camera orbit of this scene, rendered on the RTX
3090 Ti with the GPU build (`renderer/README.md`, GPU build status)
and denoised with OptiX. Boss's request: a path-traced, GI-denoised
shot that looks as good as the hardware allows, GPU time no object.

Setup on PS5Killer (all outside the repo):

- Scene: copy of `hero_frame.json` + `hero_frame/` in
  `C:\Users\PS5Killer\pbrt-gpu\hero-work\` (the scripts write
  `textures/` next to themselves, and `textures/` is not
  gitignored, so they never run in the repo).
- Textures: regenerated with numpy 2.4.6, Pillow 13.0.0, scipy
  1.17.1 (venv `C:\Users\PS5Killer\pbrt-gpu\venv`). The file hashes
  do NOT match the table above (the scripts note hashes only
  reproduce with the same numpy/PIL versions; the original versions
  were not recorded). Same seeds and code; visually checked in the
  renders. New hashes: feather_bump `d3adf35b...`, feather_mix
  `f42dff57...`, flame_emit_A `de08add8...`, flame_emit_B
  `f72ed952...`, scale_bump `35973e98...`, skin_bump `dbb198d7...`.
- Camera: `make_orbit_keys.py` (this directory) rotates position AND
  lookAt about the vertical axis through the eye centroid, so the
  thin-lens focus on the eye stays exact; one keyframe per frame
  (true arc), smoothstep ease. Range -15 to +35 deg chosen from a
  6-angle preview sheet (-30 to +45): -30 is mostly blank wall, +45
  flattens to front-on; no clipping, lanterns blank, no text.

GPU ladder, 1920x1080, one frame (+10 deg), volpath maxdepth 5,
GBuffer film, OptiX-denoised, MSE vs the denoised 4096 spp frame:

| spp | Frame wall | PBRT render | Denoised MSE vs 4096 |
| --- | --- | --- | --- |
| 256 | 26.90 s | 14.7 s | 0.0000262 |
| 1024 | 67.43 s | 55.4 s | 0.0000099 |
| 4096 | 231.51 s | 219.6 s | reference |

(Raw, un-denoised MSE is dominated by fireflies and not meaningful
here.) At 256 the denoiser smears the feather/scale texture; 1024
is visually close to 4096 in a 2x crop. Chosen: 4096 spp, because
GPU time was not a constraint and residual per-frame noise becomes
temporal flicker in motion. GPU vs CPU: the same scene at 640x360,
64 spp renders in 0.84 s on the GPU vs 10.47 s on the CPU (ladder
above).

Job (`C:\Users\PS5Killer\pbrt-gpu\jobs\hero-orbit\run.sh`, runs a
frozen snapshot of the renderer scripts in `tools/`; resumable by
re-running it, `--skip-existing` keeps finished frames):

```
make_orbit_keys.py keys.json --frames 240 --start-deg -15 --end-deg 35
render-clip.sh hero_frame.json keys.json - --width 1920 --height 1080 \
  --spp 4096 --seed 0 --device gpu --format exr --film gbuffer \
  --allow-large --no-video --skip-existing --frames-dir frames-exr
denoise-frames.sh frames-exr frames-png --skip-existing
```

Launched 2026-11-17 02:24 EST; GPU at 100%, 7.85 GB VRAM, ~218 s per
frame, ~15.4 h estimated for 240 frames. Outputs (not in git):
`frames-exr/` (GBuffer EXR, ~42 MB/frame), `frames-png/` (denoised,
ACES filmic), `job.log`, `STATUS`. Stitching to mp4 needs ffmpeg
(absent on the PC).

## Cost extrapolation for multi-frame work

Measured: 44.4 min per 2560x1440 frame at 1024 spp on this
hardware. A 240-frame scene at the same settings, rendered
serially, is about 177.6 hours (7.4 days). Parallel frame
dispatch, a GPU build, or a lower spp with a denoiser are the
levers; none exists yet. See the Phase 2-full notes in the
integration report for the full gap list.
