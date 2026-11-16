#!/usr/bin/env python3
"""Flame emission images for the PBRT hero-frame character.

The 12 black-flame plates are flat sheets whose UVs are outline-bbox maps
with v running base->tip (corr(v, height) = +0.78..+1.00 on every plate,
measured). The DiffuseAreaLight "filename" image is sampled by those UVs
(lights.h DiffuseAreaLight::L, BilerpChannel), so a UV-space image gives
spatial control of emission: black interior, violet edges, brighter tips.

Design (from the Amaterasu reference: pitch-black jagged tongues, dense
clustering, clinging, faint violet edges):
  - interior: pure black (no emission),
  - within ~45 px of the UV outline: violet ramp, ^1.5 falloff inward,
  - tip boost: x0.7 at the base rising to x1.3 at v=1,
  - gentle along-edge variation (deterministic sinusoids),
  - OUTSIDE the outline: solid edge violet, so bilinear filtering at the
    triangle boundary cannot dilute the edge glow with black.

Plates group by UV signature: the 6-triangle plates (anchors 0-3 + mirrors)
share one UV layout and the 4-triangle plates (anchors 4-5 + mirrors) share
another (verified by exact signature match below). One image per group.

V-FLIP: DiffuseAreaLight::L flips v (uv[1] = 1 - uv[1]) before sampling, so
saved image row 0 (top) must hold v=1 (the tip). The array is built in
v-ascending order and flipped vertically on save; a self-check asserts the
top rows are the brightest.

    python3 make_flame_emission.py
Outputs: textures/flame_emit_A.png (6-tri plates), textures/flame_emit_B.png
"""
import os

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
# Per-part PLYs live in parts/ next to this script (the committed hero-frame
# asset layout). The detail-pass original read the Forge export directory;
# these PLYs are byte-identical copies, so regeneration is identical.
PARTS = os.path.join(HERE, "parts")
OUT_DIR = os.path.join(HERE, "textures")
SIZE = 512
EDGE_PX = 45.0
EDGE_RGB = np.array([140.0, 60.0, 255.0])  # sRGB violet


def read_ply_uv(path):
    with open(path) as f:
        lines = f.read().splitlines()
    nv = nf = 0
    i = 0
    while lines[i] != "end_header":
        t = lines[i].split()
        if len(t) >= 3 and t[0] == "element":
            if t[1] == "vertex":
                nv = int(t[2])
            elif t[1] == "face":
                nf = int(t[2])
        i += 1
    uvs = [tuple(float(x) for x in ln.split()[6:8])
           for ln in lines[i + 1:i + 1 + nv]]
    faces = []
    for ln in lines[i + 1 + nv:i + 1 + nv + nf]:
        p = ln.split()
        faces.append(tuple(int(x) for x in p[1:4]))
    return uvs, faces


def signature(uvs, faces):
    tris = sorted(tuple(sorted((uvs[i] for i in f))) for f in faces)
    return repr([(tuple(round(c, 6) for c in uv) for uv in tri) for tri in tris])


def rasterize(uvs, faces):
    """Return (inside mask, v-coordinate array) in v-ascending row order."""
    inside = np.zeros((SIZE, SIZE), dtype=bool)
    for f in faces:
        tri = np.array([uvs[i] for i in f])  # (3, 2) in (u, v)
        umin, vmin = tri.min(axis=0)
        umax, vmax = tri.max(axis=0)
        iu0 = max(0, int(umin * SIZE) - 1)
        iu1 = min(SIZE, int(umax * SIZE) + 2)
        iv0 = max(0, int(vmin * SIZE) - 1)
        iv1 = min(SIZE, int(vmax * SIZE) + 2)
        if iu1 <= iu0 or iv1 <= iv0:
            continue
        uu, vv = np.meshgrid((np.arange(iu0, iu1) + 0.5) / SIZE,
                             (np.arange(iv0, iv1) + 0.5) / SIZE)
        (u0, v0), (u1, v1), (u2, v2) = tri
        den = (v1 - v2) * (u0 - u2) + (u2 - u1) * (v0 - v2)
        a = ((v1 - v2) * (uu - u2) + (u2 - u1) * (vv - v2)) / den
        b = ((v2 - v0) * (uu - u2) + (u0 - u2) * (vv - v2)) / den
        c = 1 - a - b
        hit = (a >= 0) & (b >= 0) & (c >= 0)
        inside[iv0:iv1, iu0:iu1] |= hit
    vv_all = (np.arange(SIZE) + 0.5) / SIZE
    vgrid = np.broadcast_to(vv_all[:, None], (SIZE, SIZE)).copy()
    ugrid = np.broadcast_to(((np.arange(SIZE) + 0.5) / SIZE)[None, :],
                            (SIZE, SIZE)).copy()
    return inside, ugrid, vgrid


def build_image(uvs, faces):
    inside, ugrid, vgrid = rasterize(uvs, faces)
    assert inside.any(), "empty UV outline"
    dist = ndimage.distance_transform_edt(inside)
    edge = (1.0 - np.clip(dist / EDGE_PX, 0.0, 1.0)) ** 1.5
    tip = 0.7 + 0.6 * np.clip((vgrid - 0.55) / 0.45, 0.0, 1.0) ** 2
    var = (0.88 + 0.12 * np.sin(2 * np.pi * (2 * ugrid + 3 * vgrid))
           * np.sin(2 * np.pi * (5 * ugrid - 2 * vgrid)))
    glow = np.clip(edge * tip * var, 0.0, 1.0)
    img = np.zeros((SIZE, SIZE, 3))
    for ch in range(3):
        img[:, :, ch] = glow * EDGE_RGB[ch]
    # Outside the outline: solid edge violet (bilinear guard, see docstring).
    img[~inside] = EDGE_RGB
    # Flip: saved row 0 must be v=1 (area-light v-flip in L()).
    img = img[::-1, :, :]
    out = Image.fromarray(np.clip(img + 0.5, 0, 255).astype(np.uint8), mode="RGB")
    # Self-check: top rows (tips) brighter than middle rows.
    arr = np.asarray(out).astype(float).mean(axis=2)
    assert arr[:40].mean() > arr[200:280].mean(), "v-flip self-check failed"
    return out, inside.mean()


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    groups = {}
    for n in range(6):
        for suf in ("", "_mirror"):
            name = f"black_flame_{n}{suf}"
            uvs, faces = read_ply_uv(os.path.join(PARTS, name + ".ply"))
            sig = signature(uvs, faces)
            groups.setdefault(sig, {"plates": [], "uvs": uvs, "faces": faces})
            groups[sig]["plates"].append(name)
    print(f"{len(groups)} distinct UV layouts")
    assert len(groups) == 2, "expected exactly 2 UV layouts (6-tri and 4-tri)"
    for label, (sig, g) in zip("AB", sorted(groups.items(),
                                            key=lambda kv: -len(kv[1]["faces"]))):
        img, coverage = build_image(g["uvs"], g["faces"])
        path = os.path.join(OUT_DIR, f"flame_emit_{label}.png")
        img.save(path)
        print(f"  {label}: {len(g['faces'])} tris, plates={g['plates']}")
        print(f"     coverage={coverage:.3f} -> {path}")


if __name__ == "__main__":
    main()
