#!/usr/bin/env python3
"""Generate the PBRT hero-frame scene JSON (Golden Chicken Phase 2 in the
ramen shop) from the committed asset sources.

Inputs (all under hero_frame/ next to this script):
  cages.json, materials.json  - detail-pass subdivision cages + material plan
  parts/*.ply                 - 42 per-part posed meshes (frozen pose:
                                clip black_flame_burst, key 2, t = 0.70 s)
  textures/*.png              - procedural maps; regenerate with
                                make_textures.py + make_flame_emission.py
                                (byte-identical; hashes in render README)

Output: hero_frame.json next to this script. Re-running reproduces the
file byte-identically (fixed construction order, fixed float repr).

The shop set is authored here from primitives (no Forge environment
templates exist): plank floor, enclosing walls/ceiling, back counter
with broth pots, shelves with bowls/jars, three hanging blank lanterns,
two foreground stools, and bounded steam volumes. STANDING RULE: no
text anywhere - lanterns are plain solid red, no signs, no labels.

Set geometry uses explicit trianglemesh positions/indices (the schema
has no transforms or instancing). Every closed primitive has its
winding verified and corrected against its own centroid, so faces
always point outward.

Camera: the pose-selection 3/4 view, thin-lens DOF with the focal
distance computed from the eye-part centroid (focus on the head/eye).
Lighting: warm key + cool fill + violet rim points, lantern area-light
practicals with matching point lights, and the flame plates' own
image-modulated two-sided area lights (scale FLAME_SCALE, tuned
against violet spill in the full scene).

Tuning knobs live at the top of this file; change one, regenerate,
re-render. Do not hand-edit hero_frame.json.
"""

import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "hero_frame")
OUT = os.path.join(HERE, "hero_frame.json")

# --- Shot / camera (frozen pose; framing finalized from test renders) ---
# Pose-selection view axis (front-left 3/4), moved closer along the axis
# for the 16:9 frame: position = lookAt + 0.87 * (-4.5, 1.4, 5.3), lookAt
# raised to center the flames-to-feet span. Subject spans ndc y
# [-0.88, +0.86] with the full flame shroud in frame (verified by
# projection of the cage bounds; see the iteration notes in the render
# README).
CAMERA_POSITION = [-3.915, 2.968, 4.311]
CAMERA_LOOKAT = [0.0, 1.75, -0.3]
CAMERA_FOV = 40.0
LENS_RADIUS = 0.15          # shallow DOF; 0 is pinhole
# Focal distance is computed from the eye centroid (see build_camera).

# --- Render (spp set by the measured ladder; see render README) ---
FINAL_WIDTH = 2560
FINAL_HEIGHT = 1440
FINAL_SPP = 1024
INTEGRATOR = "volpath"      # steam volumes need a volumetric integrator
MAXDEPTH = 5

# --- Flame emission (detail plan: scale 8 in isolation, tune 5-8 here) ---
# 6.0: scale 8 blew the violet edges out against the lit shop in the
# first full-scene test; 6 keeps the edges vivid without white cores.
FLAME_SCALE = 6.0

# --- Lighting (point-light scales are intensities; PBRT falls off 1/d^2) ---
KEY_POS = [-3.5, 4.5, 3.5]
KEY_COLOR = [1.0, 0.85, 0.65]
KEY_SCALE = 55.0
FILL_POS = [4.5, 2.5, 4.0]
FILL_COLOR = [0.78, 0.82, 1.0]
FILL_SCALE = 16.0
# Violet rims sit close behind the character, well off the back wall:
# at z=-4.5 they blasted the wall purple (1/d^2 at 0.5 m). Moved to
# z=-3.0/-2.8 so the wall falls off and the black parts keep their edge.
RIM_POS = [-0.5, 3.8, -3.0]
RIM_COLOR = [0.55, 0.25, 1.0]
RIM_SCALE = 30.0
RIM2_POS = [2.5, 3.2, -2.8]
RIM2_COLOR = [0.5, 0.25, 1.0]
RIM2_SCALE = 15.0
# Dim warm ceiling light: lifts the room's warm ambient so the violet
# rims read as accents, not as the room's color.
AMBIENT_POS = [0.0, 4.8, -1.0]
AMBIENT_COLOR = [1.0, 0.7, 0.45]
AMBIENT_SCALE = 18.0
LANTERN_LIGHT_COLOR = [1.0, 0.5, 0.25]
LANTERN_LIGHT_SCALE = 18.0
# Lantern globe emission: PBRT divides a uniform area light's scale by
# the photometric (luminance) value of L, so a dark saturated red at
# scale 3 blows out to cream through ACES. Scale 0.6 keeps the globe
# a saturated red-orange. The matching point lights (below the globes)
# carry the actual illumination; the area light is the visible globe.
LANTERN_AREA_COLOR = [0.9, 0.16, 0.05]
LANTERN_AREA_SCALE = 0.6

