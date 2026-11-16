#!/usr/bin/env python3
"""Procedural, license-clean texture maps for the PBRT hero-frame character.

No scraped assets, no AI generation, no downloads: pure numpy/PIL synthesis
from fixed seeds. Re-running regenerates the maps identically (same numpy/PIL
versions; PNG encoding is deterministic for identical arrays).

    python3 make_textures.py

Outputs (in textures/ next to this script):
    feather_bump.png   2048x2048  feather barb + scallop relief (bump)
    feather_mix.png    2048x2048  feather gap/overlap amount map (albedo mix)
    scale_bump.png     2048x2048  overlapping leg/foot scale relief (bump)
    skin_bump.png      1024x1024  wattle/comb wrinkle + pore relief (bump)

Resolutions: 2048 for maps that cover large hero surfaces (feather plates,
legs) at 1440p; the feather barb frequency is ~90 cycles/tile so 2048 gives
~22 px per barb cycle (no aliasing at hero framing, clean MIP chain).
1024 for skin: the wattle spans ~40 px in the hero frame, so 1024 is >20x
oversampled for its screen coverage. All maps are tileable (periodic noise,
integer feature counts) for repeat wrapping.

Map orientation: v runs along the feature direction (feather length, scale
rows stack along v). Grayscale values are relief height (0.5 = neutral):
PBRT bump uses the texture gradient, so absolute offset does not matter,
only the pattern. Save with linear encoding in PBRT ("string encoding"
["linear"]) so the values are used as authored.
"""
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "textures")

SEED = 20261116


def periodic_value_noise(shape, cells, rng):
    """Tileable value noise: random lattice with wrapped bilinear interp."""
    h, w = shape
    cy, cx = cells
    lattice = rng.random((cy + 1, cx + 1))
    lattice[-1, :] = lattice[0, :]
    lattice[:, -1] = lattice[:, 0]
    yy, xx = np.mgrid[0:h, 0:w]
    gx = xx / w * cx
    gy = yy / h * cy
    x0 = gx.astype(int) % cx
    y0 = gy.astype(int) % cy
    x1 = (x0 + 1) % cx
    y1 = (y0 + 1) % cy
    fx = gx - gx.astype(int)
    fy = gy - gy.astype(int)
    sx = fx * fx * (3 - 2 * fx)
    sy = fy * fy * (3 - 2 * fy)
    v00 = lattice[y0, x0]
    v10 = lattice[y0, x1]
    v01 = lattice[y1, x0]
    v11 = lattice[y1, x1]
    return (v00 * (1 - sx) * (1 - sy) + v10 * sx * (1 - sy)
            + v01 * (1 - sx) * sy + v11 * sx * sy)


def fbm(shape, base_cells, octaves, rng, persistence=0.5):
    out = np.zeros(shape)
    amp = 1.0
    total = 0.0
    cells = base_cells
    for _ in range(octaves):
        out += amp * periodic_value_noise(shape, cells, rng)
        total += amp
        amp *= persistence
        cells = (cells[0] * 2, cells[1] * 2)
    return out / total


def save_gray(arr, name):
    a = np.clip(arr, 0.0, 1.0)
    img = Image.fromarray((a * 255.0 + 0.5).astype(np.uint8), mode="L")
    path = os.path.join(OUT_DIR, name)
    img.save(path)
    return path


def check_tileable(arr, name):
    # NOTE: a feature-tiled pattern (feather rows, scale lattice) has genuine
    # occlusion steps at every cell boundary, including the wrap edge; strict
    # edge equality is the wrong test. The periodicity guarantee is by
    # construction (periodic noise + integer lattice + lv-periodic profiles).
    # This reports the edge step only so a gross error is visible.
    d = max(np.abs(arr[:, 0] - arr[:, -1]).max(),
            np.abs(arr[0, :] - arr[-1, :]).max())
    print(f"  {name}: edge step {d:.4f} (feature-boundary steps expected)")


def make_feather(rng):
    n = 2048
    yy, xx = np.mgrid[0:n, 0:n]
    u = xx / n
    v = yy / n
    # Organic warp from low-frequency periodic noise (keeps tiling).
    warp = fbm((n, n), (4, 4), 3, rng) - 0.5
    uw = (u + 0.012 * warp) % 1.0
    vw = (v + 0.012 * (fbm((n, n), (4, 4), 3, rng) - 0.5)) % 1.0
    # Feather layout: 8 across, 5 rows, staggered; cells are taller than
    # wide so each feather reads as an elongated blade along v. Local coords
    # within each feather cell; every profile is periodic in lv (equal at
    # lv=0 and lv=1) so the map tiles exactly.
    cols, rows = 8, 5
    cu = uw * cols
    cv = vw * rows
    stagger = (np.floor(cv).astype(int) % 2) * 0.5
    lu = ((cu + stagger) % 1.0) - 0.5          # -0.5..0.5 across feather
    lv = cv % 1.0                              # 0..1 base..tip
    # Feather dome: raised center, falling toward the sides and the ends.
    dome = np.cos(np.pi * lu) * (0.6 + 0.4 * np.cos(2 * np.pi * (lv - 0.5)))
    # Barb striations: fine ridges varying across the width, so the lines
    # run along the feather. lu jumps by exactly 1.0 at column edges =
    # 32 whole cycles: continuous. Envelope fades barbs at feather sides.
    barbs = np.sin(2 * np.pi * (lu * 32.0 + 3.0 * warp))
    envelope = np.clip(1.0 - (np.abs(lu) * 1.7) ** 2, 0.0, 1.0)
    barb_relief = 0.5 + 0.5 * barbs
    # Central shaft (rachis): raised ridge down the middle.
    shaft = np.exp(-(lu / 0.045) ** 2)
    # Overlap ridge AT the row boundary: each feather's tip overlaps the
    # next row's base. Wrapped distance to the boundary keeps it periodic.
    tip = np.exp(-(np.minimum(lv, 1.0 - lv) / 0.04) ** 2)
    # Side grooves between neighboring feathers in a row.
    groove = np.clip((np.abs(lu) - 0.38) / 0.12, 0.0, 1.0) ** 2
    # Per-feather tone jitter (seeded, periodic by construction).
    jit = rng.random((rows, cols))
    jitter = jit[np.floor(cv).astype(int) % rows,
                 (np.floor(cu + stagger).astype(int)) % cols]
    grain = fbm((n, n), (32, 32), 3, rng)
    bump = (0.46
            + 0.14 * dome
            + 0.15 * envelope * barb_relief
            + 0.20 * shaft
            + 0.16 * tip
            - 0.12 * groove
            + 0.10 * (grain - 0.5)
            + 0.06 * (jitter - 0.5))
    mix = np.clip(0.50 + 0.40 * groove + 0.25 * (1.0 - envelope)
                  + 0.25 * (grain - 0.5) - 0.25 * shaft, 0.0, 1.0)
    return bump, mix


