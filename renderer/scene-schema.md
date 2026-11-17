# Ramen-Showtime scene schema

Our scene description is JSON. `scene_to_pbrt.py` converts it to a
PBRT-v4 `.pbrt` scene file, which PBRT renders. The schema covers
triangle meshes (inline, PLY, loop-subdivided), two material models
(the legacy scalar model and direct per-type selection), textures
(including `mix`/`scale` combiners and a 3D-texture transform),
homogeneous media, two light types (point lights and area lights,
uniform or image-modulated, one- or two-sided), perspective and
thin-lens cameras, and PNG/EXR output. Anything PBRT can express
that this schema cannot is a later phase, not a hand-edit to
generated `.pbrt` files.

All PBRT syntax the converter emits was verified against the pinned
checkout (mmp/pbrt-v4 @ 20e41fd8). Where this schema and PBRT
differ in naming, the doc says so explicitly; the converter never
emits a directive PBRT does not accept.

## Top level

```json
{
  "name": "cornell",
  "camera": { "position": [0.5, 0.5, -1.0], "lookAt": [0.5, 0.5, 0.0],
              "up": [0, 1, 0], "fov": 45 },
  "materials": { "white": { "color": [0.73, 0.73, 0.73],
                            "metalness": 0.0, "roughness": 1.0 } },
  "meshes": [ { "name": "floor", "material": "white",
                "positions": [[0,0,0], [0,0,1], [1,0,1], [1,0,0]],
                "indices": [0, 1, 2, 0, 2, 3] } ],
  "lights": [ { "type": "area", "mesh": "lightquad",
                "color": [1, 1, 1], "scale": 10.0 } ],
  "textures": { "wall": { "class": "spectrum", "kind": "checkerboard",
                          "tex1": [0.9, 0.9, 0.9],
                          "tex2": [0.1, 0.1, 0.1] } },
  "media": { "steam": { "type": "homogeneous",
                        "sigma_a": [0.05, 0.05, 0.05],
                        "sigma_s": [0.6, 0.6, 0.6], "g": 0.0 } },
  "render": { "width": 256, "height": 256, "spp": 16,
              "integrator": "path", "maxdepth": 5 }
}
```

Required keys: `camera`, `materials`, `meshes`. Optional: `name`
(default `"scene"`), `lights` (default `[]`), `textures` (default
`{}`), `media` (default `{}`), `render` (defaults: width 256,
height 256, spp 16, integrator `"path"`, maxdepth 5, no `format`
key). Unknown keys anywhere are an error: the converter fails
closed rather than silently ignoring a typo.

## Camera

`position`, `lookAt`, `up`: 3 finite numbers each. `up` must not be
parallel to the view direction. `fov`: vertical field of view in
degrees, 0 < fov < 180. Maps to PBRT `LookAt` + `Camera
"perspective" "float fov"`.

Thin-lens depth of field: `type` may be `"perspective"` (default)
or `"thinlens"`. `lensradius` (>= 0) and `focaldistance` (> 0) are
optional on a perspective camera and required on a thin-lens one.
Both forms emit `Camera "perspective"` with `"float lensradius"`
and `"float focaldistance"` parameters, because PBRT-v4 has no
`Camera "thinlens"` type: in the pinned checkout, depth of field
is a property of the perspective camera, and an unknown camera
name is a fatal error. A `lensradius` of 0 is a pinhole camera.
`render-clip.sh` overrides only `position`/`lookAt` per frame; the
type and lens parameters come from the scene file unchanged, so a
thin-lens scene clips with a fixed focus. Focus pulls in clips are
not supported.

`medium`: name of a medium from the `media` block; the camera sits
inside it. Emitted as `MediumInterface "" "<name>"` before the
`Camera` directive (PBRT takes the camera medium from the outside
medium in effect there). The medium remains the default outside
medium for the world after `WorldBegin`: shapes and lights inherit
it unless they name their own medium, which is the coherent
reading of a camera inside fog or steam. No reset is emitted,
because an explicit `MediumInterface "" ""` after `WorldBegin`
with a camera medium set deterministically segfaults this PBRT
build (verified by bisection on minimal hand-written scenes: the
crash needs both the camera medium and the reset line, and occurs
in scene finalization after camera creation; it is a PBRT defect,
not a converter defect, and the converter avoids the crashing
sequence).

