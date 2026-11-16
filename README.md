# Ramen-Showtime

Video generation and editing pipeline for the pre-rendered cutscenes of
Ramen Time (PaulinoTech1/Ramen-Time). This repo holds the scene specs,
the generation prompts, the audio assets with provenance, and the
reproducible ffmpeg scripts that turn generated clips into finished
scenes. It does not hold video files: clips and mixes are build outputs
(see Layout).

## Vision (Boss decision, 2026-11-16)

Cutscenes are pre-rendered scenes so high-quality they could never
render on a phone. The comedy is the hard switch from pre-rendered
light back to the normal game. The gap stays absurd on purpose.

The videos produced from this repo today are AI-computed video, NOT
true path-traced renders of game geometry. True path tracing needs an
offline renderer (Blender/Cycles-class) and the PS5Killer RTX 3090 Ti.
AI video is what the VM pipeline produces now.

## Standing rules for every cutscene video

- NO text anywhere in the scene: no signs, labels, titles, subtitles,
  or on-screen words of any kind. AI text is hard to get right.
- NO health bar, NO HUD/UI elements in any beat, including the
  switch-back to the game look. The switch is shown by visual style
  only.
- The chicken stays gold and shows damage at the end of the
  Depths of Darkness scene, with living black flames on it.
- Black flames follow the Amaterasu standard: pitch-black, jagged,
  upward-licking, dense clustering, flames that cling to and coat the
  target. They feel like evil itself: they move with intent and
  swallow light rather than giving it.

## Pipeline limits (measured)

- Every generated clip comes back exactly 10 seconds, 1280x720, with
  no duration or resolution control. Longer scenes are stitched from
  10 second clips.
- 1080p output is an ffmpeg lanczos upscale of the 720p render
  (`scripts/upscale-1080p.sh`), not new detail.
- Generated audio is unreliable. Finished scenes drop the generated
  audio track and mix real sound effects instead
  (`scripts/mix-scene.sh`).

## Layout

- `scenes/` — one spec file per scene: beats, standing constraints,
  and the iteration log.
- `prompts/` — the generation prompt context blocks, kept verbatim so
  future clips match the established scenes.
- `audio/` — sound effects with provenance (`audio/PROVENANCE.md`).
- `scripts/` — reproducible ffmpeg mixes and upscales.
- `sources/` (gitignored) — generated clips go here for mixing.
- `renders/` (gitignored) — finished mixes go here.

## Workflow

1. Generate a 10 second clip from the scene prompt in `prompts/`.
2. Drop the clip into `sources/`.
3. Run `bash scripts/mix-scene.sh sources/<clip>.mp4 renders/<scene>.mp4`.
4. Review the render. Note what is off, update the scene spec, repeat.

## Ramen Show time (the editor app)

The timeline editor lives in this repo as original source under
`app/`: open `app/index.html` in a browser, no build step, no
dependencies. It edits clips on a timeline with audio tracks and
exports an EDL plus project JSON. It does not render video files;
rendering an EDL back into a video is done with the scripts here.
The app is client-only: nothing entered in it is saved server-side,
and its timeline state lives only in the browser tab that built it.
A separate copy of the editor also exists as a Muse web artifact
named "Ramen Show time"; `app/` is the repo-owned source.

## Renderer (offline path tracing, Phase 1)

`renderer/` is the offline renderer: PBRT-v4 (pinned commit, fetched
at build time, never vendored here) as the integrator core, plus our
layer: a JSON scene format, a converter to PBRT scene files, a
frame renderer, and a clip pipeline that stitches rendered frames to
video. Phase 1 proves the core and the pipeline end to end on a
Cornell box: deterministic renders, `path` / `bdpt` /
`ambientocclusion` integrators, and a 24-frame proof clip. Details,
build instructions, and the render-machine rule (PS5Killer renders,
the VM only proves correctness) are in `renderer/README.md`.

## Audio provenance (summary)

- Rooster crow: public domain (alys, via PDSounds.org).
- Forge fire crackle: CC BY (Work With Sounds / La Fonderie,
  attribution required).
- Full sources, authors, licenses, and local filenames:
  `audio/PROVENANCE.md`.
