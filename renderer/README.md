# Offline renderer (Phase 1)

The Ramen-Showtime offline renderer produces true path-traced frames
of game geometry. Phase 1 proves the core and the pipeline end to
end. The hero frame (`scenes/hero_frame/`) renders game geometry
with this pipeline. Cutscene camera/lighting presets and GPU work
are later phases on the owner's word.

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

## Build (Windows / MSVC, PS5Killer) — VERIFIED (CPU-only, 2026-11-16)

The Windows CPU build is verified and rendered the hero frame. The
procedure below is the full run record. No GPU/CUDA/OptiX
configuration was attempted at any point; see "GPU build status"
at the end of this section for the blocker and the Boss-hand steps.

Status: WORKING. CPU-only Release build of `mmp/pbrt-v4` at the pinned
commit, built and verified on 2026-11-16. This section records every
command run, every prerequisite and where it came from, the
verification evidence, the measured times, and the gotchas hit along
the way.

No GPU/CUDA/OptiX configuration was attempted at any point. The GPU
track is stopped separately (no OptiX SDK, no admin rights); this
build is the CPU fallback for the hero-frame render.

### Build identity

| Item | Value |
| --- | --- |
| Machine | PS5Killer, AMD Ryzen 9 5900X, 24 logical processors, 64 GB RAM |
| OS | Windows 10 Home, build 26300 (UBR 9974), per registry read |
| Account | `muse-build`, NOT in Administrators (`IsAdmin=False`, verified) |
| Source | `https://github.com/mmp/pbrt-v4.git` at `20e41fd83789f12550e2c31b2047898c9e20e46c` |
| Toolchain | Visual Studio Community 2022, MSVC 14.41.34120, `cl.exe` 19.41.34123.0, Windows SDK 10.0.22621.0 |
| CMake | 3.29.5-msvc4, VS-bundled (full path below), generator `Visual Studio 17 2022`, platform `x64` |
| Config | Release, default CPU options, no GPU flags, no OptiX references |
| Binary | `C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe` (49,321,984 bytes) |
| Banner | `pbrt version 4 (built Nov 16 2026 at 14:01:18)` |

### 1. Prerequisites

All verified live on 2026-11-16 from the SSH session unless noted.
`cl.exe`, `cmake.exe`, `ninja.exe`, and `vswhere` are NOT on `PATH`;
use full paths (see Section 4).

| Prerequisite | Version / detail | Location |
| --- | --- | --- |
| Visual Studio Community 2022 | 17.11.35327.3 (probe fact) | `C:\Program Files\Microsoft Visual Studio\2022\Community` |
| MSVC / cl.exe | 14.41.34120 / 19.41.34123.0 (configure log) | `...\VC\Tools\MSVC\14.41.34120\bin\Hostx64\x64\cl.exe` |
| MSBuild | 17.11.9+a69bbaaf5 (build log) | VS-bundled, invoked by CMake |
| Windows SDK | 10.0.22621.0 selected by CMake (10.0.19041.0 also present) | Windows SDK install |
| CMake | 3.29.5-msvc4 | `...\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe` |
| Ninja | 1.11.0 (probe fact; file verified present, NOT used) | `...\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe` |
| Git | 2.56.0.windows.4, on `PATH` | `C:\Program Files\Git\cmd\git.exe` |
| curl.exe | present | `C:\Windows\System32\curl.exe` |
| PowerShell | 5.1.26100.9818 | built in |
| OpenGL | `opengl32` from the Windows SDK (configure: `Found OpenGL: opengl32`) | Windows SDK |
| Disk free (C:) | 338.15 GB at build time (via .NET `DriveInfo`; see gotcha G7) | 1 TB NVMe, 930.45 GB total |
| Network | `https://www.python.org` and `https://github.com` both HTTP 200 from the PC (curl HEAD) | direct, no proxy config needed |

The Visual Studio 2022 generator was chosen over Ninja so that CMake
and MSBuild locate the toolchain themselves; no Developer Command
Prompt / `vcvarsall.bat` environment is needed. (`vcvarsall.bat` was
verified present at `...\VC\Auxiliary\Build\vcvarsall.bat` but never
invoked.)

#### 1.1 Python: attempted, BLOCKED, not required for this build

Python was absent (`python`/`python3` missing; `C:\Windows\py.exe`
present but finds no installed Pythons; no `%LOCALAPPDATA%\Programs\Python`
directory). A per-user install was attempted and FAILED. No workaround
was applied and no elevation was requested or bypassed. Details:

- Release chosen: Python 3.14.10, the tenth maintenance release of
  3.14, an expedited security release dated Oct. 25, 2026
  (release page `https://www.python.org/downloads/release/python-31410/`).
  The newest stable that day was 3.15.2 (same date); 3.14.10 was
  chosen as the mature maintenance branch for a build dependency.
- Download (HTTPS, via `curl.exe` on the PC):
  `https://www.python.org/ftp/python/3.14.10/python-3.14.10-amd64.exe`
  (33,498,520 bytes, 1.8 s).
- Verification: TLS plus SHA-256 against the hash published on the
  release page. Published
  `92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965`;
  downloaded file hashed identically (`Get-FileHash -Algorithm
  SHA256`). The release page also publishes a Sigstore signature and
  an SPDX SBOM for this file; the signature was not independently
  verified (hash match was the check used).
- Install command (quiet, per-user, no elevation):
  `python-3.14.10-amd64.exe /quiet InstallAllUsers=0
  TargetDir=C:\Users\muse-build.PS5KILLER\AppData\Local\Programs\Python\Python314
  PrependPath=1 Include_launcher=1 InstallLauncherAllUsers=0
  Include_test=0 /log C:\Users\muse-build.PS5KILLER\hero-frame\python-install.log`
- Result: installer exit code 1601 after 10.2 s. Nothing was
  installed (`TargetDir` was not created, HKCU `PATH` unchanged).