## Materials

A material without a `"type"` key uses the legacy scalar model. A
material with a `"type"` key uses direct selection: the converter
emits exactly that PBRT material type with the given parameters
and never falls back to another type. The two key sets are
disjoint: legacy keys (`color`, `metalness`, `roughness`) are
rejected on a typed material, and typed keys are rejected on a
legacy material.

### Legacy model (no `"type"` key)

Each material: `color` (3 numbers in [0, 1]), `metalness` (0..1,
default 0), `roughness` (0..1, default 1). The converter maps to
PBRT materials by this fixed rule:

| condition                         | PBRT material    | parameters                              |
|-----------------------------------|------------------|-----------------------------------------|
| metalness >= 0.5                  | `conductor`      | `rgb reflectance` = color, `float roughness` |
| metalness < 0.5 and roughness < 0.5 | `coateddiffuse` | `rgb reflectance` = color, `float roughness` |
| metalness < 0.5 and roughness >= 0.5 | `diffuse`     | `rgb reflectance` = color               |

The boundary values are part of the contract: metalness exactly 0.5
is a conductor, roughness exactly 0.5 is diffuse. `conductor` uses
PBRT's `reflectance` form (not `eta`/`k`); PBRT derives the metal
optics from the reflectance color.

### Typed materials (`"type"` key)

Accepted types: `diffuse`, `coateddiffuse`, `conductor`,
`dielectric`, `subsurface`. Any other value is an error.

Spectrum parameters (`reflectance`, `eta`, `k`, `sigma_a`,
`sigma_s`, `mfp`, `albedo`) take an rgb triple or a texture
binding `{"texture": "<name>"}` naming a spectrum-class texture
(see Textures). Float parameters (`roughness`, `uroughness`,
`vroughness`, `thickness`, `displacement`) take a number or a
texture binding naming a float-class texture. `remaproughness`
takes a JSON boolean. PBRT parameter names are used verbatim in
the emitted directives.

