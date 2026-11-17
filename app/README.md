# Ramen Show time (repo-owned editor)

A client-side timeline video editor for the Ramen Time cutscene
workflow. Zero dependencies, zero build step, no network use: open
`index.html` in a browser and it runs. It works from `file://` and
from any static host.

This is the repo-owned rebuild of the editor, written from the
feature spec. The Muse web artifact named "Ramen Show time" is a
separate copy with its own code; this directory is the source that
lives in git.

## How to run

- Double-click `index.html`, or serve this directory with any static
  file server and open `index.html`.
- No install, no build, no account, nothing leaves the browser. The
  app never uploads media: files you import stay on your machine,
  referenced by temporary object URLs for the life of the page.

## What it does

- Three tracks: V1 video, A1 audio, A2 cluck/SFX.
- Free clip positioning: drag any clip to any start time with live
  timecode feedback, or type an exact start (seconds or timecode) in
  the inspector. Snap (toggleable) pulls drags and nudges to frame
  boundaries, the playhead, markers, and neighbor clip edges; typed
  Start values bypass snap exactly. A nudge always moves the clip in
  the nudge direction: a snap target that would pull it back onto the
  edge it already sits on is ignored in favor of the frame grid.
  Trim handles keep the grab offset, so an edge moves exactly as far
  as the pointer travels. Gaps and overlaps are allowed,
  and playback respects gaps (black video, silent audio) instead of
  jumping to the next clip.
- Trim handles on every clip, split at playhead, Set In / Set Out,
  duplicate, move audio clips between A1 and A2, delete, markers
  (add at playhead, click to jump, delete), zoom 6..160 px/s, 24/30/60
  fps timecode, 1-frame and 10-frame stepping.
- Preview monitor that plays the timeline: the video clip under the
  playhead at the right source offset, with all audio clips mixed
  through a WebAudio graph honoring per-clip gain, fades, pan,
  mute/solo, and millisecond offset. Live output meters.
- Video clips' embedded audio is decoded on import and mixed the same
  way as audio clips, so gain, fades, pan, mute/solo, and the
  millisecond offset (positive or negative) all apply to it. A video
  with no decodable audio track still imports; the notice says so,
  and its audio (if any) plays through the video element without the
  offset.
- Real waveforms: imported audio is decoded with `decodeAudioData`
  and drawn as peak waveforms on the clips.
- Media bin: import MP4/MOV/WebM video and MP3/WAV/OGG audio via the
  file picker or drag-and-drop. Three placeholders start pre-laid on
  V1 (Depths of Darkness 0-10s, Golden Entrance 10-20s, Geno 20-30s).
  Importing a file with a placeholder selected replaces it in place,
  keeping its start and adopting the file's duration. Importing with
  no placeholder selected appends at the timeline end.
- Normalize to -1 dB (peak-based) for audio clips with decoded media.
- Keyboard: arrow keys move the focused clip one frame (Shift+arrows
  move one second), Delete removes it, Space toggles playback.

## Exports

- Export EDL downloads a human-readable `.edl` text file: one edit
  per line, with track, clip name, timeline start/end in timecode and
  seconds, source in/out, gain, and fades. The header records the
  project title, fps, and timeline duration.
- Export project JSON downloads the full project state, including
  per-clip `start`, `timelineStart`, `startTC`, and `duration`.
- Load project JSON restores a saved project. Media files are not
  stored in the JSON, so every clip comes back as a placeholder
  keeping its position and parameters, with a notice. Re-import a
  media file of the same name and it re-links to its saved clip.

The editor does not render video files. Rendering an EDL back into a
video is done with the scripts in the repo root (`scripts/`).

## Accessibility

The owner has red-green color-vision limitations. State is never
signaled by red vs green or by hue alone: muted clips carry a MUTED
text tag plus a stripe pattern, solo clips a SOLO tag plus a dotted
border, selected clips a double border plus outline, and placeholders
a PLACEHOLDER tag plus a hatched pattern and dashed border. Toggle
buttons always show their state as text (Mute: ON/OFF, Solo: ON/OFF,
Snap: ON/OFF).

## Files

- `index.html` — page structure.
- `styles.css` — all styling.
- `timeline-core.js` — pure timeline logic with no DOM access:
  timecode, snap math, trim/split/duplicate math, EDL generation,
  project JSON serialize/parse. Loads under node for tests.
- `app.js` — DOM wiring, media import, waveforms, playback engine.
- `tests/core.test.js` — node:test suite for the core.

## Tests

Run from the repo root:

    node --test app/tests/core.test.js

(The bare directory form `node --test app/tests/` does not discover
the suite on the Node version used here; the explicit file path is
the working invocation.)

## Known limits

- Undo/redo is not implemented.
- Gain, fade, pan, and offset edits made while playing take effect on
  the next play or seek (mute and solo re-seek immediately).
- A video whose audio track the browser cannot decode plays that
  audio through the video element, where the millisecond offset does
  not apply (the import notice flags this case).
- The timeline state lives only in the page. Save with Export project
  JSON; nothing is stored in the browser.
