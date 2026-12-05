#!/usr/bin/env python3
"""Convert a Ramen-Showtime scene JSON to a PBRT-v4 .pbrt scene file.

Usage:
    scene_to_pbrt.py SCENE.json OUT.pbrt [--output IMAGE]
                                         [--camera-position X Y Z]
                                         [--camera-lookat X Y Z]
                                         [--scene-dir DIR]
                                         [--asset-root DIR ...]

--output bakes the image filename into the Film directive (default:
"out.png"). The camera overrides replace the scene file's camera
position/lookAt for one frame; render-clip.sh uses them per frame.
--scene-dir sets the base directory for relative asset paths (PLY
files, imagemap files); it defaults to the scene file's directory.
--asset-root adds a directory outside the scene directory from which
asset files may be read; it may be repeated.

The converter fails closed: any schema violation, unknown key, bad
type, out-of-range value, out-of-bounds index, missing asset file,
or asset path escaping the allowed roots exits nonzero with a
message naming the offending field. It never emits a partial file
(the output is written only after the whole scene validates).

PBRT-v4 syntax used here was verified against the pinned checkout
(mmp/pbrt-v4 @ 20e41fd8): LookAt/Camera "perspective" (including
"float lensradius"/"float focaldistance" for depth of field; there
is NO "thinlens" camera type in this checkout), Film "rgb", Sampler
"halton", Integrator names, Shape "trianglemesh" with "point3 P"/
"integer indices"/"point2 uv", Shape "plymesh" with "string
filename", Shape "loopsubdiv" with "integer levels"/"point3 P"/
"integer indices" (inline arrays only; no filename form exists),
Material "diffuse"/"coateddiffuse"/"conductor"/"dielectric"/
"subsurface", Texture "float"/"spectrum" (including "mix"/"scale"
kinds with literal-or-reference parameters, and a "ctmScale" uniform
Scale wrap for 3D textures, whose sampling transform is the CTM
active at Texture definition time), LightSource "point",
AreaLightSource "diffuse" ("rgb L" or "string filename" form, with
optional "bool twosided"), MakeNamedMedium "homogeneous", and
MediumInterface. PBRT selects the image writer from the Film
filename extension alone; there is no separate format directive.
"""

import argparse
import json
import math
import os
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

TOP_KEYS = {"name", "camera", "materials", "meshes", "lights", "render",
            "textures", "media", "instances"}
CAMERA_KEYS = {"position", "lookAt", "up", "fov", "type", "lensradius",
               "focaldistance", "medium", "shutteropen", "shutterclose"}
CAMERA_TYPES = {"perspective", "thinlens"}
# Legacy (untyped) material keys. The 3-rule mapping below applies
# only when a material has no "type" key.
MATERIAL_KEYS = {"color", "metalness", "roughness"}
MATERIAL_TYPES = {"diffuse", "coateddiffuse", "conductor", "dielectric",
                  "subsurface"}
TYPED_MATERIAL_KEYS = {
    "diffuse": {"type", "reflectance", "displacement"},
    "coateddiffuse": {"type", "reflectance", "roughness", "uroughness",
                      "vroughness", "thickness", "eta", "albedo", "g",
                      "maxdepth", "nsamples", "displacement",
                      "remaproughness"},
    "conductor": {"type", "reflectance", "eta", "k", "roughness",
                  "uroughness", "vroughness", "displacement",
                  "remaproughness"},
    "dielectric": {"type", "eta", "roughness", "uroughness",
                   "vroughness", "displacement", "remaproughness"},
    "subsurface": {"type", "sigma_a", "sigma_s", "reflectance", "mfp",
                   "scale", "eta", "g", "roughness", "uroughness",
                   "vroughness", "displacement", "remaproughness"},
}
MESH_KINDS = {"trianglemesh", "ply", "loopsubdiv"}
MESH_KEYS_TRIANGLE = {"name", "material", "kind", "positions", "indices",
                      "uv", "medium", "transform", "transformStart", "transformEnd"}
MESH_KEYS_PLY = {"name", "material", "kind", "file", "medium", "transform", "transformStart", "transformEnd"}
MESH_KEYS_LOOP = {"name", "material", "kind", "positions", "indices",
                  "levels", "medium", "transform", "transformStart", "transformEnd"}
LIGHT_KEYS = {"type", "position", "color", "scale", "mesh", "file",
              "twosided"}
RENDER_KEYS = {"width", "height", "spp", "integrator", "maxdepth",
               "format", "film"}
RENDER_FORMATS = {"png", "exr"}
# "rgb" (default) or "gbuffer": PBRT's GBufferFilm, which adds albedo,
# normal, and other auxiliary channels to the EXR; imgtool
# denoise-optix uses albedo + normal as guides. EXR output only.
RENDER_FILMS = {"rgb", "gbuffer"}

# Texture kinds per class, verified against FloatTexture::Create and
# SpectrumTexture::Create in the pinned checkout. fbm/wrinkled/windy
# are float-only; marble is spectrum-only; mix/scale exist in both.
TEXTURE_KINDS = {
    "float": {"constant", "checkerboard", "dots", "fbm", "wrinkled",
              "windy", "imagemap", "mix", "scale"},
    "spectrum": {"constant", "checkerboard", "dots", "marble",
                 "imagemap", "mix", "scale"},
}
MAPPING_KEYS = {"mapping", "uscale", "vscale", "udelta", "vdelta",
                "v1", "v2"}
TEXTURE_KEYS = {
    "constant": {"class", "kind", "value"},
    "checkerboard": {"class", "kind", "dimension", "tex1", "tex2",
                     "ctmScale"}
                    | MAPPING_KEYS,
    "dots": {"class", "kind", "inside", "outside"} | MAPPING_KEYS,
    "fbm": {"class", "kind", "octaves", "roughness", "ctmScale"},
    "wrinkled": {"class", "kind", "octaves", "roughness", "ctmScale"},
    "windy": {"class", "kind", "ctmScale"},
    "marble": {"class", "kind", "octaves", "roughness", "scale",
               "variation", "ctmScale"},
    "imagemap": {"class", "kind", "file", "scale", "invert", "wrap",
                 "filter", "maxanisotropy", "encoding"} | MAPPING_KEYS,
    "mix": {"class", "kind", "tex1", "tex2", "amount"},
    "scale": {"class", "kind", "tex", "scale"},
}
MAPPINGS_2D = {"uv", "spherical", "cylindrical", "planar"}
WRAP_MODES = {"clamp", "repeat", "black", "octahedralsphere"}
FILTER_FUNCTIONS = {"ewa", "EWA", "trilinear", "bilinear", "point"}

MEDIA_KEYS = {"type", "sigma_a", "sigma_s", "g", "scale", "le",
              "lescale"}
MEDIUM_REF_KEYS = {"inside", "outside"}

# Loop subdivision multiplies the triangle count roughly 4x per
# level; cap the schema well below PBRT's unbounded "levels".
MAX_LOOP_LEVELS = 6
MAX_TEXTURE_OCTAVES = 32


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


