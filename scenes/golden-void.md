# The Void

Phase 2 to phase 3 transition of the Golden Chicken boss fight.
Pre-rendered cutscene, AI-computed video, no game engine. Built from
two generated clips (swallow + return) stitched into one scene.

## Spec (Boss, 2026-11-16)

The chicken creates a black hole while still wearing its black
flames, gets sucked in, and comes back crazy and green with
bloodshot eyes, spitting acid.

Beats, in order:

1. Swallow: the chicken, coated in black flames, opens a black hole
   and is pulled into it.
2. Return: the same chicken comes back out of the void, deranged:
   green, bloodshot eyes, spitting acid.

Continuity rules (Boss rulings during iteration):

- The returning chicken is the SAME chicken that lost its mind, not
  a different monster. The first foot forward out of the void must
  not be a monster foot; the chicken keeps its own proportionate
  feet.
- The portal reads huge and central, with the whole chicken visible
  in profile.

Standing rules (all cutscene videos): no text anywhere, no health
bar, no HUD/UI in any beat, including the switch-back. Lanterns are
plain solid red and blank.

## Pipeline constraints

- Every generated clip is exactly 10 seconds, 1280x720. Longer
  scenes are stitched clips.
- 1080p deliverables are lanczos upscales of the 720p clips, never
  native detail.
- Video files are build outputs and are not tracked in this repo.
  Clips are referenced below by name and generation snapshot id.

## Iteration log

Swallow clip:

- Swallow v1 (snapshot `p2jrp6`): wings-spread flame-coated stand,
  the hole opens, the chicken is swallowed, empty-shop ending.
  Deviations: the flames came out orange, not black; the sequence
  goes fully into the void (the shop vanishes at t=5s). Superseded.
- Swallow v2 (snapshot `55m42h`): black flames with violet edges coat
  the bird, violent forced suction, a dozen eggs flying into the
  hole, the chicken tumbling in the vortex with eggs and noodles,
  ending on a dark aftermath floor fading to black.
  APPROVED (Boss: "perfect").

Return clip:

- Return v1 (snapshot `qmau2l`, chained from `p2jrp6`): the void
  re-opens, the green chicken spits glowing acid, deranged bloodshot
  close-up ending; the flames read as black smoke wisps. Superseded.
- Return v2 (snapshot `k8tb58`): menace walk; the portal reads small.
  Superseded.
- Return v3 (snapshot `7pgsqg`): Boss ruling: the first foot forward
  must not be a monster foot; same chicken that lost its mind. Portal
  huge and central, whole chicken in profile with its own
  proportionate feet.
- Return v4 (snapshot `v9sb0z`, chained from `7pgsqg`): the chicken
  is visible deep inside the void, emerges through the disc
  wings-spread, lands grounded with the portal behind it, bloodshot
  close hold. APPROVED (Boss: "that is the one!").

Stitch:

- Stitch v1: superseded by v2; the chicken emerged at about 11.5s.
- Stitch v2: see Current reference.

## Current reference

`golden-void-stitch-1080p-v2.mp4`, 17.25 seconds, 1920x1080:

- Swallow v2 (`55m42h`) trimmed to 0-9s.
- Return v4 (`v9sb0z`) starting at its 1s mark, so the chicken is
  already visible in the void.
- 0.75s dissolve between them.
- The chicken emerges at about 8.75s (was about 11.5s in v1).
- SILENT: no audio mix exists yet. A later mix swaps the audio only.

In-game playback: the Ramen-Time build at commit `082b2d5c` bundles a
720p rebuild of this stitch as `golden_void.mp4`, silent. A later mix
swaps that asset with no code change.

## Open items

- Audio mix: none exists yet. Boss decision (2026-11-17): the audio
  is generated after the visuals are done; until then the stitch and
  the in-game `golden_void.mp4` stay silent.
