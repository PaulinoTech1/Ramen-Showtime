# Plan: path-traced remakes of Depths of Darkness and The Void

Status: PROPOSAL for Boss (2026-11-17). Nothing below is built yet
except where marked DONE.

## Why the MP4s cannot simply be "re-rendered"

`depths-of-darkness-fall-stitch-v3-1080p.mp4` and
`golden-void-stitch-1080p-v2.mp4` are AI-generated video. Path
tracing renders light through a 3D scene (geometry, materials,
lights, camera); there is no 3D scene behind those videos. A
path-traced remake means rebuilding every beat as an animated 3D
scene and rendering it. The approved stitches stay as the reference
for beats, timing, and framing.

## Rendering approach (what "insane" means technically)

| Requested | What we use | Why |
| --- | --- | --- |
| Path tracing + global illumination | PBRT-v4 `volpath` on the RTX 3090 Ti (`--gpu`). DONE | Unbiased GI including volumes (steam, smoke, the void). |
| GI denoising | OptiX AI denoiser (`imgtool denoise-optix`) with albedo + normal guides from `--film gbuffer`. DONE | The production denoiser for offline renders; guides keep edges and texture. |
| "Bilateral path tracing" (taken as bidirectional, BDPT) | Not used for final frames | PBRT's BDPT is CPU-only (Boss chose GPU-only) and the scenes need volumes; volpath at high spp converges these scenes. |
| SVGF | Not used | SVGF is a real-time filter for ~1 sample/pixel game frames. Offline we can afford 1000+ samples/pixel, so the right tool is high spp + OptiX denoising. Residual flicker is handled by spp (see ladder) and, if needed, temporal OptiX denoising (later item). |

## What has to be built

1. Animation in the renderer (code). Today only the camera moves.
   Approach: a per-shot Python generator (like `gen_hero_frame.py`)
   that emits one scene JSON per frame with posed geometry, plus a
   render-clip mode that takes a list of per-frame scenes. Add
   object transforms and PBRT motion blur (`ActiveTransform`,
   shutter) for the fast beats (fall, suction, tumble). Estimate:
   2-3 days of work, verified on Cornell first.
2. A hero-quality chicken. The current model is the low-poly game
   mesh (3,934 triangles, flat flame plates). Path tracing makes its
   light real but cannot add detail. Needs a detailed model
   (subdivided body, real feather geometry, beak/eye detail) and
   rigged poses for every beat. Source: Ramen Forge (poses exist as
   clips, e.g. `black_flame_burst`), which this work has NOT touched
   (off limits without Boss's word).
3. Effects, per scene:
   - Depths of Darkness: the fall onto the shop floor, spilled ramen
     (bowls, noodles, broth), a touch of blood, black flames growing
     into living armor, guttering lanterns, the hard cut to the game
     look, the cluck pose.
   - The Void: black flames with violet edges, the black hole (a
     volumetric swirling medium with a light-eating core), violent
     suction with a dozen eggs and noodles, the tumble in the vortex,
     the aftermath floor fading to black; the return: chicken deep in
     the void, emerging wings-spread through a huge central disc,
     landing grounded, green with bloodshot eyes, glowing acid,
     bloodshot close hold. Same chicken, its own proportionate feet.
   Flames: animated emissive plates (the verified static design)
   first; volumetric flames only if a density source is available
   (no fluid simulator is installed).
4. Standing rules on every frame: no text, no HUD, lanterns plain
   solid red and blank; 1080p native this time (not an upscale).

## Render budget (measured basis)

Measured on the hero scene, 1920x1080, GPU (ladder in
`scenes/hero_frame/README.md`, GPU orbit clip): 67 s/frame at
1024 spp, 232 s/frame at 4096 spp. Remake scenes will be heavier
(volumes, more geometry); assume 2-4x per frame. Depths (20 s) +
Void (17.25 s) at 24 fps = 894 frames:

| spp | Hero cost | x2 | x4 |
| --- | --- | --- | --- |
| 1024 | 16.6 h | 33 h | 67 h |
| 4096 | 57.6 h | 115 h | 230 h |

So a full 4096 spp remake is roughly 5-10 days of GPU time; 1024
spp (visually close after denoising) is 1.5-3 days. Each beat gets
a low-spp review render before its long render.

## Phases (each ends with a Boss review)

1. DONE: GPU path + OptiX denoise pipeline, hero orbit shot (proof
   of look on existing assets).
2. Animation support in the renderer (item 1), proven on Cornell.
3. Asset decision: Forge access, model detail target, which beat
   first. Needs Boss.
4. One beat end to end (proposal: The Void swallow, 9 s), reviewed
   at low spp before the long render.
5. Remaining beats, then the stitches (picture locked), then audio
   (Boss: audio is generated after the visuals are done).

## Decisions needed from Boss

- Permission to read/export from Ramen Forge (poses, model).
- Detail target for the chicken (game-faithful vs. film-detailed).
- Which beat to build first.