def check_vec2(value, where):
    if not isinstance(value, list) or len(value) != 2:
        fail(f"{where}: expected [u, v]")
    for i, c in enumerate(value):
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            fail(f"{where}[{i}]: expected a number, got {c!r}")
        if not math.isfinite(c):
            fail(f"{where}[{i}]: number must be finite")
    return [float(c) for c in value]



TRANSFORM_KEYS = {"translate", "rotate", "scale"}
INSTANCE_KEYS = {"name", "mesh", "transform", "transformStart", "transformEnd", "material"}


def parse_transform(tf, where):
    """Validate a transform dict {translate?, rotate?, scale?} -> list of PBRT lines."""
    if not isinstance(tf, dict):
        fail(f"{where}: expected a transform object")
    check_keys(tf, TRANSFORM_KEYS, where)
    out = []
    if "translate" in tf:
        t = check_vec3(tf["translate"], f"{where}.translate")
        out.append(f"Translate {fmt(t)}")
    if "rotate" in tf:
        rot = tf["rotate"]
        # Accept [deg, ax, ay, az] or list of [deg, ax, ay, az]
        if isinstance(rot, list) and len(rot) == 4 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in rot):
            rots = [rot]
        elif isinstance(rot, list) and rot and all(isinstance(r, list) and len(r) == 4 for r in rot):
            rots = rot
        else:
            fail(f"{where}.rotate: expected [deg, ax, ay, az] or list of them")
        for idx, r in enumerate(rots):
            vals = [check_scalar(r[k], f"{where}.rotate[{idx}][{k}]") for k in range(4)]
            if vals[1] == 0.0 and vals[2] == 0.0 and vals[3] == 0.0:
                fail(f"{where}.rotate[{idx}]: rotation axis must be nonzero")
            out.append(f"Rotate {fmt(vals)}")
    if "scale" in tf:
        s = check_vec3(tf["scale"], f"{where}.scale")
        out.append(f"Scale {fmt(s)}")
    return out


def build_transform_lines(obj, where):
    """Build static or ActiveTransform motion-blur lines for a mesh or instance."""
    has_static = "transform" in obj
    has_start = "transformStart" in obj
    has_end = "transformEnd" in obj
    if has_start != has_end:
        fail(f"{where}: transformStart and transformEnd must be provided together")
    if has_static and has_start:
        fail(f"{where}: specify either transform or transformStart/transformEnd, not both")
    if has_static:
        return parse_transform(obj["transform"], f"{where}.transform")
    if has_start:
        s_lines = parse_transform(obj["transformStart"], f"{where}.transformStart")
        e_lines = parse_transform(obj["transformEnd"], f"{where}.transformEnd")
        return ["ActiveTransform StartTime", *s_lines, "ActiveTransform EndTime", *e_lines, "ActiveTransform All"]
    return []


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


def check_bool(value, where):
    if not isinstance(value, bool):
        fail(f"{where}: expected true or false, got {value!r}")
    return value


def check_pbrt_string(value, where):
    """Validate a string that will be emitted inside PBRT quotes."""
    if not isinstance(value, str) or not value:
        fail(f"{where}: expected a non-empty string")
    for c in value:
        if c in ('"', "\\") or ord(c) < 0x20:
            fail(f"{where}: string must not contain quotes, backslashes, "
                 "or control characters")
    return value


def fmt(values):
    """Format floats with full repr precision, one per token."""
    return " ".join(repr(float(v)) for v in values)


def p_float(name, value):
    return f'"float {name}" [{value!r}]'


def p_int(name, value):
    return f'"integer {name}" [{value}]'


def p_rgb(name, rgb):
    return f'"rgb {name}" [{fmt(rgb)}]'


def p_string(name, value):
    return f'"string {name}" ["{value}"]'


def p_bool(name, value):
    return f'"bool {name}" [{"true" if value else "false"}]'


def p_texture(name, texname):
    return f'"texture {name}" ["{texname}"]'


def resolve_asset(value, where, scene_dir, asset_roots):
    """Resolve an asset path to an absolute path inside an allowed root.

    Relative paths resolve against the scene directory. The resolved
    path (symlinks resolved) must stay inside the scene directory or
    one of the explicitly allowed asset roots, and must name an
    existing regular file. Anything else fails closed.
    """
    check_pbrt_string(value, where)
    path = value if os.path.isabs(value) else os.path.join(scene_dir, value)
    real = os.path.realpath(path)
    roots = [os.path.realpath(scene_dir)]
    roots.extend(os.path.realpath(r) for r in asset_roots)
    if not any(real == root or real.startswith(root + os.sep)
               for root in roots):
        fail(f"{where}: path {value!r} escapes the scene directory and "
             "all allowed asset roots")
    if not os.path.isfile(real):
        fail(f"{where}: file not found: {value!r}")
    # PBRT treats backslash as an escape inside quoted strings, so a
    # Windows path (C:\Users\...) must be emitted with forward slashes,
    # which Windows accepts. No-op on POSIX (os.sep is already "/").
    return real.replace(os.sep, "/")


def spectrum_param(value, where, param, textures, albedo):
    """An rgb triple or {"texture": name} for a spectrum parameter.

    Albedo spectra (reflectance, albedo) must be in [0, 1]; unbounded
    spectra (eta, k, sigma_a, sigma_s, mfp) must be non-negative.
    Texture bindings must name a spectrum-class texture. `textures`
    maps names to texture info dicts (see build_textures).
    """
    if isinstance(value, dict):
        check_keys(value, {"texture"}, where)
        if "texture" not in value:
            fail(f"{where}: expected {{\"texture\": <name>}}")
        name = value["texture"]
        if name not in textures:
            fail(f"{where}: unknown texture {name!r}")
        if textures[name]["class"] != "spectrum":
            fail(f"{where}: texture {name!r} is a float texture; "
                 f"parameter {param!r} needs a spectrum texture")
        return p_texture(param, name)
    hi = 1.0 if albedo else None
    rgb = check_vec3(value, where, 0.0, hi)
    return p_rgb(param, rgb)


# Whether a texture can return negative values is tracked per texture
# in its info dict ("signed", computed by build_textures): fbm returns
# a signed sum of gradient noise and windy multiplies a signed fbm
# value, so either can return negative values, and mix/scale inherit
# signedness from their inputs. (Wrinkled returns turbulence, a sum
# of absolute values, and is non-negative.)