| type | parameters |
|------|------------|
| `diffuse` | `reflectance` (required, rgb in [0, 1] or texture), `displacement` |
| `coateddiffuse` | `reflectance` (required), `roughness` xor `uroughness`/`vroughness` (0..1, PBRT default 0), `thickness` (>= 0, default 0.01), `eta` (number > 0 or rgb triple, default 1.5), `albedo` (rgb in [0, 1] or texture), `g` (-1..1, default 0), `maxdepth` (integer >= 0, default 10), `nsamples` (integer >= 1, default 1), `displacement`, `remaproughness` (default true) |
| `conductor` | exactly one of: `reflectance` (rgb in [0, 1] or texture), or `eta` + `k` together (rgb >= 0 or textures); `roughness` xor `uroughness`/`vroughness` (default 0), `displacement`, `remaproughness` (default true) |
| `dielectric` | `eta` (number > 0 or rgb triple, default 1.5), `roughness` xor `uroughness`/`vroughness` (default 0), `displacement`, `remaproughness` (default true) |
| `subsurface` | one of: `sigma_a` + `sigma_s` together (rgb >= 0 or textures), or `reflectance` (rgb in [0, 1] or texture) with optional `mfp` (rgb >= 0 or texture, default 1), or neither (PBRT's built-in default coefficients); `scale` (>= 0, default 1), `eta` (number > 0, default 1.33), `g` (-1..1, default 0), `roughness` xor `uroughness`/`vroughness` (default 0), `displacement`, `remaproughness` (default true) |

Rules the converter enforces because PBRT would silently degrade
or reject the combination at render time: `conductor` with both
`reflectance` and `eta`/`k` is an error (PBRT rejects both forms);
`eta` without `k` (or vice versa) is an error; `subsurface` with
`sigma_a`/`sigma_s` plus `reflectance` is an error (PBRT would
ignore the reflectance); `sigma_a` without `sigma_s` is an error;
`roughness` combined with `uroughness`/`vroughness` is an error
(give one or the other).

`eta` on `dielectric` and `coateddiffuse` is a scalar or spectrum
value, not a texture: PBRT reads it as a float/spectrum parameter,
not a texture parameter, so no `{"texture": ...}` form exists for
it. (Conductor `eta`/`k` are texture parameters and do accept
bindings.) There is no `bumpmap` parameter in the pinned PBRT:
surface displacement is the `displacement` float-texture binding,
supported by all five types. Normal maps (`string normalmap`) are
not exposed by this schema.

Roughness textures must stay non-negative. PBRT does not clamp a
texture-driven roughness: it takes `sqrt(roughness)` directly, so
a negative value produces NaN and aborts the render on a fatal
check. The converter therefore rejects bindings of textures that
can return negative values: the signed noise textures (`fbm`,
`windy`), literal textures whose provable minimum is negative
(`constant`, `checkerboard`, `dots` with a negative value), and
`mix`/`scale` textures whose inputs can go negative (signedness is
tracked transitively; a `mix` with a texture `amount` is treated as
potentially extrapolating and is rejected). `wrinkled` is allowed:
it returns turbulence, a sum of absolute values, which is
non-negative. Imagemaps cannot be range-checked without reading
pixels, so they are allowed and the author must ensure the image
and `scale` keep values in range.

## Meshes

`kind` selects the mesh form: `"trianglemesh"` (default),
`"ply"`, or `"loopsubdiv"`. `name` is unique per mesh (area lights
reference meshes by name) and `material` names an entry in
`materials`.

- `trianglemesh`: `positions` (list of [x, y, z] vertices, all
  finite numbers), `indices` (flat list of triangle vertex
  indices, length a multiple of 3, every index in range). Optional
  `uv`: one [u, v] pair per position, emitted as PBRT `"point2
  uv"`; required when a 2D texture mapping (`uv`, the default)
  must vary across the mesh. Without `uv`, a 2D-mapped texture
  samples a single point. Emits `Shape "trianglemesh"`.
- `ply`: `file` (path to a `.ply` file; see Asset paths). Emits
  `Shape "plymesh" "string filename"`. PBRT reads the file itself:
  it requires `vertex` elements with `x`/`y`/`z` properties and
  `face` elements with `vertex_indices`; normals (`nx`/`ny`/`nz`)
  and UVs (`u`/`v`, `s`/`t`, `texture_u`/`texture_v`, or
  `texture_s`/`texture_t`) are read when present, and quad faces
  become bilinear patches. A missing file is a converter error.
- `loopsubdiv`: `positions` and `indices` as for `trianglemesh`,
  plus optional `levels` (integer 0..6, default 3, matching
  PBRT's default). Emits `Shape "loopsubdiv" "integer levels"`.
  Loop subdivision takes inline arrays only: the pinned PBRT has
  no filename form for it, so there is no `file` key and no `uv`
  key (subdivision ignores UVs). Each level roughly quadruples the
  triangle count, hence the cap of 6.

`medium` (all kinds) assigns a medium to the mesh; see Media.

Winding matters: triangle vertices must wind counter-clockwise as
seen from the side the surface faces. PBRT derives shading normals
from winding when no explicit normals are given, and this schema
gives none for inline meshes. A mesh wound inside-out renders dark
or black; that is author error, not a converter defect. The
Cornell box in `scenes/cornell.json` winds every wall toward the
box interior.

## Asset paths

`file` paths (PLY meshes, imagemap textures) resolve against the
scene file's directory when relative. The resolved path, with
symlinks resolved, must stay inside the scene directory or inside
a directory passed with the converter's `--asset-root` flag (or
`render-frame.sh --asset-root`); anything else fails closed, even
if the file exists. Absolute paths follow the same rule. The file
must exist and be a regular file. Paths must not contain quotes,
backslashes, or control characters (they are emitted inside PBRT
string quotes). The converter emits the resolved absolute path in
the `.pbrt` file, because PBRT resolves relative paths against the
`.pbrt` file's directory, which is a temp directory when rendering
through `render-frame.sh`.

## Textures

The `textures` block maps names to texture definitions. Each has a
required `class` (`"float"` or `"spectrum"`, the PBRT texture
classes) and a required `kind`. A texture is emitted as `Texture
"<name>" "<class>" "<kind>" ...` after `WorldBegin`, before the
shapes that use it.

Kind availability differs by class in the pinned PBRT; the
converter rejects a kind in a class that does not offer it:

| kind | float | spectrum | parameters |
|------|-------|----------|------------|
| `constant` | yes | yes | `value` (number, default 1; or rgb triple, default white) |
| `checkerboard` | yes | yes | `dimension` (2 or 3, default 2), `tex1`/`tex2` (numbers, defaults 1/0; or rgb triples, defaults white/black), 2D mapping parameters when `dimension` is 2, `ctmScale` when `dimension` is 3 |
| `dots` | yes | yes | `inside`/`outside` (numbers, defaults 1/0; or rgb triples, defaults white/black), 2D mapping parameters |
| `fbm` | yes | no | `octaves` (integer 1..32, default 8), `roughness` (0..1, default 0.5), `ctmScale` |
| `wrinkled` | yes | no | `octaves` (integer 1..32, default 8), `roughness` (0..1, default 0.5), `ctmScale` |
| `windy` | yes | no | `ctmScale` |
| `marble` | no | yes | `octaves` (integer 1..32, default 8), `roughness` (0..1, default 0.5), `scale` (>= 0, default 1), `variation` (>= 0, default 0.2), `ctmScale` |
| `imagemap` | yes | yes | `file` (required; see Asset paths), `scale` (default 1), `invert` (boolean, default false), `wrap` (`clamp`, `repeat`, `black`, `octahedralsphere`; default `repeat`), `filter` (`ewa`, `EWA`, `trilinear`, `bilinear`, `point`; default `bilinear`), `maxanisotropy` (>= 0, default 8), `encoding` (`linear`, `sRGB`, or `gamma <value>`; default `sRGB` for `.png`, else `linear`), 2D mapping parameters |
| `mix` | yes | yes | `tex1`/`tex2` (required; numbers or rgb triples, or texture bindings of the texture's class), `amount` (required; number or float-texture binding) |
| `scale` | yes | yes | `tex` (required; number or rgb triple, or texture binding of the texture's class), `scale` (required; number or float-texture binding) |

`fbm`, `wrinkled`, `windy`, and `marble` are 3D textures (they
sample the shading point, not UVs). `checkerboard` with `dimension`
3 is likewise 3D. The rest are 2D and use a mapping.

3D texture transform: a 3D texture samples through the transform
active at its `Texture` definition time, so its feature frequency
is set by `ctmScale` (a number > 0, allowed only on 3D textures):
the converter emits the definition wrapped in `AttributeBegin` /
`Scale <s> <s> <s>` / `AttributeEnd`, which sets the sampling
transform for that texture only. `ctmScale` on a 2D texture is an
error: a UV-mapped texture ignores the definition-time transform,
so the key would silently do nothing. (The wrapped definition
persists past the `AttributeEnd`: PBRT stores the texture entity
with its transform on the scene builder, outside the popped
graphics state.)

2D mapping parameters: `mapping` (`uv`, `spherical`,
`cylindrical`, `planar`; default `uv`), `uscale`/`vscale`/
`udelta`/`vdelta` (numbers), `v1`/`v2` ([x, y, z], planar only).
PBRT errors on unused parameters, so the converter rejects mapping
keys wherever the mapping in use does not read them: no mapping
keys on 3D textures, none at all for `spherical`/`cylindrical`,
no `v1`/`v2` for `uv`, no `uscale`/`vscale` for `planar`.

Binding: a material parameter takes `{"texture": "<name>"}`. The
texture's class must match the parameter: spectrum parameters
(`reflectance`, `eta`, `k`, `sigma_a`, `sigma_s`, `mfp`, `albedo`)
need spectrum textures; float parameters (`roughness`,
`uroughness`, `vroughness`, `thickness`, `displacement`) need
float textures. A binding to an unknown texture or a wrong-class
texture is an error. Emitted as `"texture <parameter>"
["<name>"]` on the `Material` directive. Nested texture references
(a texture parameter naming another texture) are supported ONLY
for the `mix` and `scale` kinds: their parameters take a literal
or a `{"texture": "<name>"}` binding, and a binding must name a
texture defined earlier in the `textures` block, of the required
class (`tex1`/`tex2`/`tex` match the combining texture's class;
`amount`/`scale` are float). A forward reference, a self-reference,
or any cycle is an error, because PBRT resolves a texture reference
when the referencing texture is created. Every other kind's
parameters take literal values only: `tex1`/`tex2`/`inside`/
`outside` on `checkerboard`/`dots` never name another texture. The
`directionmix`, `bilerp`, and `ptex` texture kinds exist in PBRT
but are not exposed by this schema.

## Media

The `media` block maps names to homogeneous medium definitions.
Each has a required `type` of `"homogeneous"` (the only medium
type this schema exposes) and optional parameters, emitted as
`MakeNamedMedium "<name>" "string type" ["homogeneous"] ...`:

| key | PBRT parameter | meaning |
|-----|---------------|---------|
| `sigma_a` | `rgb sigma_a` | absorption coefficient, rgb >= 0 (default 1) |
| `sigma_s` | `rgb sigma_s` | scattering coefficient, rgb >= 0 (default 1) |
| `g` | `float g` | Henyey-Greenstein asymmetry, -1..1 (default 0) |
| `scale` | `float scale` | density multiplier on both coefficients, >= 0 (default 1) |
| `le` | `rgb Le` | emission, rgb >= 0 (default black) |
| `lescale` | `float Lescale` | emission scale, >= 0 (default 1) |

There is no separate phase-function selection for a homogeneous
medium in PBRT: the phase function is always Henyey-Greenstein and
`g` is its only parameter (`g` = 0 scatters isotropically). There
is no `density` parameter either; `scale` is the density
multiplier. Medium presets (`string preset`) are deliberately not
exposed: PBRT only warns on an unknown preset name and falls back
to the sigma parameters, which would silently change the medium.

Assignment to a shape: a mesh's `medium` key takes a string (the
inside medium; the outside is vacuum) or an object `{"inside":
"<name>" | "" | null, "outside": "<name>" | "" | null}` with at
least one side naming a medium. Emitted as `MediumInterface
"<inside>" "<outside>"` inside the mesh's `AttributeBegin` block,
so it applies to that shape only. A bounded steam volume is a
closed mesh with `medium` naming the steam medium on the inside.
Assignment to the camera is the camera's `medium` key (see
Camera). Media need a volumetric integrator (`volpath`,
`simplevolpath`) to show scattering; with `path`, the medium
interface still affects refraction boundaries.

## Lights

Two types:

- `{"type": "point", "position": [x, y, z], "color": [r, g, b],
  "scale": s}`: PBRT `LightSource "point"` with `rgb I` = color and
  `float scale` = s, placed by `Translate`. Color components must be
  finite and non-negative; values above 1 are allowed (bright
  lights). `scale` defaults to 1.
- `{"type": "area", "mesh": "<mesh name>", "color": [r, g, b],
  "scale": s, "twosided": b}`: PBRT `AreaLightSource "diffuse"`
  with `rgb L` = color and `float scale` = s, attached to the named
  mesh. `scale` defaults to 1. `twosided` (boolean, default false)
  makes the light emit from the back side of the mesh as well as
  the front (wound) side; without it, the light returns zero from
  behind. Flat plates seen from both sides need `twosided: true`.
- `{"type": "area", "mesh": "<mesh name>", "file": "<image>",
  "scale": s, "twosided": b}`: the image-modulated form: PBRT
  `AreaLightSource "diffuse"` with `"string filename"`, whose
  emitted radiance is sampled from the image by the hit UV with
  bilinear filtering and a v-flip (`uv[1] = 1 - uv[1]`), so the
  mesh must carry UVs. Exactly one of `color` and `file` is
  required: PBRT rejects both at once. `file` follows the Asset
  paths rules. `scale` and `twosided` behave as in the uniform
  form. (The image must have R, G, B channels and no NaN/infinite
  pixels; PBRT rejects it otherwise at render time.)

## Render block

`width`, `height`: positive integers. `spp`: positive integer pixel
samples. `integrator`: one of the names PBRT-v4 accepts, verified
against `Integrator::Create` at the pinned commit: `path`,
`bdpt`, `ambientocclusion`, `volpath`, `simplepath`,
`simplevolpath`, `lightpath`, `mlt`, `sppm`, `randomwalk`,
`function`. The converter accepts any of these and rejects
anything else. Note the ambient-occlusion integrator is named
`ambientocclusion`, not `ao`. `maxdepth`: non-negative integer,
default 5, passed as PBRT `integer maxdepth`. It has no effect for
`ambientocclusion` and `function`, which do not read it; the
converter omits it for those two because PBRT errors on unused
parameters.

`format`: `"png"` or `"exr"`. PBRT selects the image writer from
the Film filename extension alone; there is no format directive.
When `format` is present, the converter requires the output image
filename (the `--output-image` argument, or the `OUT` argument to
`render-frame.sh`) to end in the matching extension and fails
closed otherwise, so an EXR request can never silently produce a
PNG. When `format` is absent, the extension alone decides, as
before. `render-frame.sh --format` overrides the scene's `format`.
EXR output was verified with the pinned CPU build: a render with
`format: "exr"` produces a valid OpenEXR file (magic bytes `76 2f
31 01`, readable by `imgtool info`).

`film`: `"rgb"` (default; output unchanged) or `"gbuffer"`.
`gbuffer` emits PBRT's GBufferFilm, which writes the beauty image
plus auxiliary channels (`Albedo.*`, `N.*`, `Ns.*`, `P.*`,
`Variance.*`, `RelativeVariance.*`, `u`/`v`, `dzdx`/`dzdy`) for the
OptiX denoiser. It writes EXR only: the converter fails closed when
`film` is `"gbuffer"` and the output image does not end in `.exr`.
`render-frame.sh --film` overrides it. Verified 2026-11-17 on the
GPU build: the hero scene renders with `--gpu` to a GBuffer EXR with
all channels above, 0 infinite, 0 NaN.

`render-clip.sh` overrides the camera per frame from a keyframe
file; all other fields come from the scene file. By default clips
are an mp4 pipeline over PNG frames. `render-clip.sh --format exr
--no-video` renders EXR frames instead (optionally `--film
gbuffer`); stitching then needs a tone-mapping step first
(`denoise-frames.sh`).

Asset and output paths are emitted with forward slashes: PBRT reads
a backslash inside a quoted string as an escape, so a native
Windows path (`C:\Users\...`) broke parsing (`unexpected escaped
character "U"`). On POSIX the paths are unchanged.

## Denoiser: OptiX on the GPU build only

The CPU build has no denoiser. The only denoiser in the PBRT source
is `imgtool denoise-optix` (NVIDIA OptiX), compiled only under
`PBRT_BUILD_GPU_RENDERER`; the CPU build's `imgtool` reports it as
an unknown command. The PS5Killer GPU build has it (verified
2026-11-17), and `denoise-frames.sh` wires it in: render EXR frames
with `--film gbuffer` (albedo + normal guide the denoiser), then
`denoise-frames.sh FRAMES_DIR OUT_DIR` denoises each frame and tone
maps it with `imgtool convert --aces-filmic` to PNG.

## What is NOT in the schema

No transforms, no instancing, no explicit normals on inline
meshes, no emissive meshes except via area lights, no
`directionmix`/`bilerp`/`ptex` textures, no nested texture
references except `mix`/`scale` parameters naming earlier-defined
textures, no grid/cloud/nanovdb media, no medium presets, no
normal maps, no separate bump parameter (use `displacement`), no
denoiser, no thin-lens focus pulls in clips.
The converter emits exactly what the schema describes and nothing
else.
