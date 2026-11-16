# Offline renderer (Phase 1)

The Ramen-Showtime offline renderer produces true path-traced frames
of game geometry. Phase 1 proves the core and the pipeline end to
end. It does not yet render game scenes: Forge geometry integration,
cutscene camera/lighting presets, and GPU work are later phases on
the owner's word.

## Architecture

- **PBRT-v4 is the integrator core.** Ray tracing, path tracing,
  bidirectional path tracing (`bdpt`), and ambient occlusion
  (`ambientocclusion`) all come from PBRT. We write no integrators.
  PBRT is fetched at a PINNED commit at build time
  (`pbrt.lock.json`) and is never vendored into this repo.
- **Our layer is everything around the core:**
  - `scene-schema.md` — our JSON scene format (meshes, materials,
    lights, camera).
  - `scene_to_pbrt.py` — strict, fail-closed converter from our
    JSON to PBRT-v4 `.pbrt` scene files.
  - `render-frame.sh` — renders one frame (converter + `pbrt`).
  - `render-clip.sh` — renders a camera move over keyframes and
    stitches frames to mp4 with ffmpeg.
  - `scenes/cornell.json` — the Cornell box proof scene.
- **Why PBRT, Boss decision 2026-11-16:** the proven textbook core
  over a hand-written renderer. BDPT done right is subtle; the
  sturdy choice is a core whose integrators are already correct,
  with our effort spent on scene description and the video
  pipeline.

## Render-machine rule

**PS5Killer renders. The VM only proves correctness.** This VM has
1.5 shared CPUs and no GPU; it can build PBRT and render small
proof frames, and that is all it should do. `render-clip.sh`
refuses large renders without `--allow-large`. Real clips render
on PS5Killer (Ryzen 9 5900X, 64 GB).

## Build (Linux)

Prerequisites: git, CMake 3.12+, a C++17 compiler (g++ 13 verified),
Python 3, ffmpeg, and OpenGL headers (PBRT's CMake requires them).

```sh
bash renderer/build-pbrt.sh --jobs 2
```

The script clones PBRT at the pinned SHA outside the repo
(`~/workspace/pbrt-build/pbrt-v4` by default), verifies the
checkout SHA against the lock, initializes PBRT's submodules
(OpenEXR, zlib, stb, ...), configures Release, and builds. It
verifies the resulting binary runs. Set `PBRT_BIN` to the binary
path, or pass `--pbrt` to the render scripts.

Build time on this VM (first build, 2 jobs, measured 2026-11-16):
750 seconds. Rebuilds are incremental.

### OpenGL headers without sudo (VM procedure, verified 2026-11-16)

The VM has the OpenGL runtime but no `GL/gl.h`, and no X11 extension
headers (RandR, Xinerama, Xcursor, Xi), which PBRT's bundled GLFW
requires. The build script uses a sysroot at
`~/workspace/pbrt-build/sysroot` when the system headers are absent.
To build the sysroot, download the matching `-dev` .debs and extract
them without installing (versions from `dpkg -l`, matching the
installed runtime libraries):

```sh
mkdir -p ~/workspace/pbrt-build/debs ~/workspace/pbrt-build/sysroot
cd ~/workspace/pbrt-build/debs
M=http://azure.archive.ubuntu.com/ubuntu/pool/main
curl -sSL -O $M/m/mesa/mesa-common-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libg/libglvnd/libgl-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxrandr/libxrandr-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxinerama/libxinerama-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxcursor/libxcursor-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxi/libxi-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxfixes/libxfixes-dev_<VERSION>_amd64.deb
curl -sSL -O $M/libx/libxrender/libxrender-dev_<VERSION>_amd64.deb
for d in *.deb; do dpkg-deb -x "$d" ~/workspace/pbrt-build/sysroot; done
# Repair the dev symlinks: they point at versioned runtime libs that
# live in /lib, not in the sysroot. Point each dangling link at the
# real system library:
cd ~/workspace/pbrt-build/sysroot/usr/lib/x86_64-linux-gnu
for link in $(find . -maxdepth 1 -type l); do
  [ -e "$link" ] && continue
  base=$(basename "$(readlink "$link")")
  for dir in /lib/x86_64-linux-gnu /usr/lib/x86_64-linux-gnu; do
    if [ -e "$dir/$base" ]; then ln -sf "$dir/$base" "$link"; break; fi
  done
done
```

The script then passes `-DOPENGL_INCLUDE_DIR`,
`-DOPENGL_gl_LIBRARY=/lib/x86_64-linux-gnu/libGL.so.1`, and
`-DCMAKE_PREFIX_PATH=<sysroot>/usr` to CMake. With sudo, one
`apt install mesa-common-dev libgl-dev libxrandr-dev
libxinerama-dev libxcursor-dev libxi-dev libxfixes-dev
libxrender-dev` replaces the whole procedure.

## Build (Windows / MSVC, PS5Killer) — UNTESTED

Not attempted in Phase 1; the notes below are the upstream
procedure, not a verified recipe. PBRT-v4 supports Visual Studio
2022: install CMake and VS2022 with C++ workload, then from a
developer prompt:

```bat
git clone https://github.com/mmp/pbrt-v4.git
cd pbrt-v4
git checkout <SHA from pbrt.lock.json>
git submodule update --init --recursive
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j
```

`build-pbrt.sh`, `render-frame.sh`, and `render-clip.sh` are bash
scripts; on Windows they run under Git Bash or WSL. The converter
is plain Python 3. Verify the Windows build renders the Cornell
box before trusting it for clips.

## Render a frame

```sh
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell.png
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell-bdpt.png \
  --integrator bdpt --spp 16
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell-ao.png \
  --integrator ambientocclusion --spp 16
```

Flags override the scene's render block: `--spp`, `--integrator`,
`--maxdepth`, `--width`, `--height`, `--seed`, `--nthreads`,
`--camera-position`, `--camera-lookat`, `--pbrt`. The script
fails closed on any error and verifies the output file exists and
is non-empty. Same seed + same settings = byte-identical output
(verified in Phase 1; see the report).

## Render a clip

```sh
bash renderer/render-clip.sh renderer/scenes/cornell.json \
  renderer/scenes/cornell-dolly-keys.json /tmp/clip.mp4 \
  --fps 24 --spp 8 --width 320 --height 180
```

`keys.json`: `{"frames": [{"frame": 0, "position": [x,y,z],
"lookAt": [x,y,z]}, ...]}`. Keyframes start at frame 0, strictly
increasing; cameras interpolate linearly between them. The clip
guard refuses >48 frames, >640x360, or >32 spp without
`--allow-large`.

## Known limits (Phase 1)

- Schema is minimal: triangle meshes, one material model
  (color/metalness/roughness), point + area lights, perspective
  camera. No transforms, instancing, textures, volumes, or
  explicit normals. See `scene-schema.md`.
- CPU rendering only. No GPU path exists yet; PBRT's GPU renderer
  is a later phase.
- Windows/MSVC build is untested (see above).
- `render-clip.sh` renders frames serially, one `pbrt` process per
  frame. Parallel frame dispatch is a later optimization.
- The converter emits no `ColorSpace` directive: PBRT defaults
  apply (sRGB output for PNG).