def float_param(value, where, param, textures, lo=None, hi=None,
                nonnegative=False):
    """A number or {"texture": name} for a float parameter.

    When nonnegative is set (roughness, thickness), the binding is
    additionally guarded: PBRT does not clamp texture-driven
    roughness (it takes sqrt(roughness) directly), so a negative
    value produces NaN and aborts the render on a CHECK. Signed-noise
    textures and provably-negative literal textures are rejected
    here; imagemaps cannot be range-checked without reading pixels,
    so they are allowed and the [0, 1] requirement is documented.
    """
    if isinstance(value, dict):
        check_keys(value, {"texture"}, where)
        if "texture" not in value:
            fail(f"{where}: expected {{\"texture\": <name>}}")
        name = value["texture"]
        if name not in textures:
            fail(f"{where}: unknown texture {name!r}")
        info = textures[name]
        if info["class"] != "float":
            fail(f"{where}: texture {name!r} is a spectrum texture; "
                 f"parameter {param!r} needs a float texture")
        if nonnegative:
            if info["signed"]:
                fail(f"{where}: texture {name!r} (kind "
                     f"{info['kind']!r}) can return negative values and "
                     f"must not drive parameter {param!r}; PBRT does "
                     "not clamp it and a negative value aborts the "
                     "render")
            if info["min"] is not None and info["min"] < 0.0:
                fail(f"{where}: texture {name!r} can return negative "
                     f"values (minimum {info['min']}) and must not "
                     f"drive parameter {param!r}")
        return p_texture(param, name)
    return p_float(param, check_scalar(value, where, lo, hi))


def roughness_params(mat, where, textures):
    """roughness XOR (uroughness, vroughness), as PBRT fragments."""
    frags = []
    has_plain = "roughness" in mat
    has_u = "uroughness" in mat
    has_v = "vroughness" in mat
    if has_plain and (has_u or has_v):
        fail(f"{where}: 'roughness' must not be combined with "
             "'uroughness'/'vroughness'; give one or the other")
    if has_plain:
        frags.append(float_param(mat["roughness"], f"{where}.roughness",
                                 "roughness", textures, 0.0, 1.0,
                                 nonnegative=True))
    if has_u:
        frags.append(float_param(mat["uroughness"], f"{where}.uroughness",
                                 "uroughness", textures, 0.0, 1.0,
                                 nonnegative=True))
    if has_v:
        frags.append(float_param(mat["vroughness"], f"{where}.vroughness",
                                 "vroughness", textures, 0.0, 1.0,
                                 nonnegative=True))
    return frags


def eta_scalar_param(value, where):
    """eta for dielectric/coateddiffuse: a positive number (float eta)
    or a positive rgb triple (rgb eta). PBRT does not texture-drive
    this eta, so no {"texture": ...} form exists."""
    if isinstance(value, list):
        rgb = check_vec3(value, where, 0.0, None)
        if any(c <= 0.0 for c in rgb):
            fail(f"{where}: eta components must be greater than 0")
        return p_rgb("eta", rgb)
    eta = check_scalar(value, where, 0.0, None)
    if eta <= 0.0:
        fail(f"{where}: eta must be greater than 0")
    return p_float("eta", eta)


def map_material(name, mat):
    """Legacy schema material -> (pbrt material name, directive line).

    Applies ONLY when the material has no "type" key. The 3-rule
    mapping and its boundary values are contractual and unchanged.
    """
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


def map_typed_material(name, mat, textures):
    """Typed schema material -> directive line. No silent fallback:
    an unknown type, a missing required parameter, or a combination
    PBRT would silently degrade (e.g. conductor reflectance + eta)
    is an error."""
    where = f"materials.{name}"
    mtype = mat["type"]
    check_keys(mat, TYPED_MATERIAL_KEYS[mtype], where)
    frags = []

    def displacement_and_remap():
        out = []
        if "displacement" in mat:
            out.append(float_param(mat["displacement"],
                                   f"{where}.displacement",
                                   "displacement", textures))
        if "remaproughness" in mat:
            out.append(p_bool(
                "remaproughness",
                check_bool(mat["remaproughness"],
                           f"{where}.remaproughness")))
        return out

    if mtype == "diffuse":
        if "reflectance" not in mat:
            fail(f"{where}: missing required key 'reflectance'")
        frags.append(spectrum_param(mat["reflectance"],
                                    f"{where}.reflectance",
                                    "reflectance", textures, True))
        if "displacement" in mat:
            frags.append(float_param(mat["displacement"],
                                     f"{where}.displacement",
                                     "displacement", textures))
    elif mtype == "coateddiffuse":
        if "reflectance" not in mat:
            fail(f"{where}: missing required key 'reflectance'")
        frags.append(spectrum_param(mat["reflectance"],
                                    f"{where}.reflectance",
                                    "reflectance", textures, True))
        frags.extend(roughness_params(mat, where, textures))
        if "thickness" in mat:
            frags.append(float_param(mat["thickness"],
                                     f"{where}.thickness",
                                     "thickness", textures, 0.0, None,
                                     nonnegative=True))
        if "eta" in mat:
            frags.append(eta_scalar_param(mat["eta"], f"{where}.eta"))
        if "albedo" in mat:
            frags.append(spectrum_param(mat["albedo"], f"{where}.albedo",
                                        "albedo", textures, True))
        if "g" in mat:
            frags.append(p_float(
                "g", check_scalar(mat["g"], f"{where}.g", -1.0, 1.0)))
        if "maxdepth" in mat:
            frags.append(p_int(
                "maxdepth",
                check_scalar(mat["maxdepth"], f"{where}.maxdepth",
                             0, None, integer=True)))
        if "nsamples" in mat:
            frags.append(p_int(
                "nsamples",
                check_scalar(mat["nsamples"], f"{where}.nsamples",
                             1, None, integer=True)))
        frags.extend(displacement_and_remap())
    elif mtype == "conductor":
        has_refl = "reflectance" in mat
        has_eta = "eta" in mat
        has_k = "k" in mat
        if has_refl and (has_eta or has_k):
            fail(f"{where}: 'reflectance' must not be combined with "
                 "'eta'/'k'; PBRT rejects both forms at once")
        if has_eta != has_k:
            fail(f"{where}: 'eta' and 'k' must be given together")
        if not has_refl and not has_eta:
            fail(f"{where}: conductor requires 'reflectance' or "
                 "'eta' and 'k'")
        if has_refl:
            frags.append(spectrum_param(mat["reflectance"],
                                        f"{where}.reflectance",
                                        "reflectance", textures, True))
        else:
            frags.append(spectrum_param(mat["eta"], f"{where}.eta",
                                        "eta", textures, False))
            frags.append(spectrum_param(mat["k"], f"{where}.k",
                                        "k", textures, False))
        frags.extend(roughness_params(mat, where, textures))
        frags.extend(displacement_and_remap())
    elif mtype == "dielectric":
        if "eta" in mat:
            frags.append(eta_scalar_param(mat["eta"], f"{where}.eta"))
        frags.extend(roughness_params(mat, where, textures))
        frags.extend(displacement_and_remap())
    elif mtype == "subsurface":
        has_a = "sigma_a" in mat
        has_s = "sigma_s" in mat
        has_refl = "reflectance" in mat
        if has_a != has_s:
            fail(f"{where}: 'sigma_a' and 'sigma_s' must be given "
                 "together")
        if (has_a or has_s) and has_refl:
            fail(f"{where}: 'sigma_a'/'sigma_s' must not be combined "
                 "with 'reflectance'; PBRT would ignore the latter")
        if has_a:
            frags.append(spectrum_param(mat["sigma_a"],
                                        f"{where}.sigma_a",
                                        "sigma_a", textures, False))
            frags.append(spectrum_param(mat["sigma_s"],
                                        f"{where}.sigma_s",
                                        "sigma_s", textures, False))
        elif has_refl:
            frags.append(spectrum_param(mat["reflectance"],
                                        f"{where}.reflectance",
                                        "reflectance", textures, True))
            if "mfp" in mat:
                frags.append(spectrum_param(mat["mfp"], f"{where}.mfp",
                                            "mfp", textures, False))
        # Neither form: PBRT's built-in default coefficients apply.
        if "scale" in mat:
            frags.append(p_float(
                "scale",
                check_scalar(mat["scale"], f"{where}.scale", 0.0, None)))
        if "eta" in mat:
            eta = check_scalar(mat["eta"], f"{where}.eta", 0.0, None)
            if eta <= 0.0:
                fail(f"{where}.eta: eta must be greater than 0")
            frags.append(p_float("eta", eta))
        if "g" in mat:
            frags.append(p_float(
                "g", check_scalar(mat["g"], f"{where}.g", -1.0, 1.0)))
        frags.extend(roughness_params(mat, where, textures))
        frags.extend(displacement_and_remap())
    return f'Material "{mtype}"' + (" " + " ".join(frags) if frags else "")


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
    ctype = cam.get("type", "perspective")
    if ctype not in CAMERA_TYPES:
        fail(f"{where}.type: expected 'perspective' or 'thinlens', "
             f"got {ctype!r}")
    lensradius = None
    focaldistance = None
    if "lensradius" in cam:
        lensradius = check_scalar(cam["lensradius"],
                                  f"{where}.lensradius", 0.0, None)
    if "focaldistance" in cam:
        focaldistance = check_scalar(cam["focaldistance"],
                                     f"{where}.focaldistance", 0.0, None)
        if focaldistance <= 0.0:
            fail(f"{where}.focaldistance: {focaldistance} must be "
                 "greater than 0")
    if ctype == "thinlens" and (lensradius is None
                                or focaldistance is None):
        fail(f"{where}: type 'thinlens' requires 'lensradius' and "
             "'focaldistance'")
    medium = cam.get("medium")
    if medium is not None:
        check_pbrt_string(medium, f"{where}.medium")
    shutteropen = None
    shutterclose = None
    if "shutteropen" in cam:
        shutteropen = check_scalar(cam["shutteropen"], f"{where}.shutteropen", 0.0, None)
    if "shutterclose" in cam:
        shutterclose = check_scalar(cam["shutterclose"], f"{where}.shutterclose", 0.0, None)
    if shutteropen is not None and shutterclose is not None and shutterclose < shutteropen:
        fail(f"{where}: shutterclose ({shutterclose}) must be >= shutteropen ({shutteropen})")
    return {"position": pos, "lookAt": look, "up": up, "fov": fov,
            "type": ctype, "lensradius": lensradius,
            "focaldistance": focaldistance, "medium": medium,
            "shutteropen": shutteropen, "shutterclose": shutterclose}


