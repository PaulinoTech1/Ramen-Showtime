#!/usr/bin/env python3
"""Convert a Ramen-Showtime scene JSON to a PBRT-v4 .pbrt scene file.

Usage:
    scene_to_pbrt.py SCENE.json OUT.pbrt [--output IMAGE]
                                         [--camera-position X Y Z]
                                         [--camera-lookat X Y Z]

--output bakes the image filename into the Film directive (default:
"out.png"). The camera overrides replace the scene file's camera
position/lookAt for one frame; render-clip.sh uses them per frame.

The converter fails closed: any schema violation, unknown key, bad
type, out-of-range value, or out-of-bounds index exits nonzero with
a message naming the offending field. It never emits a partial file
(the output is written only after the whole scene validates).

PBRT-v4 syntax used here was verified against the pinned checkout
(mmp/pbrt-v4 @ 20e41fd8): LookAt/Camera "perspective", Film "rgb",
Sampler "halton", Integrator names, Shape "trianglemesh" with
"point3 P"/"integer indices", Material "diffuse"/"coateddiffuse"/
"conductor", LightSource "point", AreaLightSource "diffuse".
"""

import argparse
import json
import math
import sys

INTEGRATORS = {
    "path",
    "bdpt",
    "ambientocclusion",
    "volpath",
    "simplepath",
    "simplevolpath",
    "lightpath",
    "mlt",
    "sppm",
    "randomwalk",
    "function",
}

# Integrators that read "integer maxdepth", verified against
# Integrator::Create in the pinned checkout. ambientocclusion reads
# only cossample/maxdistance and function reads its own parameters;
# PBRT errors on unused parameters, so maxdepth must not be emitted
# for those two.
MAXDEPTH_INTEGRATORS = INTEGRATORS - {"ambientocclusion", "function"}

TOP_KEYS = {"name", "camera", "materials", "meshes", "lights", "render"}
CAMERA_KEYS = {"position", "lookAt", "up", "fov"}
MATERIAL_KEYS = {"color", "metalness", "roughness"}
MESH_KEYS = {"name", "material", "positions", "indices"}
LIGHT_KEYS = {"type", "position", "color", "scale", "mesh"}
RENDER_KEYS = {"width", "height", "spp", "integrator", "maxdepth"}


class SceneError(Exception):
    pass


def fail(msg):
    raise SceneError(msg)


def check_keys(obj, allowed, where):
    if not isinstance(obj, dict):
        fail(f"{where}: expected an object")
    for key in obj:
        if key not in allowed:
            fail(f"{where}: unknown key {key!r} (allowed: {sorted(allowed)})")


def check_vec3(value, where, lo=None, hi=None):
    if not isinstance(value, list) or len(value) != 3:
        fail(f"{where}: expected [x, y, z]")
    for i, c in enumerate(value):
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            fail(f"{where}[{i}]: expected a number, got {c!r}")
        if not math.isfinite(c):
            fail(f"{where}[{i}]: number must be finite")
        if lo is not None and c < lo:
            fail(f"{where}[{i}]: {c} below minimum {lo}")
        if hi is not None and c > hi:
            fail(f"{where}[{i}]: {c} above maximum {hi}")
    return [float(c) for c in value]