- Root cause, from the logs: the WiX bundle failed on package
  `core_JustForMe` with `Error 0x80070641` (Win32 1601,
  `ERROR_INSTALL_SERVICE_FAILURE`), retried 3 times by the bundle,
  all identical. The per-package MSI log shows the underlying error:
  `Failed to connect to server. Error: 0x80070005` (Access Denied),
  then `MainEngineThread is returning 1601`. The Windows Installer
  service (`msiserver`) could not be reached from the non-admin SSH
  session. `WixBundleElevated = 0` in the bundle log: no elevation
  was requested or involved. `Get-Service msiserver` is itself
  access-denied in this SSH context, so the service state could not
  even be read. The installer left only its bundle cache under
  `%LOCALAPPDATA%\Package Cache\` (inside the user profile).
- Boss-hand remedy: run the identical installer command from an
  interactive logon session on PS5Killer (or an admin-capable
  context if the Installer service needs repair). No account is
  needed; the installer is free. Afterward verify with
  `python --version` in a fresh session.
- Why the build proceeded anyway: PBRT-v4's build does not require
  Python. Verified by inspection of the pinned tree: no `FindPython`
  / `find_package(Python)` reference in the top-level `CMakeLists.txt`,
  in `cmake/`, or in any `src/ext/*/CMakeLists.txt`; the configure
  cache records `OPENEXR_BUILD_PYTHON:BOOL=OFF`. Configure and build
  completed with no Python on the machine and no Python-related
  error. Python remains uninstalled; nothing in this procedure
  depends on it.

#### 1.2 CUDA: present, explicitly excluded

CUDA 13.2.1 is installed. `nvcc.exe` WAS on `PATH`
(`C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2\bin\nvcc.exe`),
`CUDA_PATH` was set to
`C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2`, and `PATH`
contained two CUDA `bin` entries. PBRT's `CMakeLists.txt` runs
`check_language(CUDA)` and would have found `nvcc`; with no OptiX
path it would only have warned and disabled GPU compilation, but to
guarantee zero nvcc involvement the configure environment was
sanitized (Section 5.3). `PBRT_OPTIX_PATH` was empty in the
environment and stayed empty in the cache. Evidence of exclusion:
configure reports `Looking for a CUDA compiler - NOTFOUND` /
`CUDA not found`, the cache records
`CMAKE_CUDA_COMPILER:FILEPATH=NOTFOUND`, and the full build log
contains zero mentions of `nvcc`, `cuda`, or `optix`. (The single
`gpu` match in the build log is the filename `pspec_gpu.cpp` being
compiled by `cl.exe`; its GPU code is `#ifdef`-guarded off in a
CPU-only build.) The built `pbrt.exe --help` lists no `--gpu` or
`--gpu-device` options, confirming `PBRT_BUILD_GPU_RENDERER` was
never defined.

### 2. Directory layout and rules

Hard rules followed throughout; keep them for any repeat:

- ALL build/scratch directories live under the `muse-build` home
  only: `C:\Users\muse-build.PS5KILLER\hero-frame\`. Nothing was
  written to any project tree, to `C:\Users\Public`, or to any
  shared folder.
- Free tools only; no charges, no accounts, no paid anything.
- The Ramen-Showtime hero tree on the VM was used read-only (scene
  converter only); it was not edited.

On the PC (`C:\Users\muse-build.PS5KILLER\hero-frame\`):

| Path | Contents |
| --- | --- |
| `pbrt-v4\` | git clone at the pinned commit, 12 submodules, `build\` tree |
| `pbrt-v4\build\Release\` | built executables (`pbrt.exe`, `pbrt_test.exe`, `imgtool.exe`, `pspec.exe`, `plytool.exe`, `nanovdb2pbrt.exe`, `cyhair2pbrt.exe`, `rgb2spec_opt.exe`, `soac.exe`) |
| `cornell-test\` | Cornell verification scene, render log, `cornell-windows.png` |
| `*.ps1`, `build-pbrt.cmd` | the scripts used (kept on the PC as the run record) |
| `cmake-configure-*.log`, `cmake-build*.log`, `build-status.txt`, `build-wrapper-status.txt`, `verify-status.txt` | configure/build/verify logs and status markers |
| `python-3.14.10-amd64.exe`, `python-install*.log` | the verified installer download and its failure logs |
| `cornell.pbrt` | the transferred Cornell scene file |

### 3. Remote execution method

The PC was driven over SSH from the VM. Remote shell is `cmd.exe`;
all multi-step work ran as PowerShell scripts transferred with `scp`
and executed with `-File` (never inline `-Command` with quoting, never
a trailing `; echo`). Full cmdlet names only.

SSH invocation (used verbatim for every call; host-key checking
never bypassed):

```
ssh -i ~/.ssh/muse-paulinopower1 -o UserKnownHostsFile=/home/hatch/.ssh/known_hosts -o ProxyCommand="python3 ~/workspace/tailscale-pc/ssh-proxy.py %h %p" muse-build@100.73.67.109
```

File transfer used `scp` with the same `-i`, `-o UserKnownHostsFile`,
and `-o ProxyCommand` options. Relative `scp` targets resolve under
the `muse-build` home (e.g. `hero-frame/probe.ps1`).

Script execution pattern on the PC:

```
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\muse-build.PS5KILLER\hero-frame\<script>.ps1"
```

If an SSH `CONNECT` fails, retry up to 3 times with backoff; the
proxy path is occasionally flaky (see gotcha G8).

### 4. Procedure, in order

#### 4.1 Create the scratch directory

From the VM, over SSH (`cmd.exe` syntax):

```
if not exist "C:\Users\muse-build.PS5KILLER\hero-frame" mkdir "C:\Users\muse-build.PS5KILLER\hero-frame"
```

#### 4.2 Verify prerequisites

A probe script confirmed: user `muse-build`, PowerShell 5.1,
24 processors, `IsAdmin=False`, Windows build 26300, `python` /
`python3` / `cmake` / `ninja` / `cl` absent from `PATH`, `git` and
`curl.exe` present, `vcvarsall.bat` / VS-bundled `cmake.exe` /
`cl.exe` / `ninja.exe` present at the paths in Section 1, no
pre-existing `%LOCALAPPDATA%\Programs\Python`, and HTTP 200 from
both `python.org` (installer URL) and `github.com` (pbrt-v4).
Drive space was read with .NET `DriveInfo`, not `Get-PSDrive`
(see gotcha G7).

#### 4.3 Python install attempt (blocked; see Section 1.1)

Downloaded the installer with `curl.exe --fail --silent --show-error
--location --output <file> <url>`, verified the SHA-256 with
`Get-FileHash`, then ran the installer with `Start-Process -Wait
-PassThru` and the arguments in Section 1.1. Exit 1601; no install.
Diagnosed from `python-install.log` (bundle) and
`python-install_000_core_JustForMe.log` (MSI, UTF-16LE). No retry:
the bundle had already retried the failing package 3 times with the
identical error. No workaround was attempted.

#### 4.4 Clone PBRT at the pinned commit (git route; tarball fallback unused)

GitHub was reachable from the PC, so the preferred git route was
used. The VM tarball fallback
(`~/workspace/pbrt-build/pbrt-v4-20e41fd8.tar.gz`, SHA-256
`502fb58e143313caea9c1cc916e059d9d9fbdec0ef2b2f418d77e852ceb4c1f8`)
was verified on the VM but never needed.

Commands (run from `C:\Users\muse-build.PS5KILLER\hero-frame\`,
`git` on `PATH`):

```
git clone https://github.com/mmp/pbrt-v4.git C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4
cd C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4
git checkout 20e41fd83789f12550e2c31b2047898c9e20e46c
git rev-parse HEAD
git submodule update --init --recursive --depth 1
git submodule status
```

Verification: clone took 1.5 s; `HEAD` equalled the pin exactly
(`20e41fd8...`, commit message `(Attempt to) fix FLOAT_AS_DOUBLE
build`, detached HEAD state); submodule init took 26.5 s and checked
out all 12 submodules at exactly the commits PBRT's `check_ext`
requires (re-verified independently by CMake at configure time,
Section 5):

| Submodule | Commit |
| --- | --- |
| `src/ext/openexr` | `f723c3940fff287c0a26b425b90a8e764823bfd4` |
| `src/ext/openvdb` | `414bed84c2fc22e188eac7b611aa85c7edd7a5a9` |
| `src/ext/ptex` | `054047d02b9e06e690420b407114d2872435b953` |
| `src/ext/double-conversion` | `101e1ba89dc41ceb75090831da97c43a76cd2906` |
| `src/ext/filesystem` | `c5f9de30142453eb3c6fe991e82dfc2583373116` |
| `src/ext/glfw` | `7b6aead9fb88b3623e3b3725ebb42670cbe4c579` |
| `src/ext/libdeflate` | `1fd0bea6ca2073c68493632dafc4b1ddda1bcbc3` |
| `src/ext/lodepng` | `8c6a9e30576f07bf470ad6f09458a2dcd7a6a84a` |
| `src/ext/qoi` | `028c75fd26e5e0758c7c711216c00404994c1ad3` |
| `src/ext/stb` | `af1a5bc352164740c1cc1354942b1c6b72eacb8a` |
| `src/ext/utf8proc` | `d7bf128df773c2a1a7242eb80e51e91a769fc985` |
| `src/ext/zlib` | `5a82f71ed1dfc0bec044d9702463dbdf84ea3b71` |

No nested submodules exist (no `.gitmodules` under `src/ext/*/`),
so `--recursive` is a no-op safeguard. Git's default Windows
line-ending handling (`core.autocrlf`) was left alone; CRLF sources
build fine with MSVC.

#### 4.5 Sanitize the environment for a CPU-only configure

Before invoking CMake, in the same PowerShell process that launches
it (so only the CMake child inherits the change; nothing persistent
is modified):

```powershell
Remove-Item Env:\CUDA_PATH
Remove-Item Env:\CUDA_PATH_V13_2
Remove-Item Env:\PBRT_OPTIX_PATH   # was already empty; removed defensively
$env:PATH = ($env:PATH -split ';' | Where-Object { $_ -notmatch 'CUDA|NVIDIA GPU Computing Toolkit' }) -join ';'
```

This removed `CUDA_PATH`, `CUDA_PATH_V13_2`, and the two CUDA `bin`
entries from `PATH`, so `check_language(CUDA)` reports NOTFOUND and
no `nvcc` involvement is possible. Record what was removed; do not
skip this step on a machine with CUDA installed.

#### 4.6 Configure (Release, VS 2022 generator)

Exact command (CMake by full path; source and build dirs as shown;
no `-D` options: all defaults, which is the CPU-only configuration):

```
"C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" -S C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4 -B C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build -G "Visual Studio 17 2022" -A x64
```

Configure output was captured to `cmake-configure-out.log` /
`cmake-configure-err.log` in `hero-frame\`. Summary in Section 5.
Wall time: `Configuring done (34.1s)`, `Generating done (1.1s)`
per the CMake log (35.2 s total, including the OpenEXR dependency
downloads).

IMPORTANT: do NOT run CMake via PowerShell `Start-Process -Wait`
with `-RedirectStandardOutput` / `-RedirectStandardError`. That
combination hung after CMake exited (see gotcha G4). For configure,
the hang was worked around after the fact from the log files; for
the build, output capture was done with `cmd.exe` file redirection
(Section 4.7), which does not hang. For a repeat configure, use the
same `cmd.exe` redirection pattern as the build.

#### 4.7 Build (Release, all 24 threads)

The build is driven by a `.cmd` file (CRLF line endings; see gotcha
G6) so that output redirection stays in `cmd.exe`'s world and the
exit code is captured safely (see gotcha G5). File
`C:\Users\muse-build.PS5KILLER\hero-frame\build-pbrt.cmd`:

```batch
@echo off
echo BUILD_CMD_START=%DATE% %TIME% > "C:\Users\muse-build.PS5KILLER\hero-frame\build-status.txt"
"C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe" --build "C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build" --config Release --parallel 24 < NUL > "C:\Users\muse-build.PS5KILLER\hero-frame\cmake-build.log" 2>&1
set BUILD_EXIT=%ERRORLEVEL%
echo BUILD_CMD_END=%DATE% %TIME% >> "C:\Users\muse-build.PS5KILLER\hero-frame\build-status.txt"
echo BUILD_CMD_EXIT=%BUILD_EXIT% >> "C:\Users\muse-build.PS5KILLER\hero-frame\build-status.txt"
exit /b %BUILD_EXIT%
```

Invoked from PowerShell with `& cmd /c <path to build-pbrt.cmd>`
and `$LASTEXITCODE` checked immediately after. The `build-status.txt`
marker (start/end/exit) is written by the `.cmd` itself so the
outcome survives even if the SSH channel drops (see gotcha G8).
The exact build command is the same shape as PBRT's own Windows CI
(`cmake --build build --parallel --config Release`), with an
explicit `--parallel 24` for this 24-thread machine. No `vcvarsall`
environment is needed: the VS generator + MSBuild find the
toolchain. `< NUL` on stdin is defensive (nothing in the build
reads stdin; a hanging stdin pipe has bitten this setup before).

Build record (Section 6): first pass compiled and linked all 40
projects inside a 68-second observed window; the SSH channel
dropped before its exit code was observed; an incremental re-run
of the identical command exited 0 in 1.8 s with zero errors and
zero warnings, confirming the build complete. Re-running the build
command is always safe: MSBuild is incremental.

#### 4.8 Verify: help, then the Cornell box

Cornell scene: generated on the VM with the repo converter
(read-only use; the hero tree was not edited):

```
python3 ~/workspace/ramen-showtime-hero-tree/renderer/scene_to_pbrt.py \
  ~/workspace/ramen-showtime-hero-tree/renderer/scenes/cornell.json \
  ~/workspace/hero-frame-work/cornell.pbrt --output-image cornell-windows.png