def mapping_fragments(tex, where, is_2d):
    """2D mapping parameters for checkerboard/dots/imagemap.

    PBRT errors on unused parameters, so mapping keys are rejected
    wherever the mapping in use does not read them: no mapping keys
    on 3D checkerboards, none at all for spherical/cylindrical
    mappings, no v1/v2 for uv, no uscale/vscale for planar.
    """
    frags = []
    present = MAPPING_KEYS & set(tex)
    if not is_2d and present:
        fail(f"{where}: mapping parameters {sorted(present)} do not "
             "apply to a 3D texture")
    mapping = tex.get("mapping")
    if mapping is not None and mapping not in MAPPINGS_2D:
        fail(f"{where}.mapping: expected one of {sorted(MAPPINGS_2D)}, "
             f"got {mapping!r}")
    if not is_2d:
        return frags
    eff = mapping if mapping is not None else "uv"
    if eff in ("spherical", "cylindrical"):
        bad = present - {"mapping"}
        if bad:
            fail(f"{where}: mapping parameters {sorted(bad)} do not "
                 f"apply to mapping {eff!r}")
    if eff == "uv" and ({"v1", "v2"} & present):
        fail(f"{where}: 'v1'/'v2' apply only to mapping 'planar'")
    if eff == "planar" and ({"uscale", "vscale"} & present):
        fail(f"{where}: 'uscale'/'vscale' do not apply to mapping "
             "'planar'")
    if mapping is not None:
        frags.append(p_string("mapping", mapping))
    for key in ("uscale", "vscale", "udelta", "vdelta"):
        if key in tex:
            frags.append(p_float(
                key, check_scalar(tex[key], f"{where}.{key}")))
    for key in ("v1", "v2"):
        if key in tex:
            frags.append(f'"vector3 {key}" '
                         f"[{fmt(check_vec3(tex[key], f'{where}.{key}'))}]")
    return frags


def check_encoding(value, where):
    if value in ("linear", "sRGB"):
        return value
    if isinstance(value, str):
        parts = value.split()
        if len(parts) == 2 and parts[0] == "gamma":
            try:
                gamma = float(parts[1])
            except ValueError:
                gamma = 0.0
            if math.isfinite(gamma) and gamma > 0.0:
                return value
    fail(f"{where}: expected 'linear', 'sRGB', or 'gamma <value>' "
         f"with a positive value, got {value!r}")


def nested_texture_param(value, where, param, want_class, info, done,
                         current):
    """A literal or {"texture": name} for a mix/scale parameter.

    Returns (fragment, signed, literal): the PBRT parameter fragment,
    whether the value can be negative, and the literal value (a number
    for float parameters, an rgb list for spectrum parameters) or None
    when the value is a texture reference. A reference must name a
    texture defined earlier in the textures block, of the required
    class: PBRT resolves a texture reference when the referencing
    texture is created, so a forward reference (or a self-reference,
    or any cycle) names a texture that does not exist yet and is an
    error.
    """
    if isinstance(value, dict):
        check_keys(value, {"texture"}, where)
        if "texture" not in value:
            fail(f"{where}: expected {{\"texture\": <name>}}")
        ref = value["texture"]
        if ref == current or ref not in done:
            fail(f"{where}: texture {ref!r} is not defined above this "
                 "texture; a mix/scale parameter must name a texture "
                 "defined earlier in the textures block")
        refinfo = info[ref]
        if refinfo["class"] != want_class:
            fail(f"{where}: texture {ref!r} is a {refinfo['class']} "
                 f"texture; parameter {param!r} needs a {want_class} "
                 "texture")
        return p_texture(param, ref), refinfo["signed"], None
    if want_class == "float":
        v = check_scalar(value, where)
        return p_float(param, v), v < 0.0, v
    rgb = check_vec3(value, where, 0.0, None)
    return p_rgb(param, rgb), False, rgb