# --- Steam media (homogeneous; bounded volumes, never a camera medium) ---
STEAM_POT = {"type": "homogeneous",
             "sigma_a": [0.03, 0.03, 0.03],
             "sigma_s": [0.5, 0.5, 0.5], "g": 0.2}
STEAM_THIN = {"type": "homogeneous",
              "sigma_a": [0.01, 0.01, 0.01],
              "sigma_s": [0.045, 0.045, 0.045], "g": 0.4}


# --------------------------------------------------------------------------
# Geometry helpers: explicit trianglemeshes with outward winding.
# --------------------------------------------------------------------------

def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _cross(u, v):
    return [u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0]]


def _dot(u, v):
    return sum(u[i] * v[i] for i in range(3))


def _fix_winding(positions, indices, center):
    """Flip any triangle whose geometric normal points at the centroid.

    All set primitives are closed and convex-ish, so outward == away
    from the centroid. Degenerate (zero-area) triangles are left alone.
    """
    idx = list(indices)
    for t in range(0, len(idx), 3):
        a, b, c = (positions[idx[t]], positions[idx[t + 1]],
                   positions[idx[t + 2]])
        n = _cross(_sub(b, a), _sub(c, a))
        cen = [(a[i] + b[i] + c[i]) / 3.0 for i in range(3)]
        if _dot(n, _sub(cen, center)) < 0:
            idx[t + 1], idx[t + 2] = idx[t + 2], idx[t + 1]
    return idx


def _mesh(name, material, positions, indices, uv, center, medium=None):
    m = {"name": name, "material": material,
         "positions": positions,
         "indices": _fix_winding(positions, indices, center),
         "uv": uv}
    if medium is not None:
        m["medium"] = medium
    return m