def make_scales(rng):
    n = 2048
    yy, xx = np.mgrid[0:n, 0:n]
    u = xx / n
    v = yy / n
    cols, rows = 10, 14
    # Scale centers on a staggered lattice; find nearest center in wrapped
    # space by testing the 3x3 neighborhood of lattice cells.
    cu = u * cols
    cv = v * rows
    best_d2 = np.full((n, n), 1e9)
    best_lu = np.zeros((n, n))
    best_lv = np.zeros((n, n))
    best_id = np.zeros((n, n), dtype=int)
    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            j = np.floor(cv).astype(int) + dj
            stagger = (j % 2) * 0.5
            i = np.floor(cu + stagger).astype(int) + di
            ccx = (i + 0.5 - stagger) % cols
            ccy = (j + 0.5) % rows
            # wrapped deltas in cell units
            du = cu - ccx
            du = du - np.round(du / cols) * cols
            dv = cv - ccy
            dv = dv - np.round(dv / rows) * rows
            d2 = du * du + dv * dv
            take = d2 < best_d2
            best_d2 = np.where(take, d2, best_d2)
            best_lu = np.where(take, du, best_lu)
            best_lv = np.where(take, dv, best_lv)
            best_id = np.where(take, ((j % rows) * cols + (i % cols)), best_id)
    # Each scale: dome (rounded), arc ridge at the lower (overlapping) edge,
    # central keel. Lower edge = +lv side (scales overlap downward in v).
    r = np.sqrt(best_d2)
    dome = np.clip(1.0 - (r / 0.62) ** 2, 0.0, 1.0)
    edge = np.exp(-((r - 0.55) / 0.07) ** 2) * np.clip(best_lv * 3.0, 0.0, 1.0)
    keel = np.exp(-(best_lu / 0.08) ** 2) * np.clip(1.0 - r, 0.0, 1.0) * 0.7
    jit = rng.random(rows * cols)
    jitter = jit[best_id]
    grain = fbm((n, n), (48, 48), 3, rng)
    bump = (0.40 + 0.28 * dome + 0.22 * edge + 0.14 * keel
            + 0.07 * (grain - 0.5) + 0.05 * (jitter - 0.5))
    return bump


def make_skin(rng):
    n = 1024
    base = fbm((n, n), (6, 6), 5, rng)
    ridge = 1.0 - np.abs(2.0 * fbm((n, n), (8, 8), 4, rng) - 1.0)
    ridged = ridge ** 3
    # Pores: jittered wrapped grid of small dark pits.
    yy, xx = np.mgrid[0:n, 0:n]
    cells = 26
    cu = xx / n * cells
    cv = yy / n * cells
    jx = rng.random((cells, cells)) * 0.6 + 0.2
    jy = rng.random((cells, cells)) * 0.6 + 0.2
    fx = cu - np.floor(cu)
    fy = cv - np.floor(cv)
    j = np.floor(cv).astype(int) % cells
    i = np.floor(cu).astype(int) % cells
    # nearest-pore distance via 3x3 wrapped neighborhood
    best = np.full((n, n), 1e9)
    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            jj = (j + dj) % cells
            ii = (i + di) % cells
            dx = fx - (jx[jj, ii] + di)
            dy = fy - (jy[jj, ii] + dj)
            best = np.minimum(best, dx * dx + dy * dy)
    pores = np.exp(-best / 0.012)
    bump = 0.48 + 0.20 * (base - 0.5) + 0.30 * (ridged - 0.5) - 0.28 * pores
    return bump


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    rng = np.random.default_rng(SEED)
    print("feather...")
    bump, mix = make_feather(rng)
    check_tileable(bump, "feather_bump")
    print(" ", save_gray(bump, "feather_bump.png"))
    print(" ", save_gray(mix, "feather_mix.png"))
    print("scales...")
    sb = make_scales(rng)
    check_tileable(sb, "scale_bump")
    print(" ", save_gray(sb, "scale_bump.png"))
    print("skin...")
    sk = make_skin(rng)
    check_tileable(sk, "skin_bump")
    print(" ", save_gray(sk, "skin_bump.png"))
    print("done.")


if __name__ == "__main__":
    main()
