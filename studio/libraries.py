"""Phase 6 reusable libraries: PBRT-v4 materials, lighting rigs, rulebooks, procedural meshes, OBJ->PLY importer, and SFX."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Tuple


RULEBOOKS: Dict[str, Dict[str, Any]] = {
    "ramen_cutscene": {
        "id": "ramen_cutscene",
        "name": "Ramen Time Cutscene Rules",
        "description": "Standing rules from README.md: zero text/HUD, blank red lanterns, Amaterasu black flames, 1080p native target.",
        "constraints": [
            "NO text anywhere in the scene (no signs, labels, titles, subtitles).",
            "NO health bar, HUD, or UI elements in any beat.",
            "Lanterns are plain solid red and blank.",
            "Black flames follow the Amaterasu standard: dense, jagged, upward-licking, light-devouring.",
            "Native 1080p path-traced target with real provenance-tracked SFX (never AI audio).",
        ],
        "default_lighting": "chiaroscuro_ramen_shop",
        "default_fps": 24,
    },
    "general_cinematic": {
        "id": "general_cinematic",
        "name": "General Cinematic Path Tracing",
        "description": "High-contrast filmic look-dev with thin-lens depth of field and ACES Filmic tone mapping.",
        "constraints": [
            "Filmic ACES tone mapping with G-buffer OptiX denoising.",
            "Shallow thin-lens depth of field with motivated focus pulls.",
            "Physically plausible PBRT-v4 materials and area light rigs.",
        ],
        "default_lighting": "golden_hero_studio",
        "default_fps": 24,
    },
}


MATERIAL_PRESETS: Dict[str, Dict[str, Any]] = {
    "gold_hero": {
        "type": "conductor",
        "reflectance": [0.98, 0.78, 0.28],
        "roughness": 0.14,
    },
    "gold_scorched": {
        "type": "conductor",
        "reflectance": [0.68, 0.48, 0.16],
        "roughness": 0.36,
    },
    "wet_wood": {
        "type": "coateddiffuse",
        "reflectance": [0.14, 0.08, 0.04],
        "roughness": 0.12,
        "eta": 1.48,
    },
    "shop_wall": {
        "type": "diffuse",
        "reflectance": [0.22, 0.17, 0.13],
    },
    "ceramic_bowl": {
        "type": "coateddiffuse",
        "reflectance": [0.82, 0.78, 0.72],
        "roughness": 0.08,
        "eta": 1.52,
    },
    "broth_rich": {
        "type": "dielectric",
        "eta": 1.35,
        "roughness": 0.04,
    },
    "paper_lantern_red": {
        "type": "diffuse",
        "reflectance": [0.78, 0.09, 0.06],
    },
    "black_flame_core": {
        "type": "diffuse",
        "reflectance": [0.015, 0.01, 0.02],
    },
    "violet_rim_flame": {
        "type": "coateddiffuse",
        "reflectance": [0.16, 0.03, 0.28],
        "roughness": 0.25,
    },
    "void_obsidian": {
        "type": "conductor",
        "reflectance": [0.05, 0.04, 0.08],
        "roughness": 0.18,
    },
    "neutral_matte": {
        "type": "diffuse",
        "reflectance": [0.65, 0.65, 0.65],
    },
}


LIGHTING_RIGS: Dict[str, Dict[str, Any]] = {
    "chiaroscuro_ramen_shop": {
        "id": "chiaroscuro_ramen_shop",
        "name": "Chiaroscuro Ramen Shop",
        "mood": "Warm guttering lantern practicals + cold desaturated rim + subtle volumetric steam.",
        "bg_rgb": [14, 11, 13],
        "accent_rgb": [255, 145, 72],
        "rim_rgb": [130, 175, 225],
        "media": {
            "steam": {
                "type": "homogeneous",
                "sigma_a": [0.015, 0.015, 0.018],
                "sigma_s": [0.06, 0.06, 0.065],
                "g": 0.45,
                "scale": 0.4,
            }
        },
        "lights": [
            {"type": "point", "position": [-1.8, 2.5, -0.5], "color": [1.0, 0.56, 0.24], "scale": 18.0},
            {"type": "point", "position": [2.2, 2.2, 2.6], "color": [0.52, 0.72, 1.0], "scale": 24.0},
            {"type": "point", "position": [0.0, 2.9, 0.2], "color": [1.0, 0.78, 0.52], "scale": 9.0},
        ],
    },
    "void_vortex": {
        "id": "void_vortex",
        "name": "The Void Vortex",
        "mood": "Pitch-black light-eating core with electric violet rim and overhead cold key.",
        "bg_rgb": [7, 5, 14],
        "accent_rgb": [155, 76, 255],
        "rim_rgb": [220, 185, 255],
        "media": {
            "void_mist": {
                "type": "homogeneous",
                "sigma_a": [0.04, 0.02, 0.05],
                "sigma_s": [0.05, 0.03, 0.09],
                "g": 0.3,
                "scale": 0.35,
            }
        },
        "lights": [
            {"type": "point", "position": [0.0, 3.2, 2.4], "color": [0.68, 0.35, 1.0], "scale": 34.0},
            {"type": "point", "position": [-2.4, 1.4, -1.6], "color": [0.35, 0.55, 1.0], "scale": 14.0},
        ],
    },
    "golden_hero_studio": {
        "id": "golden_hero_studio",
        "name": "Golden Hero 3-Point",
        "mood": "Clean dramatic key, warm fill, and crisp separation rim for hero look-dev.",
        "bg_rgb": [16, 18, 24],
        "accent_rgb": [255, 210, 120],
        "rim_rgb": [140, 200, 255],
        "media": {},
        "lights": [
            {"type": "point", "position": [-2.5, 3.0, -2.0], "color": [1.0, 0.92, 0.78], "scale": 32.0},
            {"type": "point", "position": [2.8, 1.8, -1.2], "color": [0.65, 0.8, 1.0], "scale": 16.0},
            {"type": "point", "position": [0.0, 2.8, 3.0], "color": [1.0, 0.82, 0.45], "scale": 28.0},
        ],
    },
}


# ---- Procedural counter-clockwise mesh primitives (valid PBRT-v4 trianglemesh) ----


def make_box_mesh(
    name: str,
    material: str,
    center: Tuple[float, float, float],
    size: Tuple[float, float, float],
) -> Dict[str, Any]:
    """Build a closed outward-wound (CCW) box trianglemesh."""
    cx, cy, cz = center
    hx, hy, hz = size[0] / 2.0, size[1] / 2.0, size[2] / 2.0
    p = [
        [cx - hx, cy - hy, cz - hz],  # 0
        [cx + hx, cy - hy, cz - hz],  # 1
        [cx + hx, cy + hy, cz - hz],  # 2
        [cx - hx, cy + hy, cz - hz],  # 3
        [cx - hx, cy - hy, cz + hz],  # 4
        [cx + hx, cy - hy, cz + hz],  # 5
        [cx + hx, cy + hy, cz + hz],  # 6
        [cx - hx, cy + hy, cz + hz],  # 7
    ]
    # Outward-facing CCW triangles
    idx = [
        0, 2, 1, 0, 3, 2,  # -Z
        4, 5, 6, 4, 6, 7,  # +Z
        0, 4, 7, 0, 7, 3,  # -X
        1, 2, 6, 1, 6, 5,  # +X
        3, 7, 6, 3, 6, 2,  # +Y
        0, 1, 5, 0, 5, 4,  # -Y
    ]
    return {
        "name": name,
        "kind": "trianglemesh",
        "material": material,
        "positions": [[round(c, 5) for c in v] for v in p],
        "indices": idx,
    }


def make_plane_mesh(
    name: str,
    material: str,
    y: float,
    half_w: float,
    half_d: float,
) -> Dict[str, Any]:
    """Build an upward-facing (+Y) floor quad."""
    positions = [
        [-half_w, y, -half_d],
        [-half_w, y, half_d],
        [half_w, y, half_d],
        [half_w, y, -half_d],
    ]
    return {
        "name": name,
        "kind": "trianglemesh",
        "material": material,
        "positions": positions,
        "indices": [0, 1, 2, 0, 2, 3],
    }


def make_pyramid_spire(
    name: str,
    material: str,
    base_center: Tuple[float, float, float],
    radius: float,
    height: float,
    sides: int = 5,
) -> Dict[str, Any]:
    """Build a jagged upward-licking flame/vortex spire (CCW outward)."""
    cx, cy, cz = base_center
    positions: List[List[float]] = []
    for i in range(sides):
        ang = (2.0 * math.pi * i) / sides
        positions.append([
            round(cx + math.cos(ang) * radius, 5),
            round(cy, 5),
            round(cz + math.sin(ang) * radius, 5),
        ])
    apex_idx = len(positions)
    positions.append([round(cx, 5), round(cy + height, 5), round(cz, 5)])
    indices: List[int] = []
    for i in range(sides):
        nxt = (i + 1) % sides
        indices.extend([i, nxt, apex_idx])
    return {
        "name": name,
        "kind": "trianglemesh",
        "material": material,
        "positions": positions,
        "indices": indices,
    }


def convert_obj_to_ply(obj_path: Path, ply_out: Path) -> Dict[str, Any]:
    """Convert a Wavefront .obj mesh into ASCII PLY readable by PBRT-v4 plymesh."""
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, int, int]] = []
    for raw in obj_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] == "v" and len(parts) >= 4:
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "f" and len(parts) >= 4:
            f_idx = []
            for tok in parts[1:]:
                vi = int(tok.split("/")[0])
                f_idx.append(vi - 1 if vi > 0 else len(verts) + vi)
            # Fan triangulate polygons
            for k in range(1, len(f_idx) - 1):
                faces.append((f_idx[0], f_idx[k], f_idx[k + 1]))

    if not verts or not faces:
        raise ValueError(f"OBJ file {obj_path.name} contains no valid vertices/faces")

    header = [
        "ply",
        "format ascii 1.0",
        f"element vertex {len(verts)}",
        "property float x",
        "property float y",
        "property float z",
        f"element face {len(faces)}",
        "property list uchar int vertex_indices",
        "end_header",
    ]
    body = [f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}" for v in verts]
    body.extend(f"3 {f[0]} {f[1]} {f[2]}" for f in faces)
    ply_out.parent.mkdir(parents=True, exist_ok=True)
    ply_out.write_text("\n".join(header + body) + "\n", encoding="utf-8")
    return {"vertices": len(verts), "triangles": len(faces), "ply_path": str(ply_out)}


def list_audio_library(audio_dir: Path) -> List[Dict[str, Any]]:
    """Return available SFX files with cue tags and provenance summary."""
    items: List[Dict[str, Any]] = []
    if not audio_dir.is_dir():
        return items
    tag_hints = {
        "forge_fire.mp3": {
            "tags": ["fire", "flame", "black flames", "burn", "shop", "ambient"],
            "license": "CC BY (Work With Sounds / La Fonderie — attribution required)",
        },
        "medium_rooster_crowing.ogg": {
            "tags": ["rooster", "chicken", "cluck", "crow", "boss", "roar"],
            "license": "Public Domain (alys via PDSounds.org)",
        },
    }
    for p in sorted(audio_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".ogg", ".flac"):
            meta = tag_hints.get(p.name, {"tags": ["sfx"], "license": "Check audio/PROVENANCE.md"})
            items.append(
                {
                    "file_name": p.name,
                    "path": str(p),
                    "size_bytes": p.stat().st_size,
                    "tags": meta["tags"],
                    "license": meta["license"],
                }
            )
    return items