def build_textures(textures_obj, scene_dir, asset_roots):
    """Validate the textures block -> (texture info, directive lines).

    Texture info maps each name to {"class", "kind", "min", "signed"}:
    "min" is the provable minimum output value for float textures
    whose output range follows from literal parameters (constant,
    checkerboard, dots), 0.0 for wrinkled (turbulence is a sum of
    absolute values), and None where the range is unknown or signed
    (imagemap, fbm, windy, mix/scale over textures); "signed" is True
    when the texture can return a negative value, computed
    transitively through mix/scale inputs. Material bindings use
    both to guard parameters PBRT does not clamp; see float_param.
    """
    if not isinstance(textures_obj, dict):
        fail("textures: expected an object")
    info = {}
    done = set()
    lines = []
    for name, tex in textures_obj.items():
        where = f"textures.{name}"
        check_pbrt_string(name, f"textures: texture name {name!r}")
        if not isinstance(tex, dict):
            fail(f"{where}: expected an object")
        for key in ("class", "kind"):
            if key not in tex:
                fail(f"{where}: missing required key {key!r}")
        tclass = tex["class"]
        kind = tex["kind"]
        if tclass not in ("float", "spectrum"):
            fail(f"{where}.class: expected 'float' or 'spectrum', "
                 f"got {tclass!r}")
        if kind not in TEXTURE_KINDS["float"] | TEXTURE_KINDS["spectrum"]:
            fail(f"{where}.kind: unknown texture kind {kind!r}")
        if kind not in TEXTURE_KINDS[tclass]:
            fail(f"{where}.kind: texture kind {kind!r} is not available "
                 f"as a {tclass} texture (available: "
                 f"{sorted(TEXTURE_KINDS[tclass])})")
        check_keys(tex, TEXTURE_KEYS[kind], where)
        entry = {"class": tclass, "kind": kind, "min": None,
                 "signed": False}
        info[name] = entry
        frags = []
        is_3d = False
        if kind == "constant":
            if "value" in tex:
                if tclass == "float":
                    value = check_scalar(tex["value"], f"{where}.value")
                    entry["min"] = value
                    entry["signed"] = value < 0.0
                    frags.append(p_float("value", value))
                else:
                    frags.append(p_rgb(
                        "value",
                        check_vec3(tex["value"], f"{where}.value",
                                   0.0, None)))
            elif tclass == "float":
                entry["min"] = 1.0
        elif kind == "checkerboard":
            dimension = 2
            if "dimension" in tex:
                dimension = check_scalar(tex["dimension"],
                                         f"{where}.dimension",
                                         integer=True)
                if dimension not in (2, 3):
                    fail(f"{where}.dimension: expected 2 or 3, got "
                         f"{dimension}")
                frags.append(p_int("dimension", dimension))
            if dimension == 3:
                is_3d = True
            if tclass == "float":
                tex1 = 1.0
                tex2 = 0.0
                if "tex1" in tex:
                    tex1 = check_scalar(tex["tex1"], f"{where}.tex1")
                if "tex2" in tex:
                    tex2 = check_scalar(tex["tex2"], f"{where}.tex2")
                entry["min"] = min(tex1, tex2)
                entry["signed"] = min(tex1, tex2) < 0.0
                if "tex1" in tex:
                    frags.append(p_float("tex1", tex1))
                if "tex2" in tex:
                    frags.append(p_float("tex2", tex2))
            else:
                for key in ("tex1", "tex2"):
                    if key in tex:
                        frags.append(p_rgb(
                            key,
                            check_vec3(tex[key], f"{where}.{key}",
                                       0.0, None)))
            frags.extend(mapping_fragments(tex, where, dimension == 2))
        elif kind == "dots":
            if tclass == "float":
                inside = 1.0
                outside = 0.0
                if "inside" in tex:
                    inside = check_scalar(tex["inside"],
                                          f"{where}.inside")
                if "outside" in tex:
                    outside = check_scalar(tex["outside"],
                                           f"{where}.outside")
                entry["min"] = min(inside, outside)
                entry["signed"] = min(inside, outside) < 0.0
                if "inside" in tex:
                    frags.append(p_float("inside", inside))
                if "outside" in tex:
                    frags.append(p_float("outside", outside))
            else:
                for key in ("inside", "outside"):
                    if key in tex:
                        frags.append(p_rgb(
                            key,
                            check_vec3(tex[key], f"{where}.{key}",
                                       0.0, None)))
            frags.extend(mapping_fragments(tex, where, True))
        elif kind in ("fbm", "wrinkled"):
            is_3d = True
            entry["signed"] = kind == "fbm"
            if kind == "wrinkled":
                entry["min"] = 0.0
            if "octaves" in tex:
                frags.append(p_int(
                    "octaves",
                    check_scalar(tex["octaves"], f"{where}.octaves",
                                 1, MAX_TEXTURE_OCTAVES, integer=True)))
            if "roughness" in tex:
                frags.append(p_float(
                    "roughness",
                    check_scalar(tex["roughness"], f"{where}.roughness",
                                 0.0, 1.0)))
        elif kind == "windy":
            is_3d = True
            entry["signed"] = True
        elif kind == "marble":
            is_3d = True
            if "octaves" in tex:
                frags.append(p_int(
                    "octaves",
                    check_scalar(tex["octaves"], f"{where}.octaves",
                                 1, MAX_TEXTURE_OCTAVES, integer=True)))
            if "roughness" in tex:
                frags.append(p_float(
                    "roughness",
                    check_scalar(tex["roughness"], f"{where}.roughness",
                                 0.0, 1.0)))
            if "scale" in tex:
                frags.append(p_float(
                    "scale",
                    check_scalar(tex["scale"], f"{where}.scale",
                                 0.0, None)))
            if "variation" in tex:
                frags.append(p_float(
                    "variation",
                    check_scalar(tex["variation"], f"{where}.variation",
                                 0.0, None)))
        elif kind == "mix":
            for key in ("tex1", "tex2", "amount"):
                if key not in tex:
                    fail(f"{where}: missing required key {key!r}")
            f1, s1, lit1 = nested_texture_param(
                tex["tex1"], f"{where}.tex1", "tex1", tclass, info,
                done, name)
            f2, s2, lit2 = nested_texture_param(
                tex["tex2"], f"{where}.tex2", "tex2", tclass, info,
                done, name)
            fa, sa, lita = nested_texture_param(
                tex["amount"], f"{where}.amount", "amount", "float",
                info, done, name)
            frags.extend([f1, f2, fa])
            # The mix output is lerp(tex1, tex2, amount). It can go
            # negative when an endpoint can, when the amount can, or
            # when the amount extrapolates (a texture amount has an
            # unknown range, so it is treated as extrapolating).
            entry["signed"] = (s1 or s2 or sa or lita is None
                               or lita < 0.0 or lita > 1.0)
            if (tclass == "float" and lit1 is not None
                    and lit2 is not None and lita is not None):
                entry["min"] = lit1 + lita * (lit2 - lit1)
                entry["signed"] = entry["min"] < 0.0
        elif kind == "scale":
            for key in ("tex", "scale"):
                if key not in tex:
                    fail(f"{where}: missing required key {key!r}")
            ftex, stex, littex = nested_texture_param(
                tex["tex"], f"{where}.tex", "tex", tclass, info,
                done, name)
            fs, ss, lits = nested_texture_param(
                tex["scale"], f"{where}.scale", "scale", "float",
                info, done, name)
            frags.extend([ftex, fs])
            entry["signed"] = stex or ss
            if (tclass == "float" and littex is not None
                    and lits is not None):
                entry["min"] = littex * lits
                entry["signed"] = entry["min"] < 0.0
        elif kind == "imagemap":
            if "file" not in tex:
                fail(f"{where}: missing required key 'file'")
            abspath = resolve_asset(tex["file"], f"{where}.file",
                                    scene_dir, asset_roots)
            frags.append(p_string("filename", abspath))
            if "scale" in tex:
                frags.append(p_float(
                    "scale",
                    check_scalar(tex["scale"], f"{where}.scale")))
            if "invert" in tex:
                frags.append(p_bool(
                    "invert",
                    check_bool(tex["invert"], f"{where}.invert")))
            if "wrap" in tex:
                if tex["wrap"] not in WRAP_MODES:
                    fail(f"{where}.wrap: expected one of "
                         f"{sorted(WRAP_MODES)}, got {tex['wrap']!r}")
                frags.append(p_string("wrap", tex["wrap"]))
            if "filter" in tex:
                if tex["filter"] not in FILTER_FUNCTIONS:
                    fail(f"{where}.filter: expected one of "
                         f"{sorted(FILTER_FUNCTIONS)}, got "
                         f"{tex['filter']!r}")
                frags.append(p_string("filter", tex["filter"]))
            if "maxanisotropy" in tex:
                frags.append(p_float(
                    "maxanisotropy",
                    check_scalar(tex["maxanisotropy"],
                                 f"{where}.maxanisotropy", 0.0, None)))
            if "encoding" in tex:
                frags.append(p_string(
                    "encoding",
                    check_encoding(tex["encoding"], f"{where}.encoding")))
            frags.extend(mapping_fragments(tex, where, True))
        ctm_scale = None
        if "ctmScale" in tex:
            if not is_3d:
                fail(f"{where}: 'ctmScale' applies only to 3D textures "
                     "(fbm, wrinkled, windy, marble, dimension-3 "
                     "checkerboard); it has no effect on this texture")
            ctm_scale = check_scalar(tex["ctmScale"],
                                     f"{where}.ctmScale", 0.0, None)
            if ctm_scale <= 0.0:
                fail(f"{where}.ctmScale: {ctm_scale} must be greater "
                     "than 0")
        line = f'Texture "{name}" "{tclass}" "{kind}"'
        if frags:
            line += " " + " ".join(frags)
        if ctm_scale is not None:
            # 3D textures sample through the transform active at
            # Texture definition time (PointTransformMapping over the
            # inverse CTM), so the definition is wrapped in a Scale
            # that sets the noise frequency. The Texture entity and
            # its transform are stored on the scene builder and
            # survive the AttributeEnd; the Scale affects nothing
            # else.
            lines.append("AttributeBegin")
            lines.append(f"Scale {fmt([ctm_scale] * 3)}")
            lines.append(line)
            lines.append("AttributeEnd")
        else:
            lines.append(line)
        done.add(name)
    return info, lines