```

Scene parameters (from `cornell.json`): 256x256, 16 spp, `path`
integrator, `maxdepth` 5. SHA-256 of the generated file:
`f34736dd12eaa9b6d5300a1cbfbbbbc13218599b26bd024cd46a05490481120d`.
Transferred to the PC with `scp` as `hero-frame\cornell.pbrt`, then
copied into `hero-frame\cornell-test\` for the render run (PBRT
writes the Film image relative to the working directory).

Help check:

```
C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe --help
```

Exit 0. Note: `pbrt --help` writes the usage text to stderr, not
stdout (see gotcha G9). The option list contains `--nthreads`,
`--seed`, `--spp`, `--outfile`, and no `--gpu` options.

Render command (run with the working directory set to
`hero-frame\cornell-test\`):

```
C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe --seed 0 --nthreads 24 cornell.pbrt
```

Exit 0 in 0.67 s. Full verification evidence in Section 7.

### 5. Configure output summary

From `cmake-configure-out.log` (7,230 bytes), all lines as printed
by CMake 3.29.5:

- `Selecting Windows SDK version 10.0.22621.0 to target Windows 10.0.26300.`
- `The CXX compiler identification is MSVC 19.41.34123.0` (same for C);
  `cl.exe` path `.../MSVC/14.41.34120/bin/Hostx64/x64/cl.exe`.
- `Found Git: C:/Program Files/Git/cmd/git.exe (found version "2.56.0.windows.4")`.
- All 12 submodule `check_ext` lines printed with the exact commits
  in Section 4.4; no `FATAL_ERROR` (a mismatch would have failed
  configure).
- `Found Threads: TRUE`; `Found OpenGL: opengl32`.
- `Could NOT find OpenEXR` (no system OpenEXR 3.1.1+; a stray 1.6.1
  reference was rejected as unsuitable), then `OpenEXR not found;
  building it from scratch.` OpenEXR 3.3.1-dev configured as a CMake
  subproject. Its CMake fetched two dependencies from GitHub over
  HTTPS into `build\_deps\`: `libdeflate` v1.18 and `Imath` v3.1.12
  (`Imath was not found, installing from
  https://github.com/AcademySoftwareFoundation/Imath.git (v3.1.12)`).
  `PkgConfig` and `Doxygen` were not found; neither is needed (the
  VM build hit the same lines).