def check_scalar(value, where, lo=None, hi=None, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{where}: expected a number, got {value!r}")
    if not math.isfinite(value):
        fail(f"{where}: number must be finite")
    if integer and int(value) != value:
        fail(f"{where}: expected an integer, got {value!r}")
    if lo is not None and value < lo:
        fail(f"{where}: {value} below minimum {lo}")
    if hi is not None and value > hi:
        fail(f"{where}: {value} above maximum {hi}")
    return int(value) if integer else float(value)


def fmt(values):
    """Format floats with full repr precision, one per token."""
    return " ".join(repr(float(v)) for v in values)


def map_material(name, mat):
    """Schema material -> (pbrt material name, directive lines)."""
    color = check_vec3(mat.get("color"), f"materials.{name}.color", 0.0, 1.0)
    metalness = check_scalar(mat.get("metalness", 0.0),
                             f"materials.{name}.metalness", 0.0, 1.0)
    roughness = check_scalar(mat.get("roughness", 1.0),
                             f"materials.{name}.roughness", 0.0, 1.0)
    if metalness >= 0.5:
        return ("conductor",
                f'Material "conductor" "rgb reflectance" [{fmt(color)}] '
                f'"float roughness" [{roughness!r}]')
    if roughness < 0.5:
        return ("coateddiffuse",
                f'Material "coateddiffuse" "rgb reflectance" [{fmt(color)}] '
                f'"float roughness" [{roughness!r}]')
    return ("diffuse",
            f'Material "diffuse" "rgb reflectance" [{fmt(color)}]')


def validate_camera(cam, where="camera"):
    check_keys(cam, CAMERA_KEYS, where)
    for key in ("position", "lookAt", "up", "fov"):
        if key not in cam:
            fail(f"{where}: missing required key {key!r}")
    pos = check_vec3(cam["position"], f"{where}.position")
    look = check_vec3(cam["lookAt"], f"{where}.lookAt")
    up = check_vec3(cam["up"], f"{where}.up")
    fov = check_scalar(cam["fov"], f"{where}.fov", 0.0, 180.0)
    if fov <= 0.0 or fov >= 180.0:
        fail(f"{where}.fov: {fov} must be strictly between 0 and 180")
    view = [look[i] - pos[i] for i in range(3)]
    if all(v == 0.0 for v in view):
        fail(f"{where}: position and lookAt must differ")
    # up must not be parallel to the view direction.
    cross = [view[1] * up[2] - view[2] * up[1],
             view[2] * up[0] - view[0] * up[2],
             view[0] * up[1] - view[1] * up[0]]
    if all(abs(v) < 1e-12 for v in cross):
        fail(f"{where}: up vector is parallel to the view direction")
    if all(v == 0.0 for v in up):
        fail(f"{where}: up vector must be nonzero")
    return pos, look, up, fov


def convert(scene, out_image, cam_pos=None, cam_look=None):
    if not isinstance(scene, dict):
        fail("scene: top level must be an object")
    check_keys(scene, TOP_KEYS, "scene")
    for key in ("camera", "materials", "meshes"):
        if key not in scene:
            fail(f"scene: missing required key {key!r}")

    name = scene.get("name", "scene")
    if not isinstance(name, str) or not name:
        fail("scene.name: expected a non-empty string")

    pos, look, up, fov = validate_camera(scene["camera"])
    if cam_pos is not None:
        pos = check_vec3(cam_pos, "camera override position")
    if cam_look is not None:
        look = check_vec3(cam_look, "camera override lookAt")
    # Re-check the overridden camera as a whole.
    validate_camera({"position": pos, "lookAt": look, "up": up, "fov": fov},
                    "camera (with overrides)")

    materials = scene["materials"]
    if not isinstance(materials, dict) or not materials:
        fail("materials: expected a non-empty object")
    directives = {}
    for mat_name, mat in materials.items():
        check_keys(mat, MATERIAL_KEYS, f"materials.{mat_name}")
        if "color" not in mat:
            fail(f"materials.{mat_name}: missing required key 'color'")
        directives[mat_name] = map_material(mat_name, mat)[1]

    meshes = scene["meshes"]
    if not isinstance(meshes, list) or not meshes:
        fail("meshes: expected a non-empty list")
    mesh_names = set()
    mesh_blocks = {}
    for i, mesh in enumerate(meshes):
        where = f"meshes[{i}]"
        check_keys(mesh, MESH_KEYS, where)
        for key in ("name", "material", "positions", "indices"):
            if key not in mesh:
                fail(f"{where}: missing required key {key!r}")
        mname = mesh["name"]
        if not isinstance(mname, str) or not mname:
            fail(f"{where}.name: expected a non-empty string")
        if mname in mesh_names:
            fail(f"{where}.name: duplicate mesh name {mname!r}")
        mesh_names.add(mname)
        if mesh["material"] not in directives:
            fail(f"{where}.material: unknown material "
                 f"{mesh['material']!r}")
        positions = mesh["positions"]
        if not isinstance(positions, list) or not positions:
            fail(f"{where}.positions: expected a non-empty list")
        flat = []
        for j, p in enumerate(positions):
            flat.extend(check_vec3(p, f"{where}.positions[{j}]"))
        indices = mesh["indices"]
        if (not isinstance(indices, list) or not indices
                or len(indices) % 3 != 0):
            fail(f"{where}.indices: expected a non-empty list whose "
                 "length is a multiple of 3")
        for j, idx in enumerate(indices):
            if isinstance(idx, bool) or not isinstance(idx, int):
                fail(f"{where}.indices[{j}]: expected an integer, "
                     f"got {idx!r}")
            if idx < 0 or idx >= len(positions):
                fail(f"{where}.indices[{j}]: index {idx} out of range "
                     f"for {len(positions)} positions")
        mesh_blocks[mname] = (mesh["material"], flat, list(indices))

    lights = scene.get("lights", [])
    if not isinstance(lights, list):
        fail("lights: expected a list")
    point_lights = []
    area_lights = {}
    for i, light in enumerate(lights):
        where = f"lights[{i}]"
        check_keys(light, LIGHT_KEYS, where)
        ltype = light.get("type")
        if ltype not in ("point", "area"):
            fail(f"{where}.type: expected 'point' or 'area', got {ltype!r}")
        if "color" not in light:
            fail(f"{where}: missing required key 'color'")
        color = check_vec3(light["color"], f"{where}.color", 0.0, None)
        scale = check_scalar(light.get("scale", 1.0), f"{where}.scale",
                             0.0, None)
        if ltype == "point":
            if "position" not in light:
                fail(f"{where}: point light requires 'position'")
            p = check_vec3(light["position"], f"{where}.position")
            point_lights.append((p, color, scale))
        else:
            if "mesh" not in light:
                fail(f"{where}: area light requires 'mesh'")
            if light["mesh"] not in mesh_names:
                fail(f"{where}.mesh: unknown mesh {light['mesh']!r}")
            if light["mesh"] in area_lights:
                fail(f"{where}.mesh: mesh {light['mesh']!r} already "
                     "has an area light")
            area_lights[light["mesh"]] = (color, scale)

    render = scene.get("render", {})
    check_keys(render, RENDER_KEYS, "render")
    width = check_scalar(render.get("width", 256), "render.width",
                         1, None, integer=True)
    height = check_scalar(render.get("height", 256), "render.height",
                          1, None, integer=True)
    spp = check_scalar(render.get("spp", 16), "render.spp",
                       1, None, integer=True)
    integrator = render.get("integrator", "path")
    if integrator not in INTEGRATORS:
        fail(f"render.integrator: unknown integrator {integrator!r} "
             f"(accepted: {sorted(INTEGRATORS)})")
    maxdepth = check_scalar(render.get("maxdepth", 5), "render.maxdepth",
                            0, None, integer=True)

    lines = []
    lines.append(f"# Generated by scene_to_pbrt.py from scene {name!r}.")
    lines.append("# Do not hand-edit; edit the JSON and regenerate.")
    lines.append(f'Film "rgb" "string filename" ["{out_image}"] '
                 f'"integer xresolution" [{width}] '
                 f'"integer yresolution" [{height}]')
    lines.append(f'Sampler "halton" "integer pixelsamples" [{spp}]')
    if integrator in MAXDEPTH_INTEGRATORS:
        lines.append(f'Integrator "{integrator}" "integer maxdepth" '
                     f"[{maxdepth}]")
    else:
        # ambientocclusion/function reject maxdepth as unused.
        lines.append(f'Integrator "{integrator}"')
    lines.append(f"LookAt {fmt(pos)} {fmt(look)} {fmt(up)}")
    lines.append(f'Camera "perspective" "float fov" [{fov!r}]')
    lines.append("WorldBegin")
    for p, color, scale in point_lights:
        lines.append("AttributeBegin")
        lines.append(f"Translate {fmt(p)}")
        lines.append(f'LightSource "point" "rgb I" [{fmt(color)}] '
                     f'"float scale" [{scale!r}]')
        lines.append("AttributeEnd")
    for mesh in meshes:
        mname = mesh["name"]
        material, flat, indices = mesh_blocks[mname]
        lines.append("AttributeBegin")
        if mname in area_lights:
            color, scale = area_lights[mname]
            lines.append(f'AreaLightSource "diffuse" "rgb L" '
                         f'[{fmt(color)}] "float scale" [{scale!r}]')
        lines.append(directives[material])
        lines.append(f'Shape "trianglemesh" "point3 P" [{fmt(flat)}] '
                     f'"integer indices" [{" ".join(str(i) for i in indices)}]')
        lines.append("AttributeEnd")
    # PBRT-v4 has no WorldEnd directive: the world ends at end of file.
    # (WorldEnd is only swallowed in the formatter's parse mode.)
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert a Ramen-Showtime scene JSON to PBRT-v4.")
    parser.add_argument("scene", help="input scene JSON")
    parser.add_argument("output", help="output .pbrt file")
    parser.add_argument("--output-image", default="out.png",
                        help="image filename baked into the Film directive")
    parser.add_argument("--camera-position", nargs=3, type=float,
                        metavar=("X", "Y", "Z"),
                        help="override the scene camera position")
    parser.add_argument("--camera-lookat", nargs=3, type=float,
                        metavar=("X", "Y", "Z"),
                        help="override the scene camera lookAt")
    args = parser.parse_args(argv)

    try:
        with open(args.scene, "r", encoding="utf-8") as f:
            scene = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"scene_to_pbrt: cannot read scene {args.scene!r}: {e}",
              file=sys.stderr)
        return 2

    try:
        text = convert(scene, args.output_image,
                       args.camera_position, args.camera_lookat)
    except SceneError as e:
        print(f"scene_to_pbrt: invalid scene: {e}", file=sys.stderr)
        return 2

    try:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        print(f"scene_to_pbrt: cannot write {args.output!r}: {e}",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