def build_media(media_obj):
    """Validate the media block -> (names, directive lines)."""
    if not isinstance(media_obj, dict):
        fail("media: expected an object")
    names = set()
    lines = []
    for name, med in media_obj.items():
        where = f"media.{name}"
        check_pbrt_string(name, f"media: medium name {name!r}")
        check_keys(med, MEDIA_KEYS, where)
        if med.get("type") != "homogeneous":
            fail(f"{where}.type: expected 'homogeneous', got "
                 f"{med.get('type')!r}")
        names.add(name)
        frags = [p_string("type", "homogeneous")]
        for key in ("sigma_a", "sigma_s"):
            if key in med:
                frags.append(p_rgb(
                    key,
                    check_vec3(med[key], f"{where}.{key}", 0.0, None)))
        if "g" in med:
            frags.append(p_float(
                "g", check_scalar(med["g"], f"{where}.g", -1.0, 1.0)))
        if "scale" in med:
            frags.append(p_float(
                "scale",
                check_scalar(med["scale"], f"{where}.scale", 0.0, None)))
        if "le" in med:
            frags.append(p_rgb(
                "Le", check_vec3(med["le"], f"{where}.le", 0.0, None)))
        if "lescale" in med:
            frags.append(p_float(
                "Lescale",
                check_scalar(med["lescale"], f"{where}.lescale",
                             0.0, None)))
        lines.append(f'MakeNamedMedium "{name}" ' + " ".join(frags))
    return names, lines


def parse_medium_ref(value, where, media_names):
    """A mesh medium assignment -> (inside, outside) medium names.

    A string names the inside medium (outside is vacuum). An object
    names inside/outside individually; "" or null means no medium on
    that side. At least one side must name a medium.
    """
    if isinstance(value, str):
        check_pbrt_string(value, where)
        if value not in media_names:
            fail(f"{where}: unknown medium {value!r}")
        return (value, "")
    check_keys(value, MEDIUM_REF_KEYS, where)
    sides = []
    for key in ("inside", "outside"):
        side = value.get(key)
        if side is None or side == "":
            sides.append("")
        else:
            check_pbrt_string(side, f"{where}.{key}")
            if side not in media_names:
                fail(f"{where}.{key}: unknown medium {side!r}")
            sides.append(side)
    if sides == ["", ""]:
        fail(f"{where}: at least one side must name a medium")
    return (sides[0], sides[1])


