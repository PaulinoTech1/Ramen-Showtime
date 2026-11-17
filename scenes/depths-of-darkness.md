# The Depths of Darkness

Phase 1 to phase 2 transition of the Golden Chicken boss fight.
Pre-rendered cutscene, hyper-realistic computed video, no game engine.

## Spec (Boss, 2026-11-16)

Setting: INSIDE a ramen shop. Wooden counter, stools, hanging paper
lanterns, steam rising from broth pots, warm interior light.

Beats, in order:

1. The golden rooster falls to the floor of the ramen shop, among
   spilled ramen: knocked-over bowls, scattered noodles, spilled
   broth pooling on the floorboards.
2. It conjures pitch-black jagged upward-licking flames (Amaterasu
   standard, dense, clinging).
3. It stumbles into the flames.
4. The flames surround the chicken and take its form as living armor
   over its gold body.
5. Hard cut from the hyper-realistic render to the normal stylized
   low-poly game look of the same gold chicken wearing black flames,
   shown by the visual style change only, with no UI and no text.
6. The scene ENDS with a loud cluck of a rooster, clearly audible, as
   the last thing in the video. Visually: the chicken throws its head
   back and clucks as the last beat.

The chicken shows damage: cracked and scorched gold feathers, dulled
gold. A touch of blood on the ground, a small amount only, mixed near
the spilled ramen, restrained, not gore. It stays gold at the end,
wearing living black flames as armor.

Lighting: cinematic. Volumetric shafts of light cutting through steam
and smoke. Strong chiaroscuro contrast, deep rich shadows. Warm
lantern practicals that gutter and die as the black flames grow. A
cold desaturated rim light on the gold feathers against absolute
black. Shallow depth of field, filmic color, anamorphic cinematic
framing. The flames do not illuminate, they devour light.

Standing rules: no text anywhere, no health bar, no HUD/UI in any
beat. The black flames feel like evil itself: they move with intent,
coiling and reaching like something alive and watching.

## Audio design (verified mix)

Generated audio is dropped. The finished mix is:

- Flame bed: forge fire crackle, window 0.5s to 8.0s of the source,
  normalized to -20 LUFS, fade in 0.8s, fade out over its last 1.0s,
  placed at 1.5s on the timeline (spans 1.5s to 9.0s).
- Crow: rooster crow, window 2.5s to 5.5s of the source (the loud
  3 seconds), normalized to -14 LUFS, placed at 7.0s (spans 7.0s to
  10.0s, ending the scene).
- Mix verified by per-second RMS: silence at 0s, flame bed rising
  1s to 7s, crow dominant 7s to 10s.

Reproduce with: `bash scripts/mix-scene.sh sources/<clip>.mp4
renders/depths-of-darkness.mp4`

## Iteration log

- v1 (2026-11-16 ~10:38 EST): first generation, market street
  setting. Beats right, setting wrong.
- Revision 1 (~10:40 EST): moved inside the ramen shop; no health
  bar, no text anywhere. Standing no-text/no-HUD rule set.
- Revision 2 (~10:51 EST): lighting reworked, flames as evil itself,
  scene ends with the loud cluck. "Much closer."
- Audio fix (~10:54 EST): generated audio dropped; real public-domain
  crow laid over the final 3 seconds.
- Iteration 3 (~11:05 EST): cinematic lighting revision plus forge
  fire crackle mixed in.
- Iteration 4 (~11:11 EST): ramen spilled on the floor plus a touch
  of blood on the ground. "Extremely close." Reference render:
  `depths-of-darkness-ramen-floor-mix.mp4` (720p) and its
  1080p upscale `depths-of-darkness-ramen-floor-1080p.mp4`.
  (Renders are outputs; they are not tracked in this repo.)
- Fall stitch v1 (~11:55 EST): fall clip trimmed to 7s plus a 0.5s
  crossfade into the Iteration 4 render, 16.5s. Superseded.
- Fall stitch v2 (~12:30 EST): dissolve dropped for a hard match cut
  at the impact splash peak. Boss: the transition was horrible.
  Superseded.
- Fall stitch v3 (~12:39 EST): fall clip regenerated to end on the
  same wide shot the scene opens on (blank lanterns, no flames at
  the end), full fall clip plus a hard cut, built at 1080p, 20s,
  audio silent through the fall with the verified mix from 10s.
  APPROVED (~12:42 EST, "That's the one!"). CANONICAL:
  `depths-of-darkness-fall-stitch-v3-1080p.mp4`.

## Other generated clips (specs owed)

- Golden Entrance: the giant golden rooster descends and lands in the
  market street arena at dusk.
- Geno domain-show: Geno draws his blade, blinding light wipes out
  every boss.
- Golden phase 2 to 3: the black-flame phoenix falls into its own
  black hole and emerges deranged green. Spec now written:
  `scenes/golden-void.md` (The Void).

These three exist as generated 10 second 720p clips. Their full
scene specs have not been written yet.