def box_mesh(name, material, center, size, medium=None):
    cx, cy, cz = center
    hx, hy, hz = size[0] / 2.0, size[1] / 2.0, size[2] / 2.0
    faces = [
        [[cx + hx, cy - hy, cz - hz], [cx + hx, cy - hy, cz + hz],
         [cx + hx, cy + hy, cz + hz], [cx + hx, cy + hy, cz - hz]],
        [[cx - hx, cy - hy, cz + hz], [cx - hx, cy - hy, cz - hz],
         [cx - hx, cy + hy, cz - hz], [cx - hx, cy + hy, cz + hz]],
        [[cx - hx, cy + hy, cz - hz], [cx + hx, cy + hy, cz - hz],
         [cx + hx, cy + hy, cz + hz], [cx - hx, cy + hy, cz + hz]],
        [[cx - hx, cy - hy, cz + hz], [cx + hx, cy - hy, cz + hz],
         [cx + hx, cy - hy, cz - hz], [cx - hx, cy - hy, cz - hz]],
        [[cx - hx, cy - hy, cz + hz], [cx - hx, cy + hy, cz + hz],
         [cx + hx, cy + hy, cz + hz], [cx + hx, cy - hy, cz + hz]],
        [[cx + hx, cy - hy, cz - hz], [cx + hx, cy + hy, cz - hz],
         [cx - hx, cy + hy, cz - hz], [cx - hx, cy - hy, cz - hz]],
    ]
    positions, uv, indices = [], [], []
    for face in faces:
        base = len(positions)
        positions.extend(face)
        uv.extend([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
        indices.extend([base, base + 1, base + 2,
                        base, base + 2, base + 3])
    return _mesh(name, material, positions, indices, uv, center, medium)


def cylinder_mesh(name, material, center, radius, height, nseg=24,
                  medium=None):
    cx, cy, cz = center
    y0, y1 = cy - height / 2.0, cy + height / 2.0
    positions, uv, indices = [], [], []
    # Side: two rings, seam duplicated for clean UVs.
    for ring, y in ((0, y0), (1, y1)):
        for j in range(nseg + 1):
            th = 2.0 * math.pi * j / nseg
            positions.append([cx + radius * math.cos(th), y,
                              cz + radius * math.sin(th)])
            uv.append([2.0 * j / nseg, float(ring)])
    for j in range(nseg):
        a, b = j, j + 1
        c, d = nseg + 1 + j, nseg + 1 + j + 1
        indices.extend([a, c, d, a, d, b])
    # Caps: center vertex + ring, planar UVs.
    for y, _ in ((y1, 1), (y0, 0)):
        cidx = len(positions)
        positions.append([cx, y, cz])
        uv.append([0.5, 0.5])
        rbase = len(positions)
        for j in range(nseg):
            th = 2.0 * math.pi * j / nseg
            positions.append([cx + radius * math.cos(th), y,
                              cz + radius * math.sin(th)])
            uv.append([0.5 + 0.5 * math.cos(th),
                       0.5 + 0.5 * math.sin(th)])
        for j in range(nseg):
            indices.extend([cidx, rbase + j, rbase + (j + 1) % nseg])
    return _mesh(name, material, positions, indices, uv, center, medium)


def sphere_mesh(name, material, center, radius, squash_y=1.0,
                nlat=16, nlon=24, medium=None):
    cx, cy, cz = center
    positions, uv, indices = [], [], []
    # Bottom pole.
    positions.append([cx, cy - radius * squash_y, cz])
    uv.append([0.0, 0.0])
    # Latitude rings (excluding poles).
    for i in range(1, nlat):
        phi = math.pi * i / nlat  # 0 = top pole
        y = cy + radius * squash_y * math.cos(phi)
        r = radius * math.sin(phi)
        for j in range(nlon + 1):
            th = 2.0 * math.pi * j / nlon
            positions.append([cx + r * math.cos(th), y,
                              cz + r * math.sin(th)])
            uv.append([float(j) / nlon, float(i) / nlat])
    # Top pole.
    top = len(positions)
    positions.append([cx, cy + radius * squash_y, cz])
    uv.append([0.0, 1.0])

    def ring_start(i):
        return 1 + (i - 1) * (nlon + 1)

    for j in range(nlon):  # bottom fan
        indices.extend([0, ring_start(1) + j + 1, ring_start(1) + j])
    for i in range(1, nlat - 1):  # quads between rings
        r0, r1 = ring_start(i), ring_start(i + 1)
        for j in range(nlon):
            a, b = r0 + j, r0 + j + 1
            c, d = r1 + j, r1 + j + 1
            indices.extend([a, c, d, a, d, b])
    last = ring_start(nlat - 1)
    for j in range(nlon):  # top fan
        indices.extend([top, last + j, last + j + 1])
    return _mesh(name, material, positions, indices, uv, center, medium)


# --------------------------------------------------------------------------
# Character binding (detail plan -> schema).
# --------------------------------------------------------------------------

def build_character_textures(plan_textures):
    """Translate the materials.json texture block to schema form.

    Values come from the plan; only the spelling changes (texture
    references become {"texture": name}, file paths gain the asset
    directory). Definition order is preserved: featherAmt precedes
    goldDeepMix and fbmRaw precedes fbmBump, as the schema requires
    for nested references.
    """
    out = {}
    for tname, spec in plan_textures.items():
        kind = spec["kind"]
        params = spec["params"]
        tex = {"class": spec["type"], "kind": kind}
        if kind == "imagemap":
            tex["file"] = "hero_frame/textures/" + params["filename"]
            for key in ("wrap", "encoding", "uscale", "vscale", "scale"):
                if key in params:
                    tex[key] = params[key]
        elif kind == "mix":
            tex["tex1"] = params["tex1"]
            tex["tex2"] = params["tex2"]
            tex["amount"] = {"texture": params["amount"]}
        elif kind == "fbm":
            tex["octaves"] = params["octaves"]
            tex["roughness"] = params["roughness"]
            if "ctmScale" in spec:
                tex["ctmScale"] = spec["ctmScale"]
        elif kind == "scale":
            tex["tex"] = {"texture": params["tex"]}
            tex["scale"] = params["scale"]
        else:
            raise ValueError(f"unhandled plan texture kind {kind!r}")
        out[tname] = tex
    return out


def build_character(cages, plan):
    """Per-part materials, meshes, and flame area lights from the plan."""
    materials = {}
    meshes = []
    lights = []
    for part in sorted(plan["parts"]):
        pp = plan["parts"][part]
        cage = cages["parts"][part]
        mat_name = "mat_" + part
        mat = {"type": pp["pbrtMaterial"]}
        if pp["reflectanceTexture"]:
            mat["reflectance"] = {"texture": pp["reflectanceTexture"]}
        else:
            mat["reflectance"] = pp["reflectance"]
        if pp["pbrtMaterial"] == "coateddiffuse":
            mat["roughness"] = pp["roughness"]
        if pp["displacementTexture"]:
            mat["displacement"] = {"texture": pp["displacementTexture"]}
        materials[mat_name] = mat
        if cage["shape"] == "loopsubdiv":
            meshes.append({"name": part, "material": mat_name,
                           "kind": "loopsubdiv",
                           "positions": cage["positions"],
                           "indices": cage["indices"],
                           "levels": cage["levels"]})
        else:
            ply = "hero_frame/parts/%s.ply" % part
            if not os.path.isfile(os.path.join(HERE, ply)):
                raise ValueError(f"missing part PLY: {ply}")
            meshes.append({"name": part, "material": mat_name,
                           "kind": "ply", "file": ply})
        if pp["areaLight"]:
            al = pp["areaLight"]
            lights.append({"type": "area", "mesh": part,
                           "file": "hero_frame/textures/" + al["filename"],
                           "scale": FLAME_SCALE,
                           "twosided": al["twosided"]})
    return materials, meshes, lights


# --------------------------------------------------------------------------
# Shop set.
# --------------------------------------------------------------------------

SET_MATERIALS = {
    # Plank floor: three alternating warm browns, satin sheen, 3D grain.
    "floorWoodA": {"type": "coateddiffuse",
                   "reflectance": [0.32, 0.20, 0.10], "roughness": 0.6,
                   "displacement": {"texture": "woodBump"}},
    "floorWoodB": {"type": "coateddiffuse",
                   "reflectance": [0.28, 0.175, 0.09], "roughness": 0.6,
                   "displacement": {"texture": "woodBump"}},
    "floorWoodC": {"type": "coateddiffuse",
                   "reflectance": [0.36, 0.225, 0.115], "roughness": 0.6,
                   "displacement": {"texture": "woodBump"}},
    "underFloor": {"type": "diffuse", "reflectance": [0.05, 0.03, 0.02]},
    "wallWood": {"type": "coateddiffuse",
                 "reflectance": [0.30, 0.21, 0.13], "roughness": 0.75,
                 "displacement": {"texture": "woodBump"}},
    "beamWood": {"type": "coateddiffuse",
                 "reflectance": [0.16, 0.11, 0.07], "roughness": 0.8},
    "ceilingWood": {"type": "coateddiffuse",
                    "reflectance": [0.22, 0.155, 0.10], "roughness": 0.85},
    "counterWood": {"type": "coateddiffuse",
                    "reflectance": [0.25, 0.15, 0.08], "roughness": 0.55,
                    "displacement": {"texture": "woodBump"}},
    "counterTop": {"type": "coateddiffuse",
                   "reflectance": [0.18, 0.11, 0.06], "roughness": 0.35},
    "kickDark": {"type": "diffuse", "reflectance": [0.08, 0.05, 0.03]},
    "shelfWood": {"type": "coateddiffuse",
                  "reflectance": [0.28, 0.18, 0.10], "roughness": 0.6},
    # Lanterns: plain solid red paper, blank; glow comes from the area
    # light bound to the lantern mesh, not from the paper color.
    "lanternPaper": {"type": "diffuse",
                     "reflectance": [0.85, 0.22, 0.10]},
    "lanternCap": {"type": "diffuse",
                   "reflectance": [0.05, 0.04, 0.035]},
    "cordDark": {"type": "diffuse", "reflectance": [0.04, 0.03, 0.025]},
    # Real metal for the pots (conductor is right here: the character
    # rejection was about feathers, not metal). Brushed steel.
    "potMetal": {"type": "conductor",
                 "reflectance": [0.65, 0.65, 0.68], "roughness": 0.4},
    "broth": {"type": "coateddiffuse",
              "reflectance": [0.50, 0.28, 0.09], "roughness": 0.12},
    "porcelain": {"type": "coateddiffuse",
                  "reflectance": [0.88, 0.86, 0.80], "roughness": 0.25},
    "jarBlue": {"type": "coateddiffuse",
                "reflectance": [0.12, 0.20, 0.38], "roughness": 0.3},
    "cushionRed": {"type": "diffuse", "reflectance": [0.45, 0.10, 0.07]},
    "stoolWood": {"type": "coateddiffuse",
                  "reflectance": [0.30, 0.19, 0.11], "roughness": 0.6},
    # Steam-volume shells: dielectric at eta 1.0 is optically invisible
    # (zero Fresnel reflectance, no bending); the volume inside the
    # closed mesh carries the scattering medium.
    "steamShell": {"type": "dielectric", "eta": 1.0, "roughness": 0.0},
}

LANTERNS = [
    # Positions solved by projection against the final camera: they
    # land at ndc (-0.60, 0.60), (-0.05, 0.67), (0.45, 0.59) - spread
    # across the upper background, all behind the character.
    (-2.0, 3.15, -2.6),
    (2.5, 3.4, -3.75),
    (5.5, 3.1, -2.0),
]


def build_set():
    meshes = []

    def add(m):
        meshes.append(m)

    # --- Room shell (fully enclosed: no light leaks, no visible void) ---
    # Plank floor: 14 thin boxes with gaps over a dark under-floor.
    add(box_mesh("set_underfloor", "underFloor", [0, -0.08, 0],
                 [14.0, 0.04, 14.0]))
    plank_mats = ["floorWoodA", "floorWoodB", "floorWoodC"]
    for i in range(14):
        z = -6.5 + i * 1.0
        add(box_mesh("set_plank_%02d" % i, plank_mats[i % 3],
                     [0, -0.03, z], [14.0, 0.06, 0.97]))
    # Walls and ceiling.
    add(box_mesh("set_wall_back", "wallWood", [0, 2.75, -5.0],
                 [14.0, 5.5, 0.2]))
    add(box_mesh("set_wall_right", "wallWood", [6.0, 2.75, 1.0],
                 [0.2, 5.5, 12.0]))
    add(box_mesh("set_wall_left", "wallWood", [-6.0, 2.75, 1.0],
                 [0.2, 5.5, 12.0]))
    add(box_mesh("set_wall_front", "wallWood", [0, 2.75, 7.0],
                 [14.0, 5.5, 0.2]))
    add(box_mesh("set_ceiling", "ceilingWood", [0, 5.6, 0],
                 [14.0, 0.2, 14.0]))
    # Back-wall beams + ceiling beams (dark timber, slightly proud).
    for i, y in enumerate((1.2, 3.0, 4.8)):
        add(box_mesh("set_beam_back_%d" % i, "beamWood",
                     [0, y, -4.82], [14.0, 0.22, 0.16]))
    for i, x in enumerate((-4.5, -1.5, 1.5, 4.5)):
        add(box_mesh("set_beam_ceil_%d" % i, "beamWood",
                     [x, 5.3, 0], [0.25, 0.4, 14.0]))

    # --- Counter (behind the character, spanning the back wall) ---
    add(box_mesh("set_counter", "counterWood", [0, 0.5, -3.9],
                 [11.0, 1.0, 1.0]))
    add(box_mesh("set_countertop", "counterTop", [0, 1.05, -3.9],
                 [11.4, 0.1, 1.3]))
    add(box_mesh("set_counter_kick", "kickDark", [0, 0.06, -3.36],
                 [10.6, 0.12, 0.06]))
    # Shelves on the back wall; center kept clear behind the head.
    for i, y in enumerate((2.1, 2.9)):
        add(box_mesh("set_shelf_%d" % i, "shelfWood", [0, y, -4.62],
                     [9.0, 0.08, 0.45]))
    for i, x in enumerate((-3.5, -2.8, 2.8, 3.6)):
        add(cylinder_mesh("set_shelf_bowl_%d" % i, "porcelain",
                          [x, 2.20, -4.62], 0.16, 0.12, nseg=20))
    for i, x in enumerate((-4.0, -3.0, 3.0, 4.0)):
        add(cylinder_mesh("set_shelf_jar_%d" % i, "jarBlue",
                          [x, 3.12, -4.62], 0.14, 0.35, nseg=20))

    # --- Broth pots on the countertop ---
    for i, (x, z, r, h) in enumerate(((-2.0, -3.9, 0.55, 0.5),
                                      (2.3, -3.9, 0.45, 0.45))):
        add(cylinder_mesh("set_pot_%d" % i, "potMetal",
                          [x, 1.10 + h / 2.0, z], r, h, nseg=28))
        add(cylinder_mesh("set_pot_rim_%d" % i, "potMetal",
                          [x, 1.10 + h, z], r + 0.03, 0.08, nseg=28))
        add(cylinder_mesh("set_broth_%d" % i, "broth",
                          [x, 1.10 + h - 0.04, z], r - 0.07, 0.03,
                          nseg=28))
    # Counter bowls at the flanks.
    for i, x in enumerate((-4.2, 4.3)):
        add(cylinder_mesh("set_counter_bowl_%d" % i, "porcelain",
                          [x, 1.16, -3.8], 0.16, 0.12, nseg=20))

    # --- Hanging lanterns (blank paper globes + caps + cords) ---
    for i, (x, y, z) in enumerate(LANTERNS):
        add(sphere_mesh("set_lantern_%d" % i, "lanternPaper",
                        [x, y, z], 0.42, squash_y=0.85))
        add(cylinder_mesh("set_lantern_cap_top_%d" % i, "lanternCap",
                          [x, y + 0.38, z], 0.12, 0.08, nseg=12))
        add(cylinder_mesh("set_lantern_cap_bot_%d" % i, "lanternCap",
                          [x, y - 0.38, z], 0.12, 0.08, nseg=12))
        cord_top = 5.5
        cord_cy = (y + 0.42 + cord_top) / 2.0
        add(cylinder_mesh("set_lantern_cord_%d" % i, "cordDark",
                          [x, cord_cy, z], 0.015, cord_top - y - 0.42,
                          nseg=6))

    # --- Foreground stools (frame edges, softened by DOF) ---
    # Positions solved by projection: lower-left corner (partly cropped,
    # a natural foreground read) and lower-right edge, clear of the
    # character's projected silhouette.
    for i, (x, z) in enumerate(((-3.0, -0.5), (1.25, 2.0))):
        add(cylinder_mesh("set_stool_seat_%d" % i, "stoolWood",
                          [x, 0.58, z], 0.32, 0.08, nseg=20))
        add(cylinder_mesh("set_stool_cushion_%d" % i, "cushionRed",
                          [x, 0.65, z], 0.30, 0.06, nseg=20))
        for j, (dx, dz) in enumerate(((-0.22, -0.22), (0.22, -0.22),
                                      (-0.22, 0.22), (0.22, 0.22))):
            add(cylinder_mesh("set_stool_leg_%d_%d" % (i, j),
                              "stoolWood", [x + dx, 0.29, z + dz],
                              0.035, 0.58, nseg=8))

    # --- Bounded steam volumes (closed meshes, medium on the inside) ---
    add(cylinder_mesh("set_steam_pot_0", "steamShell",
                      [-2.0, 2.6, -3.9], 0.5, 2.0, nseg=20,
                      medium="steamPot"))
    add(cylinder_mesh("set_steam_pot_1", "steamShell",
                      [2.3, 2.45, -3.9], 0.42, 1.8, nseg=20,
                      medium="steamPot"))
    add(box_mesh("set_shaft_0", "steamShell", [2.6, 2.4, -3.5],
                 [1.0, 2.8, 1.0], medium="steamThin"))
    add(box_mesh("set_shaft_1", "steamShell", [-2.6, 2.2, -3.0],
                 [0.8, 2.6, 0.8], medium="steamThin"))
    return meshes


def build_lights(flame_lights):
    lights = list(flame_lights)
    for i in range(len(LANTERNS)):
        lights.append({"type": "area", "mesh": "set_lantern_%d" % i,
                       "color": LANTERN_AREA_COLOR,
                       "scale": LANTERN_AREA_SCALE, "twosided": True})
    for (x, y, z) in LANTERNS:
        # Below the globe: a point at the globe center is shadowed by
        # its own opaque paper. 0.55 down clears the globe + bottom cap.
        lights.append({"type": "point", "position": [x, y - 0.55, z],
                       "color": LANTERN_LIGHT_COLOR,
                       "scale": LANTERN_LIGHT_SCALE})
    lights.append({"type": "point", "position": KEY_POS,
                   "color": KEY_COLOR, "scale": KEY_SCALE})
    lights.append({"type": "point", "position": FILL_POS,
                   "color": FILL_COLOR, "scale": FILL_SCALE})
    lights.append({"type": "point", "position": RIM_POS,
                   "color": RIM_COLOR, "scale": RIM_SCALE})
    lights.append({"type": "point", "position": RIM2_POS,
                   "color": RIM2_COLOR, "scale": RIM2_SCALE})
    lights.append({"type": "point", "position": AMBIENT_POS,
                   "color": AMBIENT_COLOR, "scale": AMBIENT_SCALE})
    return lights


def build_camera(cages):
    """Thin-lens camera focused on the head/eye."""
    eye = cages["parts"]["eye"]["positions"]
    n = len(eye)
    centroid = [sum(p[i] for p in eye) / n for i in range(3)]
    focal = math.dist(CAMERA_POSITION, centroid)
    return {"position": CAMERA_POSITION, "lookAt": CAMERA_LOOKAT,
            "up": [0, 1, 0], "fov": CAMERA_FOV, "type": "thinlens",
            "lensradius": LENS_RADIUS, "focaldistance": focal}


def main():
    with open(os.path.join(ASSETS, "cages.json")) as f:
        cages = json.load(f)
    with open(os.path.join(ASSETS, "materials.json")) as f:
        plan = json.load(f)
    if len(cages["parts"]) != 42 or len(plan["parts"]) != 42:
        raise ValueError("expected 42 character parts")
    for tname in ("feather_bump.png", "feather_mix.png",
                  "scale_bump.png", "skin_bump.png",
                  "flame_emit_A.png", "flame_emit_B.png"):
        if not os.path.isfile(os.path.join(ASSETS, "textures", tname)):
            raise ValueError(
                f"missing texture map: textures/{tname} "
                "(run make_textures.py + make_flame_emission.py)")

    textures = build_character_textures(plan["textures"])
    # Set wood grain: 3D fbm bump (UV-independent, safe on every set
    # mesh), defined after the character textures it does not depend on.
    textures["woodFbm"] = {"class": "float", "kind": "fbm",
                           "octaves": 4, "roughness": 0.5,
                           "ctmScale": 3}
    textures["woodBump"] = {"class": "float", "kind": "scale",
                            "tex": {"texture": "woodFbm"},
                            "scale": 0.02}

    char_materials, char_meshes, flame_lights = build_character(cages,
                                                               plan)
    materials = dict(char_materials)
    materials.update(SET_MATERIALS)
    meshes = list(char_meshes)
    meshes.extend(build_set())

    scene = {
        "name": "hero_frame",
        "camera": build_camera(cages),
        "materials": materials,
        "meshes": meshes,
        "lights": build_lights(flame_lights),
        "textures": textures,
        "media": {"steamPot": STEAM_POT, "steamThin": STEAM_THIN},
        "render": {"width": FINAL_WIDTH, "height": FINAL_HEIGHT,
                   "spp": FINAL_SPP, "integrator": INTEGRATOR,
                   "maxdepth": MAXDEPTH, "format": "exr"},
    }
    with open(OUT, "w") as f:
        json.dump(scene, f, indent=1)
        f.write("\n")
    print(f"wrote {OUT} ({len(meshes)} meshes, "
          f"{len(materials)} materials, {len(textures)} textures)")


if __name__ == "__main__":
    main()