def convert(scene, out_image, cam_pos=None, cam_look=None,
            scene_dir=".", asset_roots=()):
    if not isinstance(scene, dict):
        fail("scene: top level must be an object")
    if os.sep != "/":
        # Windows: PBRT reads backslash as an escape in quoted strings.
        out_image = out_image.replace(os.sep, "/")
    check_keys(scene, TOP_KEYS, "scene")
    for key in ("camera", "materials", "meshes"):
        if key not in scene:
            fail(f"scene: missing required key {key!r}")

    name = scene.get("name", "scene")
    if not isinstance(name, str) or not name:
        fail("scene.name: expected a non-empty string")

    cam = validate_camera(scene["camera"])
    if cam_pos is not None:
        cam["position"] = check_vec3(cam_pos, "camera override position")
    if cam_look is not None:
        cam["lookAt"] = check_vec3(cam_look, "camera override lookAt")
    # Re-check the overridden camera as a whole, preserving the
    # scene's type/lens/medium settings.
    recheck = {"position": cam["position"], "lookAt": cam["lookAt"],
               "up": cam["up"], "fov": cam["fov"], "type": cam["type"]}
    if cam["lensradius"] is not None:
        recheck["lensradius"] = cam["lensradius"]
    if cam["focaldistance"] is not None:
        recheck["focaldistance"] = cam["focaldistance"]
    if cam["medium"] is not None:
        recheck["medium"] = cam["medium"]
    if cam["shutteropen"] is not None:
        recheck["shutteropen"] = cam["shutteropen"]
    if cam["shutterclose"] is not None:
        recheck["shutterclose"] = cam["shutterclose"]
    cam = validate_camera(recheck, "camera (with overrides)")

    scene_dir = os.path.abspath(scene_dir)
    texture_info, texture_lines = build_textures(
        scene.get("textures", {}), scene_dir, asset_roots)
    media_names, media_lines = build_media(scene.get("media", {}))
    if cam["medium"] is not None and cam["medium"] not in media_names:
        fail(f"camera.medium: unknown medium {cam['medium']!r}")

    materials = scene["materials"]
    if not isinstance(materials, dict) or not materials:
        fail("materials: expected a non-empty object")
    directives = {}
    for mat_name, mat in materials.items():
        if not isinstance(mat, dict):
            fail(f"materials.{mat_name}: expected an object")
        if "type" in mat:
            mtype = mat["type"]
            if mtype not in MATERIAL_TYPES:
                fail(f"materials.{mat_name}.type: unknown material type "
                     f"{mtype!r} (accepted: {sorted(MATERIAL_TYPES)})")
            directives[mat_name] = map_typed_material(
                mat_name, mat, texture_info)
        else:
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
        if not isinstance(mesh, dict):
            fail(f"{where}: expected an object")
        kind = mesh.get("kind", "trianglemesh")
        if kind not in MESH_KINDS:
            fail(f"{where}.kind: expected one of {sorted(MESH_KINDS)}, "
                 f"got {kind!r}")
        if kind == "trianglemesh":
            check_keys(mesh, MESH_KEYS_TRIANGLE, where)
            required = ("name", "material", "positions", "indices")
        elif kind == "ply":
            check_keys(mesh, MESH_KEYS_PLY, where)
            required = ("name", "material", "file")
        else:
            check_keys(mesh, MESH_KEYS_LOOP, where)
            required = ("name", "material", "positions", "indices")
        for key in required:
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
        medium = None
        if "medium" in mesh:
            medium = parse_medium_ref(mesh["medium"], f"{where}.medium",
                                      media_names)
        if kind == "ply":
            abspath = resolve_asset(mesh["file"], f"{where}.file",
                                    scene_dir, asset_roots)
            shape = f'Shape "plymesh" "string filename" ["{abspath}"]'
        else:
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
            if kind == "trianglemesh":
                uv_frag = ""
                if "uv" in mesh:
                    uv = mesh["uv"]
                    if not isinstance(uv, list) or len(uv) != len(positions):
                        fail(f"{where}.uv: expected one [u, v] pair per "
                             f"position ({len(positions)})")
                    flat_uv = []
                    for j, pair in enumerate(uv):
                        flat_uv.extend(check_vec2(pair,
                                                  f"{where}.uv[{j}]"))
                    uv_frag = f' "point2 uv" [{fmt(flat_uv)}]'
                shape = (f'Shape "trianglemesh" "point3 P" [{fmt(flat)}]'
                         f"{uv_frag} "
                         f'"integer indices" '
                         f"[{' '.join(str(i) for i in indices)}]")
            else:
                levels = 3
                if "levels" in mesh:
                    levels = check_scalar(mesh["levels"],
                                          f"{where}.levels",
                                          0, MAX_LOOP_LEVELS, integer=True)
                shape = (f'Shape "loopsubdiv" "integer levels" [{levels}] '
                         f'"point3 P" [{fmt(flat)}] "integer indices" '
                         f"[{' '.join(str(i) for i in indices)}]")
        tf_lines = build_transform_lines(mesh, where)
        mesh_blocks[mname] = (mesh["material"], shape, medium, tf_lines)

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
        if ltype == "point":
            if "file" in light or "twosided" in light:
                fail(f"{where}: 'file'/'twosided' apply only to area "
                     "lights")
            if "color" not in light:
                fail(f"{where}: missing required key 'color'")
            color = check_vec3(light["color"], f"{where}.color",
                               0.0, None)
            scale = check_scalar(light.get("scale", 1.0),
                                 f"{where}.scale", 0.0, None)
            if "position" not in light:
                fail(f"{where}: point light requires 'position'")
            p = check_vec3(light["position"], f"{where}.position")
            point_lights.append((p, color, scale))
        else:
            # An area light takes exactly one emission form: a uniform
            # "color" ("rgb L") or an image "file" ("string filename",
            # sampled by the hit UV with a v-flip). PBRT rejects both
            # at once, so the converter does too. "twosided" (default
            # false) makes the light emit from the back side as well;
            # it is required for flat plates seen from both sides.
            has_color = "color" in light
            has_file = "file" in light
            if has_color == has_file:
                fail(f"{where}: area light requires exactly one of "
                     "'color' or 'file'")
            if has_color:
                color = check_vec3(light["color"], f"{where}.color",
                                   0.0, None)
                filename = None
            else:
                color = None
                filename = resolve_asset(light["file"], f"{where}.file",
                                         scene_dir, asset_roots)
            scale = check_scalar(light.get("scale", 1.0),
                                 f"{where}.scale", 0.0, None)
            twosided = False
            if "twosided" in light:
                twosided = check_bool(light["twosided"],
                                      f"{where}.twosided")
            if "mesh" not in light:
                fail(f"{where}: area light requires 'mesh'")
            if light["mesh"] not in mesh_names:
                fail(f"{where}.mesh: unknown mesh {light['mesh']!r}")
            if light["mesh"] in area_lights:
                fail(f"{where}.mesh: mesh {light['mesh']!r} already "
                     "has an area light")
            area_lights[light["mesh"]] = (color, filename, scale,
                                          twosided)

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
    fmt_opt = render.get("format")
    if fmt_opt is not None:
        if fmt_opt not in RENDER_FORMATS:
            fail(f"render.format: expected 'png' or 'exr', got "
                 f"{fmt_opt!r}")
        # PBRT picks the image writer from the filename extension
        # alone, so an explicit format must agree with the output
        # filename; otherwise the file would silently be the other
        # format. With no format key, the extension decides, as
        # before.
        ext = os.path.splitext(out_image)[1].lower()
        if ext != "." + fmt_opt:
            fail(f"render.format is {fmt_opt!r} but the output image "
                 f"{out_image!r} does not end in '.{fmt_opt}'")
    film = render.get("film", "rgb")
    if film not in RENDER_FILMS:
        fail(f"render.film: expected 'rgb' or 'gbuffer', got {film!r}")
    if film == "gbuffer" and os.path.splitext(out_image)[1].lower() != ".exr":
        fail(f"render.film 'gbuffer' writes EXR only, but the output image "
             f"{out_image!r} does not end in '.exr'")

    pos, look, up, fov = (cam["position"], cam["lookAt"], cam["up"],
                          cam["fov"])
    lines = []
    lines.append(f"# Generated by scene_to_pbrt.py from scene {name!r}.")
    lines.append("# Do not hand-edit; edit the JSON and regenerate.")
    lines.append(f'Film "{film}" "string filename" ["{out_image}"] '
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
    if cam["medium"] is not None:
        # The camera sits in this medium: PBRT takes the camera
        # medium from the outside medium in effect at the Camera
        # directive.
        lines.append(f'MediumInterface "" "{cam["medium"]}"')
    # PBRT-v4 has no "thinlens" camera type: depth of field is the
    # perspective camera with lensradius/focaldistance. A schema
    # type of "thinlens" therefore still emits Camera "perspective",
    # with the lens parameters that make it a thin-lens camera.
    camera_line = f'Camera "perspective" "float fov" [{fov!r}]'
    if cam["lensradius"] is not None:
        camera_line += f' "float lensradius" [{cam["lensradius"]!r}]'
    if cam["focaldistance"] is not None:
        camera_line += (f' "float focaldistance" '
                        f'[{cam["focaldistance"]!r}]')
    if cam["shutteropen"] is not None:
        camera_line += f' "float shutteropen" [{cam["shutteropen"]!r}]'
    if cam["shutterclose"] is not None:
        camera_line += f' "float shutterclose" [{cam["shutterclose"]!r}]' 
    lines.append(camera_line)
    lines.append("WorldBegin")
    # NOTE: no MediumInterface reset is emitted here. WorldBegin
    # does not reset the medium state, so a camera medium remains
    # the default outside medium for the world: shapes and lights
    # inherit it unless they name their own medium, which is the
    # coherent reading of "the camera sits inside this medium".
    # (An explicit MediumInterface "" "" reset after WorldBegin
    # was tried and deterministically segfaults this PBRT build
    # whenever a camera medium is set; see scene-schema.md.)
    lines.extend(media_lines)
    lines.extend(texture_lines)
    for p, color, scale in point_lights:
        lines.append("AttributeBegin")
        lines.append(f"Translate {fmt(p)}")
        lines.append(f'LightSource "point" "rgb I" [{fmt(color)}] '
                     f'"float scale" [{scale!r}]')
        lines.append("AttributeEnd")
    instances = scene.get("instances", [])
    if not isinstance(instances, list):
        fail("instances: expected a list")
    instanced_meshes = set()
    parsed_instances = []
    for i, inst in enumerate(instances):
        where = f"instances[{i}]"
        if not isinstance(inst, dict):
            fail(f"{where}: expected an object")
        check_keys(inst, INSTANCE_KEYS, where)
        for req in ("name", "mesh"):
            if req not in inst:
                fail(f"{where}: missing required key {req!r}")
        if inst["mesh"] not in mesh_blocks:
            fail(f"{where}.mesh: unknown mesh {inst['mesh']!r}")
        inst_mat = inst.get("material")
        if inst_mat is not None and inst_mat not in directives:
            fail(f"{where}.material: unknown material {inst_mat!r}")
        inst_tf = build_transform_lines(inst, where)
        instanced_meshes.add(inst["mesh"])
        parsed_instances.append((inst["mesh"], inst_mat, inst_tf))

    for mesh in meshes:
        mname = mesh["name"]
        material, shape, medium, tf_lines = mesh_blocks[mname]
        if mname in instanced_meshes:
            lines.append(f'ObjectBegin "{mname}"')
            lines.append(directives[material])
            lines.append(shape)
            lines.append("ObjectEnd")
        lines.append("AttributeBegin")
        lines.extend(tf_lines)
        if medium is not None:
            lines.append(f'MediumInterface "{medium[0]}" "{medium[1]}"')
        if mname in area_lights:
            color, filename, scale, twosided = area_lights[mname]
            if filename is not None:
                area_line = (f'AreaLightSource "diffuse" "string filename" '
                             f'["{filename}"] "float scale" [{scale!r}]')
            else:
                area_line = (f'AreaLightSource "diffuse" "rgb L" '
                             f'[{fmt(color)}] "float scale" [{scale!r}]')
            if twosided:
                area_line += ' "bool twosided" [true]'
            lines.append(area_line)
        lines.append(directives[material])
        lines.append(shape)
        lines.append("AttributeEnd")

    for target_mesh, inst_mat, inst_tf in parsed_instances:
        lines.append("AttributeBegin")
        lines.extend(inst_tf)
        if inst_mat is not None:
            lines.append(directives[inst_mat])
        lines.append(f'ObjectInstance "{target_mesh}"')
        lines.append("AttributeEnd")
    # PBRT-v4 has no WorldEnd directive: the world ends at end of file.
    # (WorldEnd is only swallowed in the formatter's parse mode.)
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert a Ramen-Showtime scene JSON to PBRT-v4.")
    parser.add_argument("scene", help="input scene JSON")
    parser.add_argument("output", nargs="?", default=None, help="output .pbrt file (optional with --validate-only)")
    parser.add_argument("--validate-only", action="store_true", help="validate scene JSON without writing .pbrt")
    parser.add_argument("--output-image", default="out.png",
                        help="image filename baked into the Film directive")
    parser.add_argument("--camera-position", nargs=3, type=float,
                        metavar=("X", "Y", "Z"),
                        help="override the scene camera position")
    parser.add_argument("--camera-lookat", nargs=3, type=float,
                        metavar=("X", "Y", "Z"),
                        help="override the scene camera lookAt")
    parser.add_argument("--scene-dir", default=None,
                        help="base directory for relative asset paths "
                             "(default: the scene file's directory)")
    parser.add_argument("--asset-root", action="append", default=[],
                        metavar="DIR",
                        help="additional directory asset files may be "
                             "read from; may be repeated")
    args = parser.parse_args(argv)

    scene_dir = args.scene_dir
    if scene_dir is None:
        scene_dir = os.path.dirname(os.path.abspath(args.scene))
    if not os.path.isdir(scene_dir):
        print(f"scene_to_pbrt: scene directory not found: "
              f"{scene_dir!r}", file=sys.stderr)
        return 2
    for root in args.asset_root:
        if not os.path.isdir(root):
            print(f"scene_to_pbrt: asset root not found: {root!r}",
                  file=sys.stderr)
            return 2

    try:
        with open(args.scene, "r", encoding="utf-8") as f:
            scene = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"scene_to_pbrt: cannot read scene {args.scene!r}: {e}",
              file=sys.stderr)
        return 2

    try:
        text = convert(scene, args.output_image,
                       args.camera_position, args.camera_lookat,
                       scene_dir, args.asset_root)
    except SceneError as e:
        print(f"scene_to_pbrt: invalid scene: {e}", file=sys.stderr)
        return 2

    if args.validate_only:
        return 0
    if not args.output:
        print("scene_to_pbrt: output path required unless --validate-only is set", file=sys.stderr)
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