- `Looking for a CUDA compiler - NOTFOUND` / `CUDA not found`
  (Section 1.2). `COMPILER_SUPPORTS_MARCH_NATIVE - Failed`
  (expected: MSVC does not take `-march=native`; the flag only
  applies to CUDA compiles in this CMakeLists, so
  `PBRT_BUILD_NATIVE_EXECUTABLE=ON` is a no-op for this CPU/MSVC
  build and the binary carries no host-specific tuning).
- `Configuring done (34.1s)` / `Generating done (1.1s)` /
  `Build files have been written to: .../pbrt-v4/build`.
  Solution file `PBRT-V4.sln` present.

Configure stderr held only benign diagnostics: a CMake dev warning
(CMP0077 in libdeflate's `CMakeLists.txt`), the expected
`FindImath.cmake` warning (Imath was then fetched), and `fatal: No
names found, cannot describe anything.` from `git describe` inside
a shallow submodule checkout.

Cache values recorded for the record (`build\CMakeCache.txt`):
`CMAKE_GENERATOR:INTERNAL=Visual Studio 17 2022`,
`CMAKE_GENERATOR_PLATFORM:INTERNAL=x64`,
`CMAKE_CUDA_COMPILER:FILEPATH=NOTFOUND`,
`PBRT_OPTIX_PATH:PATH=` (empty),
`OPENEXR_BUILD_PYTHON:BOOL=OFF`,
`PBRT_USE_PREGENERATED_RGB_TO_SPECTRUM_TABLES:BOOL=OFF` (spectrum
tables are generated at build time by the `rgb2spec_opt` host tool,
as in the default build; no `rgb2spectrum` checkout or vcpkg needed,
unlike PBRT's CI which uses pregenerated tables),
`PBRT_BUILD_NATIVE_EXECUTABLE:BOOL=ON`.

### 6. Build record

- Pass 1: launched 14:00:18 EST, 2026-11-16. All 40 projects
  compiled and linked; `pbrt.exe` linked at 14:01:25, last log
  write 14:01:26 (68-second observed window). The SSH channel
  dropped at that point and the exit code was never observed; the
  remote process tree was reaped by the disconnect (verified: no
  `cmake`/`MSBuild`/`cl`/`link` processes remained, wrapper
  PowerShell gone). The pass-1 log was preserved as
  `cmake-build-pass1.log` on the PC and copied to the VM.
- Pass 2: identical command, launched 14:05:13 EST. Exit 0 in
  1.8 s (`BUILD_CMD_START=14:05:15.90`, `BUILD_CMD_END=14:05:17.69`,
  `BUILD_CMD_EXIT=0` in `build-status.txt`). 42-line log, all
  projects reported up to date, zero errors, zero warnings. This
  confirms pass 1 had completed every target.
- Total build activity: ~68 s (full compile+link) + 1.8 s
  (incremental confirmation) + 35.2 s configure. Treat the 68 s as
  an observed window (launch to last log write), not a stopwatch
  measurement of the compiler alone; the machine was otherwise idle.
- Pass-1 warnings: 189 compiler warnings, zero errors. By code:
  122x C4244, 56x C4267, 9x C4996, 1x C4334, 1x C4005. All benign
  conversion/deprecation warnings of the kind this codebase
  produces under MSVC; none fail the build.
- Pass-1 log contains zero mentions of `nvcc`, `cuda`, or `optix`.
- Outputs in `pbrt-v4\build\Release\`:

| Executable | Bytes |
| --- | --- |
| `pbrt.exe` | 49,321,984 |
| `pbrt_test.exe` | 49,180,672 |
| `imgtool.exe` | 47,162,368 |
| `plytool.exe` | 46,600,192 |
| `pspec.exe` | 46,236,672 |
| `nanovdb2pbrt.exe` | 42,117,632 |
| `cyhair2pbrt.exe` | 28,672 |
| `soac.exe` | 57,344 |
| `rgb2spec_opt.exe` | 45,056 |

(`pbrt_test.exe` was built but not run; running the unit suite was
out of scope for this task. The Cornell render in Section 7 is the
functional verification.)

### 7. Verification evidence

#### 7.1 Help / banner

`pbrt.exe --help` exits 0 and prints the full usage text (options
listed in Section 4.8). Every render prints the banner:

```
pbrt version 4 (built Nov 16 2026 at 14:01:18)
Copyright (c)1998-2021 Matt Pharr, Wenzel Jakob, and Greg Humphreys.
```

#### 7.2 Cornell box render

Command: Section 4.8. Exit 0, wall time 0.67 s, 24 threads
(`--nthreads 24`), seed 0, 256x256, 16 spp, `path` integrator.
Render log shows the progress lines and one expected warning:

```
Warning: cornell-windows.png: 4350 out of gamut pixel channels clamped to [0,1].
```

(This clamp warning is normal for the bright ceiling area light;
it is not an error.)

Output: `cornell-windows.png`, 256x256, 8-bit RGB, 143,203 bytes,
SHA-256 `512d720dc64a4773db8e5bdf8d3bd95ae8879431e1cb0b012ca9569a2e8827cb`.
The hash is recorded only; hash equality with the VM/GCC render
(`0bf203d1...`) was explicitly NOT required, because MSVC vs GCC
floating-point/libm differences can legitimately change bits. The
hashes do differ, as expected; the aggregate statistics match
(see below).

Brightness (mean of per-pixel `(R+G+B)/3`, 0-255 scale):

| Measurement | Value |
| --- | --- |
| VM established path result (reference) | 82.59 |
| This build, all 65,536 pixels (VM re-analysis with PIL) | 82.58 |
| This build, stride-8 sample, 1,024 pixels (on-PC .NET analysis) | 82.35 |

The full-pixel mean matches the reference to 0.01. The image is
not black: pure-black fraction 0.0241 (all pixels; shadowed
corners/crevices only).

Probe pixels (identical values from the on-PC `System.Drawing`
read and the VM PIL re-read, confirming the transferred file):

| Probe | Location (x,y) | RGB | Read |
| --- | --- | --- | --- |
| Left wall | (32, 128) | 137, 33, 32 | red |
| Right wall | (224, 128) | 54, 113, 63 | green |
| Ceiling light | (128, 32) | 255, 255, 255 | white area light |
| Floor | (128, 224) | 105, 93, 95 | neutral, slight warm bounce |
| Center | (128, 128) | 95, 82, 77 | neutral |
| Short-box area | (64, 192) | 11, 1, 1 | shadowed box side |
| Tall-box area | (176, 160) | 73, 79, 68 | neutral box face |

Visual read (rendered PNG inspected on the VM): textbook Cornell
box. Red left wall, green right wall, white back/floor/ceiling,
bright white rectangular ceiling area light, two boxes (short box
front-left in shadow with a lit glossy top, tall box center-right
with lit and shadowed faces), visible red/green color bleeding
onto the floor and back wall (global illumination working).
Uniform fine grain is present throughout, as expected at 16 spp
with an unbiased path integrator; it is not a defect.

The rendered PNG is kept at `~/workspace/hero-frame-work/cornell-windows.png`
on the VM, next to the scene file `~/workspace/hero-frame-work/cornell.pbrt`.

#### 7.3 Hero-frame time calibration

Cornell: 0.67 s for 65,536 pixels at 16 spp on 24 threads.
A 2560x1440 frame has 3,686,400 pixels, 56.25x more. Naive linear
pixel scaling at the same spp/integrator gives 0.67 x 56.25 = 37.7 s.
Treat this as a rough lower-bound calibration only: the hero scene
has far more geometry and lights than the Cornell box, and spp may
differ. Scale the estimate with spp and scene complexity, use
`--write-partial-images` for long renders so progress is visible on
disk, and measure the first hero render rather than trusting the
extrapolation.

### 8. Rendering the hero frame (for the later agent)

Binary (CPU-only; no `--gpu` flag exists in this build):

```
C:\Users\muse-build.PS5KILLER\hero-frame\pbrt-v4\build\Release\pbrt.exe
```

Template (run from the directory holding the scene, or pass
`--outfile`; the Film `filename` in the `.pbrt` file is relative
to the working directory):

```
pbrt.exe --seed 0 --nthreads 24 --spp <n> <scene>.pbrt
```

Useful flags (from `--help`): `--spp <n>` overrides the scene's
sample count; `--outfile <filename>` overrides the Film filename;
`--write-partial-images` writes progress images during the render;
`--quiet` suppresses non-error output; `--stats` prints statistics
after rendering. Keep the working directory under the `muse-build`
home. The build is incremental: if sources ever change, re-run the
Section 4.7 command; a no-op re-run takes ~2 s.

### 9. Gotchas

G1. Tools not on PATH. `cl.exe`, `cmake.exe`, `ninja.exe`, and
`vswhere` are absent from `PATH` in the SSH session. Use full
paths (Section 1). The VS 2022 CMake generator avoids needing the
Developer Command Prompt entirely; prefer it over Ninja (which
would need `vcvarsall.bat` environment import, a quoting hazard
through SSH).

G2. PowerShell via `-File` only. Run scripts as
`powershell -NoProfile -ExecutionPolicy Bypass -File "<path>"`
with no trailing `; echo` or other appended commands. Full cmdlet
names only (no aliases). Write scripts on the VM, transfer with
`scp`, run with `-File`. Inline `-Command` strings mangle
quoting through SSH + `cmd.exe`.

G3. `$ErrorActionPreference = 'Stop'` + native stderr =
`NativeCommandError`. A native program's stderr output becomes a
terminating error under `Stop` (observed with the `pbrt --help`
capture and documented for `sdkmanager` in prior work). Build and
verify scripts use `$ErrorActionPreference = 'Continue'`, check
`$LASTEXITCODE` explicitly after every native call, and redirect
native output to files.

G4. `Start-Process -Wait` with `-RedirectStandardOutput` /
`-RedirectStandardError` HANGS. Observed on configure: `cmake.exe`
exited (build files written, log complete, no CMake/MSBuild
process remaining) but the waiting PowerShell never returned; the
wedged process (verified by PID + start time before killing) had
to be stopped with `Stop-Process -Force`. Never use that
combination for long-running native tools here. Use `cmd.exe`
file redirection (`> log 2>&1` inside a `.cmd` file) instead,
which waits correctly on the child exit.

G5. Batch-file `ERRORLEVEL` hazard. A `rem` comment (or any
command, including `echo`) between a command and its error check
resets `ERRORLEVEL` and masks failures. In `build-pbrt.cmd` the
exit code is captured on the very next line with
`set BUILD_EXIT=%ERRORLEVEL%`, and all later lines use
`%BUILD_EXIT%`. Never insert lines between the build command and
the capture line.

G6. `.cmd` files need CRLF. Write them with CRLF line endings
(convert on the VM before `scp`); LF-only batch files misbehave
under `cmd.exe`. `.ps1` files are fine with LF.

G7. sshd-context limits. `fsutil`, `tasklist`, CIM/WMI, and
`Get-Service` are access-denied in the SSH session. Use `dir` for
disk space, .NET `[System.IO.DriveInfo]::GetDrives()` for free
space (note: `Get-PSDrive` reported `FreeGB=0` for every drive in
this context; do not trust it), registry reads for OS version,
and `Get-Process` for process checks (some processes show blank
CPU/start-time; that is an access boundary, not an error).

G8. SSH channel drops leave half-open local sockets. Twice, the
local `ssh` client kept waiting after the remote side was gone:
once for the wedged configure PowerShell (G4), once when the
channel dropped mid-build and the remote tree was reaped (build
log frozen at the last linked target). Defenses used: status /
marker files written by the remote scripts themselves
(`build-status.txt`, `build-wrapper-status.txt`,
`verify-status.txt`), so a fresh short SSH session can verify the
outcome from files; incremental builds, so a re-run after a drop
is cheap and safe; and never trusting a hung session's silence.
If a session hangs with no remote process activity, verify from a
fresh session, then kill the local client. Do not re-run a build
blind while an earlier instance might still be running; check
with `Get-Process` first.

G9. `pbrt --help` writes usage to stderr. Capturing it with
PowerShell `2>` redirection produces `NativeCommandError` wrapper
text around the first line (cosmetic; the full text lands in the
file). Prefer `cmd.exe` redirection for clean logs. Likewise the
render's clamp warning goes to stderr while the banner and
progress go to stdout.

G10. `py.exe` is not Python. `C:\Windows\py.exe` exists but
reports no installed Pythons. Do not mistake its presence for a
working Python. After any future Python install, verify with
`python --version` in a FRESH SSH session (a `PATH` change in
HKCU is only picked up by new sessions) and with `py --list`.

G11. Configure downloads dependencies. OpenEXR's CMake fetches
Imath v3.1.12 and libdeflate v1.18 from GitHub into
`build\_deps\` at configure time. The PC needs HTTPS access to
`github.com` at configure time (verified). No vcpkg, no Chocolatey,
no admin-installed packages are needed; do not install them to
"help" the build.

G12. Do not "fix" the Python failure with a service change.
Starting, reconfiguring, or repairing `msiserver`, and any
`msiexec /regserver` style repair, needs admin rights this account
does not have. The failure is a Boss-hand item (Section 1.1). The
embeddable Python zip was deliberately NOT substituted: the task
required the installer route or a blocker report, and the build
does not need Python.

### 10. File inventory

On the VM (workspace):

| Path | Contents |
| --- | --- |
| `~/workspace/hero-frame-work/windows-cpu-build-procedure.md` | this document |
| `~/workspace/hero-frame-work/cornell.pbrt` | generated Cornell scene (SHA-256 `f34736dd...`) |
| `~/workspace/hero-frame-work/cornell-windows.png` | rendered Cornell box (SHA-256 `512d720d...`) |
| `~/workspace/pbrt-build/pbrt-v4-20e41fd8.tar.gz` | fallback source tarball (verified, unused; SHA-256 `502fb58e...`) |

Log copies retrieved to the VM during the run (configure stdout /
stderr, `CMakeCache.txt`, pass-1 and pass-2 build logs, Python
installer bundle + MSI logs) were working copies; the authoritative
copies remain on the PC under `hero-frame\` (Section 2).

### 11. Rebuild

Incremental (safe to re-run any time; ~2 s when up to date):

```
& cmd /c C:\Users\muse-build.PS5KILLER\hero-frame\build-pbrt.cmd
```

(from PowerShell; check `$LASTEXITCODE`, or read
`build-status.txt`). Clean rebuild: delete
`pbrt-v4\build\`, re-run configure (Section 4.6, after the Section
4.5 sanitization), then build (Section 4.7). A clean rebuild
re-downloads Imath/libdeflate at configure time. Never delete or
modify the `pbrt-v4` source checkout to "clean" it; the pinned
commit + submodule SHAs are the verified state.

### GPU build status (WORKING, 2026-11-17)

The GPU renderer is ESTABLISHED on PS5Killer: PBRT-v4 at the pinned
commit, built with CUDA 13.2 + OptiX 9.1.0, renders on the RTX 3090
Ti, deterministically. History: blocked 2026-11-16 (no OptiX SDK, no
admin from the `muse-build` SSH session); unblocked 2026-11-17 from
an interactive session with Boss present.

#### GPU build identity

| Item | Value |
| --- | --- |
| Account | `ps5killer` (interactive logon), NOT an administrator (`WindowsPrincipal.IsInRole(Administrator)` = False) |
| GPU / driver | NVIDIA GeForce RTX 3090 Ti, 24,564 MiB, driver 621.01 (`nvidia-smi`), detected arch `sm_86` |
| CUDA | 13.2, `nvcc` V13.2.78 (`nvcc --version`), `CUDA_PATH=C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.2` |
| OptiX | SDK 9.1.0 (`#define OPTIX_VERSION 90100` in `include\optix.h`), installed at `C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0` |
| Toolchain | MSVC 14.41.34120 / `cl.exe` 19.41.34123, CMake 3.29.5-msvc4, generator `Visual Studio 17 2022` x64 (primary) or VS-bundled Ninja (alternative) |
| CUDA VS integration | `visual_studio_integration_13.2` (added 2026-11-17; see Prerequisites 4) |
| Source | fresh clone `C:\Users\PS5Killer\pbrt-gpu\pbrt-v4` at `20e41fd83789f12550e2c31b2047898c9e20e46c`, tree `4760a626084fc72d2e76911a2254d356030b8aab` (matches `pbrt.lock.json`); 12 submodules at the Section 4.4 commits |
| Build dir (primary) | `C:\Users\PS5Killer\pbrt-gpu\pbrt-v4\build-gpu-vs` (VS generator, Release) |
| Binary (primary) | `...\build-gpu-vs\Release\pbrt.exe`, 98,992,128 bytes |
| Build dir (alternative) | `...\pbrt-v4\build-gpu-ninja` (Ninja, Release); binary `...\build-gpu-ninja\pbrt.exe`, 98,507,776 bytes, banner `pbrt version 4 (built Nov 17 2026 at 01:22:21)` |

The `muse-build` hero-frame tree (`C:\Users\muse-build.PS5KILLER\hero-frame`)
is access-denied from the `ps5killer` account, so the GPU build is a
separate fresh clone; the CPU build in that tree was not touched.

#### Prerequisites added

1. OptiX SDK 9.1.0. Free; the download needs an NVIDIA Developer
   Program login (Boss downloaded it with his own account from
   `https://developer.nvidia.com/designworks/optix/download`).
   Installer `NVIDIA-OptiX-SDK-9.1.0-win64.exe`, 57,659,400 bytes,
   SHA-256 `0b3134059ca6d2a3e2f7cc034712186ce06c3675b1b8d110f3edc3db6b2b56a1`,
   Authenticode Valid, signer `CN=NVIDIA Corporation` (DigiCert
   Trusted G4 Code Signing CA1). Its manifest is
   `requireAdministrator`: it was launched from the session and Boss
   approved the UAC prompt. Exit 0, 23 s, default directory.
   Compatibility: the download page requires an R590+ driver (621.01
   installed) and "a recent CUDA toolkit" (no version pin); CUDA 13.2
   worked.
2. `PBRT_OPTIX_PATH` persisted for the user account:
   `[Environment]::SetEnvironmentVariable('PBRT_OPTIX_PATH', 'C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0', 'User')`;
   verified in `HKCU\Environment` (`reg query`) and from a new
   PowerShell process. Processes started before the change do not see
   it; the configure script also sets it explicitly.
3. Python: 3.11.9 was already installed for this account
   (`python --version`; `py --list` also shows 3.10 and 3.14). The
   converter runs on the PC: `scene_to_pbrt.py` output for
   `cornell.json` is byte-identical to the VM file (`f34736dd...`)
   after CRLF to LF normalization (Python on Windows writes CRLF;
   PBRT parses both, verified). `python3` on this PC is the Microsoft
   Store stub (it fails); the render scripts fall back to `python`.
4. CUDA Visual Studio Integration (needed by the VS generator; see
   below). The CUDA 13.2.1 install had no `%CUDA_PATH%\extras\`.
   Added 2026-11-17 on Boss's word with the official network
   installer
   `https://developer.download.nvidia.com/compute/cuda/13.2.1/network_installers/cuda_13.2.1_windows_network.exe`
   (no login): 10,344,712 bytes, MD5
   `6b3cd0b2af03abcd6ced01e8b38dcb1e` (matches NVIDIA's published
   `docs/sidebar/md5sum.txt`), SHA-256
   `f2f9dff38a3716c30b91e45d2f2f8a3f3989ac95b8dc9821fa1facaf0ac41633`,
   Authenticode Valid, `CN=NVIDIA Corporation`. Manifest
   `requireAdministrator`; Boss approved UAC. Command (only this
   subpackage, no reboot):
   `cuda_13.2.1_windows_network.exe -s visual_studio_integration_13.2 -n`.
   Exit 0, 51 s. Result: `%CUDA_PATH%\extras\visual_studio_integration\MSBuildExtensions\`
   and `CUDA 13.2.props/.targets/.Version.props/.xml` under
   `...\VC\v170\BuildCustomizations\`. Toolkit unchanged afterwards
   (`nvcc` V13.2.78, `version.json` 13.2.1).

#### Generator: Visual Studio 17 2022 (primary), Ninja (alternative)

Before prerequisite 4, the Section 4.6 VS generator could not see
CUDA: configure reported `Looking for a CUDA compiler - NOTFOUND`
with `nvcc` on `PATH`, and a minimal `project(p LANGUAGES CXX CUDA)`
with `-G "Visual Studio 17 2022"` failed with `No CUDA toolset
found.` (`CMakeDetermineCompilerId.cmake:563`). Cause: the missing
CUDA Visual Studio Integration. The Ninja build below was made first
for that reason. After prerequisite 4 the same minimal probe
configures clean (`The CUDA compiler identification is NVIDIA
13.2.78`), and the README's own VS-generator procedure works.

VS-generator configure (`C:\Users\PS5Killer\pbrt-gpu\configure-gpu-vs.cmd`,
CRLF, cmd.exe redirection per G4-G6; CUDA left on `PATH`, NO Section
4.5 sanitization; no `vcvarsall` needed):

```batch
set "PBRT_OPTIX_PATH=C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0"
"<VS CMake>\cmake.exe" -S C:\Users\PS5Killer\pbrt-gpu\pbrt-v4 -B C:\Users\PS5Killer\pbrt-gpu\pbrt-v4\build-gpu-vs -G "Visual Studio 17 2022" -A x64 "-DPBRT_OPTIX_PATH=C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0"
```

Findings (`cmake-configure-gpu-vs.log`): `Found CUDA: 13.2.78`,
`The CUDA compiler identification is NVIDIA 13.2.78`, `Detected CUDA
Architecture: sm_86`, `Configuring done (44.9s)`; cache
`CMAKE_GENERATOR:INTERNAL=Visual Studio 17 2022`,
`PBRT_OPTIX_PATH:PATH=C:/ProgramData/NVIDIA Corporation/OptiX SDK 9.1.0`.
Same benign CMP0104 dev warnings as below.

VS-generator build (`build-gpu-vs.cmd`: the Section 4.7 command
against `build-gpu-vs`): exit 0, 2026-11-17 01:38:25 to 01:41:18
(173 s), zero errors, 196 compiler/linker warnings (benign, e.g.
`LNK4098`). `--help` shows `--gpu` / `--gpu-device`. Cornell results
are bit-identical to the Ninja build (see Verification).

`nvcc` 13.2 + MSVC 14.41 was proven first with PBRT's own probe:
`nvcc -lcuda cmake\checkcuda.cu -ccbin <MSVC cl.exe>` inside
`vcvarsall x64` built and printed `sm_86` (exit 0).

Ninja configure (alternative; `C:\Users\PS5Killer\pbrt-gpu\configure-gpu-ninja.cmd`,
CRLF, cmd.exe redirection per gotchas G4-G6; CUDA left on `PATH`, NO
Section 4.5 sanitization; works without the VS integration):

```batch
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvarsall.bat" x64
set "PBRT_OPTIX_PATH=C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0"
"<VS CMake>\cmake.exe" -S C:\Users\PS5Killer\pbrt-gpu\pbrt-v4 -B C:\Users\PS5Killer\pbrt-gpu\pbrt-v4\build-gpu-ninja -G Ninja "-DCMAKE_MAKE_PROGRAM=<VS>\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe" -DCMAKE_BUILD_TYPE=Release "-DPBRT_OPTIX_PATH=C:\ProgramData\NVIDIA Corporation\OptiX SDK 9.1.0"
```

(`<VS CMake>` = the Section 1 CMake path; `<VS>` =
`C:\Program Files\Microsoft Visual Studio\2022\Community`.)

Configure findings (`cmake-configure-gpu-ninja.log`): `Looking for a
CUDA compiler - C:/Program Files/NVIDIA GPU Computing
Toolkit/CUDA/v13.2/bin/nvcc.exe`, `Found CUDA: 13.2.78`, `The CUDA
compiler identification is NVIDIA 13.2.78`, `Detected CUDA
Architecture: sm_86`, `Configuring done (27.1s)`. Cache:
`PBRT_OPTIX_PATH:PATH=C:/ProgramData/NVIDIA Corporation/OptiX SDK 9.1.0`;
`build.ninja` defines `PBRT_BUILD_GPU_RENDERER` and passes
`--gpu-architecture=sm_86`. Benign CMake dev warnings: CMP0146
(FindCUDA) and CMP0104 (empty `CUDA_ARCHITECTURES`; PBRT passes the
arch flag itself). The failed pre-integration VS attempt lives in a
separate `build-gpu\` directory and is unused.

Build (`build-gpu-ninja.cmd`: `vcvarsall x64`, then `cmake --build
...\build-gpu-ninja --config Release --parallel 24`, exit captured on
the next line per G5): exit 0, 2026-11-17 01:21:15 to 01:23:18 (125 s
wall), 471/471 steps, zero errors, 170 warning lines. No PBRT source
was patched. CUDA 13.2 + MSVC 14.41 + OptiX 9.1 is therefore
VERIFIED for this pin.

#### Verification (2026-11-17)

`pbrt.exe --help` lists `--gpu  Use the GPU for rendering.` and
`--gpu-device <index>  Use specified GPU for rendering.`

Cornell (repo converter, `cornell.json`: 256x256, 16 spp, halton,
`path`, maxdepth 5), all with `--seed 0` and `--outfile`:

| Run | Flags | Exit | SHA-256 of PNG |
| --- | --- | --- | --- |
| GPU path #1 | `--gpu` | 0 | `922df6895cdc4a9624cfe25b7cd795a3a387c560feb59a2a46036cd49c922eca` |
| GPU path #2 | `--gpu` | 0 | `922df6895cdc4a9624cfe25b7cd795a3a387c560feb59a2a46036cd49c922eca` |
| CPU path #1 (same binary) | `--nthreads 24` | 0 | `512d720dc64a4773db8e5bdf8d3bd95ae8879431e1cb0b012ca9569a2e8827cb` |
| CPU path #2 (same binary) | `--nthreads 24` | 0 | `512d720dc64a4773db8e5bdf8d3bd95ae8879431e1cb0b012ca9569a2e8827cb` |
| GPU, scene integrator `bdpt` | `--gpu` | 0 | `922df689...` (volpath; see below) |
| GPU, scene integrator `ambientocclusion` | `--gpu` | 0 | `922df689...` (volpath; see below) |

The table is the Ninja binary. The VS-generator binary
(`build-gpu-vs\Release\pbrt.exe`) was run through the identical
procedure and produced the identical hashes: GPU path `922df689...`
twice, CPU path `512d720d...` twice, bdpt/AO on GPU `922df689...`;
its `pbrt.exe` was listed as a compute process in every `--gpu` run
and in no CPU run.

- GPU determinism: two identical GPU runs, identical hashes. PASS.
- GPU vs CPU: hashes differ (expected; the GPU wavefront renderer
  is a different implementation). GPU mean brightness 82.47 vs CPU
  82.58 (mean of per-pixel `(R+G+B)/3`, 0-255, all 65,536 pixels,
  .NET `System.Drawing`); GPU probes left wall 140,31,31 (red),
  right wall 58,114,65 (green), ceiling light 255,255,255. 4327 vs
  4350 clamped channels.
- The CPU mode of the GPU binary reproduces the Section 7.2 CPU
  render bit for bit (`512d720d...`, mean 82.58, identical probe
  pixels), so the Ninja/GPU build did not change CPU results.
- bdpt / ambientocclusion on the GPU: NOT AVAILABLE. PBRT prints
  `Ignoring specified integrator "bdpt": the wavefront integrator
  always uses a "volpath" integrator.` (same for
  `ambientocclusion`) and renders volpath; both hashes equal the path
  hash. This is PBRT-v4's design: the GPU (wavefront) renderer only
  implements volpath. bdpt and ambientocclusion remain CPU-only
  (render without `--gpu`).
- GPU use: during each `--gpu` run `nvidia-smi
  --query-compute-apps` listed `...\build-gpu-ninja\pbrt.exe` as a
  compute process (never during the CPU runs). The 16 spp render
  itself takes ~0.1 s (1.4 s wall incl. startup; the first run 5.5 s
  incl. OptiX module compile), too short to sample reliably. An
  8192 spp run of the same scene (`--gpu --seed 0 --spp 8192`, 22.7 s
  wall) held `utilization.gpu` at 85-91% (200 ms samples) against an
  idle baseline of 2-17% before and after. PASS.

#### GPU usage

```
C:\Users\PS5Killer\pbrt-gpu\pbrt-v4\build-gpu-vs\Release\pbrt.exe --gpu --seed 0 --outfile <out.png> <scene>.pbrt
```

`--gpu-device <index>` selects a GPU (only device 0 exists). Use
`path` or `volpath` scenes for GPU renders; any other integrator is
replaced by volpath with only a warning, so prefer the render
scripts' `--device` routing (see Render a frame / Render a clip),
which refuses that case. From Git Bash on the PC:
`export PBRT_BIN=/c/Users/PS5Killer/pbrt-gpu/pbrt-v4/build-gpu-vs/Release/pbrt.exe`.
Rebuild: re-run `build-gpu-vs.cmd` (or `build-gpu-ninja.cmd`;
incremental). The CPU build in Sections 4-11 is unchanged and
remains valid.

## Render a frame

```sh
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell.png
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell-bdpt.png \
  --integrator bdpt --spp 16
bash renderer/render-frame.sh renderer/scenes/cornell.json /tmp/cornell-ao.png \
  --integrator ambientocclusion --spp 16
```

Flags override the scene's render block: `--spp`, `--integrator`,
`--maxdepth`, `--width`, `--height`, `--format`, `--seed`,
`--nthreads`, `--camera-position`, `--camera-lookat`, `--pbrt`.
`--format png|exr` overrides `render.format` and must agree with
the output filename's extension. `--asset-root DIR` (repeatable)
adds a directory outside the scene file's directory from which
PLY and imagemap files may be read; see `scene-schema.md`. The
script fails closed on any error and verifies the output file
exists and is non-empty. Same seed + same settings = byte-identical
output (verified in Phase 1; see the report).

`--device auto|gpu|cpu` (default `auto`) picks CPU or GPU per frame:

| `--device` | path / volpath | bdpt, ambientocclusion, other |
| --- | --- | --- |
| `auto` | GPU if the binary has `--gpu`, else CPU | CPU |
| `gpu` | GPU (fails if the binary is CPU-only) | FAILS (PBRT would silently render volpath) |
| `cpu` | CPU | CPU |

On a CPU-only build (the VM), `auto` is always CPU, so existing
commands behave as before. The script prints the device it used
(`render-frame.sh: device gpu (integrator path, requested auto)`);
`--resolve-device` prints only the decision and exits. `--nthreads`
applies to CPU renders only. Verified on PS5Killer 2026-11-17 with
the VS-built binary: auto/path and auto/volpath resolve to gpu,
auto/bdpt and auto/ambientocclusion to cpu; `--device gpu
--integrator bdpt` exits 1 with the reason; Cornell through the
script gives the same hashes as direct `pbrt` runs (GPU
`922df689...` twice, `--device cpu` `512d720d...`), and auto/bdpt
(`8c63613d...`) and auto/ambientocclusion (`1781ad4a...`) are real
CPU bdpt/AO renders, not volpath.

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

Devices: GPU only (Boss decision 2026-11-17). `--device auto|gpu|cpu`
(default `auto`) is resolved once per clip, so every frame of a clip
renders on the same device: on PS5Killer a path/volpath clip renders
entirely on the GPU; bdpt/ambientocclusion clips (CPU-only in PBRT)
render on the CPU; `--device gpu` with a CPU-only integrator fails
before any frame renders. There is no CPU+GPU frame split. Every
clip writes `frames.txt` (`frame device seconds`) next to the
frames. `--frames-dir DIR` keeps the frames; `--no-video` skips the
ffmpeg stitch (PS5Killer has no ffmpeg; stitch on the VM).

Verified 2026-11-17 (VS-built binary, Cornell dolly, 24 frames,
16 spp): default clip -> `rendering 24 frames on gpu`, `gpu=24`,
~2.0 s/frame; a second render is byte-identical for all 24 frames;
frame 0 hashes `922df689...` (the single-frame GPU Cornell hash);
`--integrator bdpt` -> `cpu=24`; `--device gpu --integrator bdpt`
-> exit 1 before rendering.

HDR + denoise: `--format exr --film gbuffer --no-video` renders
GBuffer EXR frames; `bash renderer/denoise-frames.sh FRAMES OUT`
then runs `imgtool denoise-optix` (albedo/normal-guided) and
`imgtool convert --aces-filmic` per frame into PNGs for ffmpeg.
`--skip-existing` (with `--frames-dir`) resumes an interrupted long
render; each frame is written as `frame_NNNN.partial.<ext>` and
renamed only after `pbrt` succeeds, so a crash never leaves a
truncated frame under the final name. Long renders and the camera
orbit generator: `scenes/hero_frame/README.md` (GPU orbit clip).
Path-traced remakes of the cutscenes: `REMAKE-PLAN.md`.

Why no CPU+GPU split: a `--device both` split (GPU and CPU workers
sharing the frame queue) was built and measured on PS5Killer
2026-11-17, then removed (Cornell dolly, 24 frames, 256x256,
`--no-video`):

| Run | Wall | Frames by device | CPU % (mean) | GPU % (max) |
| --- | --- | --- | --- | --- |
| 256 spp `--device gpu` | 68.2 s | gpu 24 (2.73 s each) | 9 | 91 |
| 256 spp `--device cpu --nthreads 24` | 187.6 s | cpu 24 (7.71 s each) | 82 | 60 (desktop) |
| 256 spp `--device both --nthreads 22` | 68.5 s | gpu 16, cpu 8 | 81 | 91 |
| 1024 spp `--device gpu` | 118.8 s | gpu 24 (4.85 s each) | - | - |
| 1024 spp `--device both --nthreads 16` | 150.4 s | gpu 20 (6.49 s), cpu 4 (37.07 s) | - | - |

The split kept both devices busy but was NOT faster: the GPU renders
a frame ~7.6x faster than all 24 CPU threads, the CPU worker slowed
the GPU worker (PBRT's `--gpu` mode still does scene setup and host
work on CPU threads; GPU frames went 4.85 s -> 6.49 s even with the
CPU worker at 16 threads), and the clip waited on the last slow CPU
frame. Mixed-device clips would also mix two noise patterns.

## Known limits (Phase 1)

- Schema: triangle meshes (inline, PLY, loop-subdivided), legacy
  and typed materials, textures, homogeneous media, point + area
  lights, perspective/thin-lens cameras. No transforms, instancing,
  or explicit normals. See `scene-schema.md`.
- GPU rendering established on PS5Killer (CUDA 13.2 + OptiX 9.1,
  volpath only; see GPU build status in the Windows build section).
  bdpt and ambientocclusion are CPU-only; `--device auto` routes
  them there. The VM renders CPU-only.
- Windows/MSVC CPU build verified 2026-11-16; Windows GPU build
  verified 2026-11-17 with both the VS 2022 generator (primary) and
  Ninja (see above).
- `render-clip.sh` runs one `pbrt` process per frame (a GPU frame
  spends ~2 s of process/scene setup on CPU per frame at Cornell
  size). Clips render on one device; a CPU+GPU frame split was
  measured slower than GPU-only and removed (see Render a clip).
- The converter emits no `ColorSpace` directive: PBRT defaults
  apply (sRGB output for PNG).
