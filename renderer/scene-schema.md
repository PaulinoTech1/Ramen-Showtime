# Ramen-Showtime scene schema (Phase 1)

Our scene description is JSON. `scene_to_pbrt.py` converts it to a
PBRT-v4 `.pbrt` scene file, which PBRT renders. The schema is
deliberately minimal: triangle meshes, one material model, two light
types, one camera type. Anything PBRT can express that this schema
cannot is a later phase, not a hand-edit to generated `.pbrt` files.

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
  "render": { "width": 256, "height": 256, "spp": 16,
              "integrator": "path", "maxdepth": 5 }
}
```

Required keys: `camera`, `materials`, `meshes`. Optional: `name`
(default `"scene"`), `lights` (default `[]`), `render` (defaults:
width 256, height 256, spp 16, integrator `"path"`, maxdepth 5).
Unknown keys anywhere are an error: the converter fails closed
rather than silently ignoring a typo.

## Camera

`position`, `lookAt`, `up`: 3 finite numbers each. `up` must not be
parallel to the view direction. `fov`: vertical field of view in
degrees, 0 < fov < 180. Maps to PBRT `LookAt` + `Camera
"perspective" "float fov"`.

## Materials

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

## Meshes

`positions`: list of [x, y, z] vertices, all finite numbers.
`indices`: flat list of triangle vertex indices, length a multiple
of 3, every index in range. `material`: name of an entry in
`materials`. `name`: unique per mesh (area lights reference meshes
by name).

Winding matters: triangle vertices must wind counter-clockwise as
seen from the side the surface faces. PBRT derives shading normals
from winding when no explicit normals are given, and this schema
gives none. A mesh wound inside-out renders dark or black; that is
author error, not a converter defect. The Cornell box in
`scenes/cornell.json` winds every wall toward the box interior.

## Lights

Two types:

- `{"type": "point", "position": [x, y, z], "color": [r, g, b],
  "scale": s}`: PBRT `LightSource "point"` with `rgb I` = color and
  `float scale` = s, placed by `Translate`. Color components must be
  finite and non-negative; values above 1 are allowed (bright
  lights). `scale` defaults to 1.
- `{"type": "area", "mesh": "<mesh name>", "color": [r, g, b],
  "scale": s}`: PBRT `AreaLightSource "diffuse"` with `rgb L` =
  color and `float scale` = s, attached to the named mesh. The mesh
  must exist and must be listed in `meshes`. The light emits from
  the front (wound) side of the mesh only. `scale` defaults to 1.

## Render block

`width`, `height`: positive integers. `spp`: positive integer pixel
samples. `integrator`: one of the names PBRT-v4 accepts, verified
against the built binary's source at the pinned commit: `path`,
`bdpt`, `ambientocclusion`, `volpath`, `simplepath`, `mlt`, `sppm`,
`randomwalk`. The converter accepts any of these and rejects
anything else. Note the ambient-occlusion integrator is named
`ambientocclusion`, not `ao`. `maxdepth`: non-negative integer,
default 5, passed as PBRT `integer maxdepth`. It has no effect for
`ambientocclusion` and `function`, which do not read it; the
converter omits it for those two because PBRT errors on unused
parameters.

`render-clip.sh` overrides the camera per frame from a keyframe
file; all other fields come from the scene file.

## What is NOT in Phase 1

No transforms, no instancing, no textures, no volumes/media, no
emissive meshes except via area lights, no explicit normals, no
subsurface scattering, no displacement. The converter emits exactly
what the schema describes and nothing else.
