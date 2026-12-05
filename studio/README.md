# Ramen Showtime Studio (Complete — Phases 0 through 8)

Prompt-to-video creative studio, PBRT-v4 offline path-tracing orchestrator, interactive 3D previz viewport, and generalized FFmpeg timeline renderer built on top of `ramen-showtime`.

## Quick start

```bash
pip install -r studio/requirements.txt
python3 studio/run.py --port 8765
```

Open `http://127.0.0.1:8765` in your browser. The editor still works standalone over `file://`; when served by `studio/run.py`, all four Studio tabs activate automatically:

1. **Prompt Director**: Enter a cutscene prompt, pick a Standing Rulebook (`Ramen Time Cutscene Rules` or `General Cinematic`), generate an editable multi-shot Storyboard with RTX 3090 Ti GPU budget estimates, compile & validate PBRT-v4 Schema v2 sequences, and render the entire storyboard (3D previz or PBRT-v4) straight onto the timeline with matched SFX.
2. **3D Previz & Look-Dev**: Scrub and play back compiled shots at 60 fps in a camera-accurate HTML5 Canvas 3D viewport matching PBRT FOV, splines, and framing before committing GPU hours.
3. **Timeline & Export**: Full 3-track editor (`V1`, `A1`, `A2`) with Undo/Redo (`Ctrl+Z` / `Ctrl+Shift+Z`), SQLite project & media persistence, one-click repo SFX import, generalized FFmpeg MP4 export (preserving sample-exact silence-concat audio timing), and live WebSocket job updates.
4. **Materials, Rigs & SFX**: Curated PBRT-v4 material presets, chiaroscuro/void/3-point lighting rigs, provenance-tracked SFX library, and `.obj` → `.ply` 3D mesh importer.

## Renderer Schema v2 (`renderer/scene_to_pbrt.py` & `renderer/animate_shot.py`)

- **Object Transforms & Motion Blur**: Per-mesh `transform` (`translate`, `rotate`, `scale`) and `transformStart`/`transformEnd` emitting PBRT-v4 `ActiveTransform StartTime` / `EndTime` blocks plus camera `shutteropen` / `shutterclose`.
- **Instancing**: Top-level `instances` array emitting `ObjectBegin` / `ObjectInstance` for repeating props (bowls, lanterns, debris).
- **Spline Cinematography**: `renderer/animate_shot.py` evaluates Catmull-Rom / cubic ease-in-out camera splines, thin-lens focus pulls (`focaldistance`, `lensradius`), animated object transforms, and flickering lights.
- **Fast Validation**: `python3 renderer/scene_to_pbrt.py <scene.json> --validate-only`.

## Enabling RTX 3090 Ti GPU + OptiX Denoising

Once your NVIDIA OptiX SDK + PBRT-v4 GPU build is ready on your 3090 Ti machine:

```bash
export PBRT_BIN="/path/to/pbrt-v4/build/Release/pbrt.exe"
export IMGTOOL="/path/to/pbrt-v4/build/Release/imgtool.exe"
python3 studio/run.py --port 8765
```

Studio auto-detects `nvidia-smi`, `pbrt --gpu`, and `imgtool denoise-optix`, unlocking the `PBRT Draft`, `PBRT Review (256 spp)`, `PBRT Production (1024 spp)`, and `PBRT Insane (4096 spp)` quality ladders with automatic GBuffer EXR → OptiX denoise → ACES Filmic tone mapping → MP4 stitching and automated QC.

## Tests

```bash
node --test app/tests/core.test.js
python3 -m unittest discover -s studio/tests -v
```
