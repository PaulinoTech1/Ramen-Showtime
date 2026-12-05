"""Phase 3 Prompt-to-Storyboard & Scene Compiler ("AI Director").

Converts a natural-language prompt + standing rulebook into:
1. A structured, editable multi-shot Storyboard / Beat Sheet.
2. Per-frame Schema v2 PBRT-v4 scene JSON sequences validated fail-closed via
   renderer/scene_to_pbrt.py --validate-only.
3. A lightweight 3D preview payload for instant browser WebGL/Canvas previz.
"""

from __future__ import annotations

import copy
import math
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import StudioConfig
from .libraries import (
    LIGHTING_RIGS,
    MATERIAL_PRESETS,
    RULEBOOKS,
    make_box_mesh,
    make_plane_mesh,
    make_pyramid_spire,
)
from .worker_ps5killer import validate_scene_json


CAMERA_PRESETS: Dict[str, Dict[str, Any]] = {
    "dolly_in": {
        "label": "Dramatic Dolly-In",
        "start_pos": [0.0, 1.35, -4.4],
        "mid_pos": [0.15, 1.25, -3.1],
        "end_pos": [0.0, 1.15, -2.05],
        "start_look": [0.0, 0.95, 0.0],
        "end_look": [0.0, 1.05, 0.0],
        "fov_start": 46.0,
        "fov_end": 36.0,
        "lensradius": 0.025,
    },
    "hero_orbit": {
        "label": "Hero 120° Orbit",
        "start_pos": [-2.8, 1.45, -2.6],
        "mid_pos": [0.0, 1.35, -3.6],
        "end_pos": [2.8, 1.55, -2.4],
        "start_look": [0.0, 0.95, 0.0],
        "end_look": [0.0, 1.0, 0.0],
        "fov_start": 42.0,
        "fov_end": 40.0,
        "lensradius": 0.02,
    },
    "low_angle_push": {
        "label": "Low-Angle Power Push",
        "start_pos": [-0.8, 0.42, -3.8],
        "mid_pos": [-0.25, 0.48, -2.7],
        "end_pos": [0.1, 0.58, -1.85],
        "start_look": [0.0, 1.1, 0.0],
        "end_look": [0.0, 1.25, 0.0],
        "fov_start": 50.0,
        "fov_end": 38.0,
        "lensradius": 0.03,
    },
    "vortex_pull": {
        "label": "Vortex Pull-Back",
        "start_pos": [0.2, 1.1, -1.9],
        "mid_pos": [0.9, 1.65, -3.2],
        "end_pos": [-0.6, 2.2, -4.6],
        "start_look": [0.0, 0.9, 0.0],
        "end_look": [0.0, 0.8, 0.4],
        "fov_start": 38.0,
        "fov_end": 54.0,
        "lensradius": 0.02,
    },
    "dramatic_hold": {
        "label": "Close-Up Dramatic Hold",
        "start_pos": [0.25, 1.18, -2.15],
        "mid_pos": [0.12, 1.2, -2.05],
        "end_pos": [-0.08, 1.22, -1.95],
        "start_look": [0.0, 1.12, 0.0],
        "end_look": [0.0, 1.15, 0.0],
        "fov_start": 34.0,
        "fov_end": 32.0,
        "lensradius": 0.035,
    },
}


def _split_prompt_beats(prompt: str, max_shots: int = 4) -> List[str]:
    raw = re.split(r"(?:\n+|;|(?<=[.!?])\s+|\bthen\b)", prompt.strip(), flags=re.IGNORECASE)
    beats = [b.strip(" ,.-") for b in raw if len(b.strip(" ,.-")) >= 6]
    if not beats:
        beats = [prompt.strip() or "Hero establishes presence in dramatic lighting"]
    if len(beats) == 1:
        core = beats[0]
        beats = [
            f"Establishing wide: {core}",
            f"Rising tension & lighting shift: {core}",
            f"Hero climax close-up: {core}",
        ]
    return beats[:max_shots]


def _pick_lighting(text: str, default_rig: str) -> str:
    low = text.lower()
    if any(k in low for k in ("void", "vortex", "black hole", "violet", "abyss")):
        return "void_vortex"
    if any(k in low for k in ("ramen", "shop", "lantern", "broth", "flame", "darkness", "shadow")):
        return "chiaroscuro_ramen_shop"
    if any(k in low for k in ("studio", "gold", "hero", "pedestal", "showcase")):
        return "golden_hero_studio"
    return default_rig


def _pick_camera_move(text: str, idx: int, total: int) -> str:
    low = text.lower()
    if any(k in low for k in ("orbit", "circle", "spin", "around")):
        return "hero_orbit"
    if any(k in low for k in ("vortex", "suction", "pull", "void", "fall")):
        return "vortex_pull"
    if any(k in low for k in ("close", "cluck", "eye", "face", "hold")):
        return "dramatic_hold"
    if any(k in low for k in ("low", "rise", "tower", "giant", "armor")):
        return "low_angle_push"
    order = ["dolly_in", "hero_orbit", "low_angle_push", "dramatic_hold"]
    return order[min(idx, len(order) - 1)] if idx < total - 1 else "dramatic_hold"


def _pick_sfx(text: str) -> List[str]:
    low = text.lower()
    cues: List[str] = []
    if any(k in low for k in ("flame", "fire", "burn", "armor", "forge", "lantern", "ramen")):
        cues.append("forge_fire.mp3")
    if any(k in low for k in ("rooster", "chicken", "cluck", "crow", "boss")):
        cues.append("medium_rooster_crowing.ogg")
    return cues


def generate_storyboard(
    prompt: str,
    rulebook_id: str = "ramen_cutscene",
    fps: int = 24,
    total_duration: float = 12.0,
) -> Dict[str, Any]:
    """Generate a structured, editable multi-shot Storyboard from a user prompt."""
    rb = RULEBOOKS.get(rulebook_id, RULEBOOKS["ramen_cutscene"])
    beats = _split_prompt_beats(prompt, max_shots=4)
    n = len(beats)
    shot_dur = round(max(2.0, total_duration / n), 2)
    full_low = prompt.lower()
    has_flames = any(k in full_low for k in ("flame", "fire", "amaterasu", "darkness"))
    has_shop = any(k in full_low for k in ("ramen", "shop", "lantern", "bowl", "broth"))
    has_void = any(k in full_low for k in ("void", "vortex", "black hole"))

    shots: List[Dict[str, Any]] = []
    cursor = 0.0
    for i, beat in enumerate(beats):
        rig_id = _pick_lighting(beat + " " + prompt, rb["default_lighting"])
        cam_preset = _pick_camera_move(beat, i, n)
        fx = []
        if has_flames or "flame" in beat.lower():
            fx.append("black_flames")
        if has_shop or rig_id == "chiaroscuro_ramen_shop":
            fx.append("ramen_shop_props")
        if has_void or rig_id == "void_vortex":
            fx.append("void_spires")
        if not fx:
            fx.append("hero_pedestal")

        shots.append(
            {
                "id": f"shot-{i + 1:02d}-{uuid.uuid4().hex[:6]}",
                "index": i + 1,
                "name": f"Shot {i + 1}: {beat[:42]}",
                "beat": beat,
                "start": round(cursor, 2),
                "duration": shot_dur,
                "fps": fps,
                "camera_preset": cam_preset,
                "lighting_rig": rig_id,
                "fx_layers": fx,
                "motion_blur": True,
                "focus_pull": True,
                "sfx_cues": _pick_sfx(beat),
                "backend": "pbrt_gpu",
            }
        )
        cursor += shot_dur

    return {
        "id": f"sb-{uuid.uuid4().hex[:8]}",
        "prompt": prompt.strip(),
        "rulebook": rb["id"],
        "rulebook_name": rb["name"],
        "constraints": list(rb["constraints"]),
        "fps": fps,
        "total_duration": round(cursor, 2),
        "shots": shots,
    }


def build_shot_base_scene(
    shot: Dict[str, Any],
    *,
    width: int = 1280,
    height: int = 720,
    spp: int = 32,
    integrator: str = "volpath",
    film: str = "rgb",
) -> tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Build a valid Schema v2 base scene + camera/mesh/light animation tracks for a shot."""
    rig = LIGHTING_RIGS.get(shot.get("lighting_rig", ""), LIGHTING_RIGS["chiaroscuro_ramen_shop"])
    cam_p = CAMERA_PRESETS.get(shot.get("camera_preset", ""), CAMERA_PRESETS["dolly_in"])
    fx_layers = set(shot.get("fx_layers") or [])

    materials = copy.deepcopy(MATERIAL_PRESETS)
    meshes: List[Dict[str, Any]] = []
    instances: List[Dict[str, Any]] = []
    mesh_tracks: Dict[str, Dict[str, Any]] = {}
    light_tracks: Dict[int, Dict[str, Any]] = {}

    # Floor
    floor_mat = "void_obsidian" if rig["id"] == "void_vortex" else "wet_wood"
    meshes.append(make_plane_mesh("floor", floor_mat, y=0.0, half_w=7.0, half_d=7.0))

    # Hero subject (stylized multi-part golden rooster / hero proxy ready to swap with PLY)
    hero_mat = "gold_scorched" if "black_flames" in fx_layers else "gold_hero"
    meshes.append(make_box_mesh("hero_body", hero_mat, (0.0, 0.72, 0.0), (0.68, 0.82, 0.78)))
    meshes.append(make_box_mesh("hero_head", "gold_hero", (0.0, 1.32, -0.18), (0.34, 0.36, 0.38)))
    meshes.append(make_pyramid_spire("hero_crest", "paper_lantern_red", (0.0, 1.5, -0.2), 0.12, 0.24, sides=4))

    mesh_tracks["hero_body"] = {"bob_amp": 0.04, "bob_freq": 1.0, "rotate_y_start": -8.0, "rotate_y_end": 12.0}
    mesh_tracks["hero_head"] = {"bob_amp": 0.05, "bob_freq": 1.0, "rotate_y_start": -12.0, "rotate_y_end": 16.0}

    # Ramen shop props (blank red lanterns + counter + instanced spilled bowls)
    if "ramen_shop_props" in fx_layers:
        meshes.append(make_box_mesh("shop_counter", "wet_wood", (0.0, 0.45, 2.3), (5.6, 0.9, 0.85)))
        meshes.append(make_box_mesh("lantern_blank_left", "paper_lantern_red", (-1.8, 2.35, -0.5), (0.34, 0.52, 0.34)))
        meshes.append(make_box_mesh("lantern_blank_right", "paper_lantern_red", (1.8, 2.35, 0.6), (0.34, 0.52, 0.34)))
        meshes.append(make_box_mesh("ramen_bowl_proto", "ceramic_bowl", (0.0, 0.12, 0.0), (0.32, 0.22, 0.32)))
        instances.extend(
            [
                {"name": "bowl_spill_1", "mesh": "ramen_bowl_proto", "transform": {"translate": [-1.1, 0.0, -0.9], "rotate": [28.0, 0.0, 0.0, 1.0]}},
                {"name": "bowl_spill_2", "mesh": "ramen_bowl_proto", "transform": {"translate": [1.05, 0.0, -0.75], "rotate": [-22.0, 1.0, 0.0, 0.0]}},
                {"name": "bowl_spill_3", "mesh": "ramen_bowl_proto", "transform": {"translate": [0.45, 0.0, -1.35], "rotate": [15.0, 0.0, 1.0, 0.0]}},
            ]
        )
        # Guttering lantern light track
        light_tracks[0] = {"scale_start": 20.0, "scale_end": 7.5, "flicker": 0.18}

    # Amaterasu black flames (dense upward-licking spires)
    if "black_flames" in fx_layers:
        flame_ring = [(-0.52, -0.35), (0.52, -0.35), (-0.6, 0.32), (0.6, 0.32), (0.0, 0.58)]
        for k, (fx_x, fx_z) in enumerate(flame_ring):
            mat = "violet_rim_flame" if k % 2 == 0 else "black_flame_core"
            mname = f"black_flame_{k}"
            meshes.append(make_pyramid_spire(mname, mat, (fx_x, 0.05, fx_z), 0.22, 1.15 + (k % 2) * 0.3, sides=5))
            mesh_tracks[mname] = {"scale_start": [0.85, 0.75, 0.85], "scale_end": [1.15, 1.35, 1.15]}

    # Void vortex spires
    if "void_spires" in fx_layers:
        for k in range(4):
            ang = k * math.pi / 2.0 + 0.4
            mname = f"void_shard_{k}"
            meshes.append(
                make_pyramid_spire(
                    mname,
                    "violet_rim_flame",
                    (math.cos(ang) * 1.9, 0.2, math.sin(ang) * 1.9),
                    0.26,
                    1.6,
                    sides=4,
                )
            )
            mesh_tracks[mname] = {"rotate_y_start": 0.0, "rotate_y_end": 90.0}

    # Camera spline keyframes
    fps = int(shot.get("fps") or 24)
    duration = float(shot.get("duration") or 3.0)
    total_frames = max(2, int(round(fps * duration)))
    mid_frame = total_frames // 2
    end_frame = total_frames - 1

    def _dist(a: List[float], b: List[float]) -> float:
        return round(math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3))), 4)

    use_dof = bool(shot.get("focus_pull", True))
    kfs = [
        {
            "frame": 0,
            "position": list(cam_p["start_pos"]),
            "lookAt": list(cam_p["start_look"]),
            "fov": cam_p["fov_start"],
            "focaldistance": _dist(cam_p["start_pos"], cam_p["start_look"]),
            "lensradius": cam_p["lensradius"] if use_dof else 0.0,
        },
        {
            "frame": mid_frame,
            "position": list(cam_p["mid_pos"]),
            "lookAt": [
                round((cam_p["start_look"][i] + cam_p["end_look"][i]) * 0.5, 5)
                for i in range(3)
            ],
            "fov": round((cam_p["fov_start"] + cam_p["fov_end"]) * 0.5, 3),
            "focaldistance": _dist(cam_p["mid_pos"], cam_p["end_look"]),
            "lensradius": cam_p["lensradius"] if use_dof else 0.0,
        },
        {
            "frame": end_frame,
            "position": list(cam_p["end_pos"]),
            "lookAt": list(cam_p["end_look"]),
            "fov": cam_p["fov_end"],
            "focaldistance": _dist(cam_p["end_pos"], cam_p["end_look"]),
            "lensradius": cam_p["lensradius"] if use_dof else 0.0,
        },
    ]

    media = copy.deepcopy(rig.get("media", {}))
    use_integrator = integrator if media else ("path" if integrator == "volpath" else integrator)

    base_scene: Dict[str, Any] = {
        "name": shot.get("id", "shot"),
        "camera": {
            "type": "thinlens" if use_dof else "perspective",
            "position": kfs[0]["position"],
            "lookAt": kfs[0]["lookAt"],
            "up": [0.0, 1.0, 0.0],
            "fov": kfs[0]["fov"],
            "lensradius": kfs[0]["lensradius"],
            "focaldistance": kfs[0]["focaldistance"],
        },
        "materials": materials,
        "meshes": meshes,
        "lights": copy.deepcopy(rig["lights"]),
        "media": media,
        "render": {
            "width": int(width),
            "height": int(height),
            "spp": int(spp),
            "integrator": use_integrator,
            "maxdepth": 6,
            "film": film,
        },
    }
    if instances:
        base_scene["instances"] = instances

    return base_scene, kfs, mesh_tracks, light_tracks


def compile_shot_sequence(
    cfg: StudioConfig,
    shot: Dict[str, Any],
    out_dir: Path,
    *,
    width: int = 1280,
    height: int = 720,
    spp: int = 32,
    film: str = "rgb",
) -> Dict[str, Any]:
    """Compile a shot into per-frame Schema v2 JSONs and validate fail-closed against scene_to_pbrt.py."""
    renderer_dir = str(cfg.renderer_dir)
    if renderer_dir not in sys.path:
        sys.path.insert(0, renderer_dir)
    import animate_shot  # type: ignore

    base_scene, kfs, mesh_tracks, light_tracks = build_shot_base_scene(
        shot, width=width, height=height, spp=spp, film=film
    )
    frame_paths = animate_shot.generate_animated_sequence(
        base_scene=base_scene,
        camera_keyframes=kfs,
        out_dir=out_dir,
        mesh_tracks=mesh_tracks,
        light_tracks=light_tracks,
        interpolation="spline",
        motion_blur=bool(shot.get("motion_blur", True)),
    )

    # Validate first, middle, and last frame fail-closed via scene_to_pbrt.py
    check_indices = sorted({0, len(frame_paths) // 2, len(frame_paths) - 1})
    ext = "exr" if film == "gbuffer" else "png"
    pbrt_lines = 0
    for idx in check_indices:
        v = validate_scene_json(
            cfg,
            frame_paths[idx],
            output_image_name=f"frame_{idx:04d}.{ext}",
            film=film,
        )
        if not v["valid"]:
            raise RuntimeError(f"Fail-closed validation error on frame {idx}: {v['error']}")
        pbrt_lines = v["pbrt_lines"]

    # Build lightweight 3D preview payload for the interactive browser viewport
    rig = LIGHTING_RIGS.get(shot.get("lighting_rig", ""), LIGHTING_RIGS["chiaroscuro_ramen_shop"])
    preview_meshes = []
    for m in base_scene["meshes"]:
        mat = base_scene["materials"].get(m["material"], {})
        col = mat.get("reflectance", mat.get("color", [0.7, 0.7, 0.7]))
        preview_meshes.append(
            {
                "name": m["name"],
                "color": [int(max(0, min(1, c)) * 255) for c in col] if isinstance(col, list) else [180, 180, 180],
                "positions": m.get("positions", []),
                "indices": m.get("indices", []),
            }
        )

    return {
        "shot_id": shot["id"],
        "frames_dir": str(out_dir),
        "total_frames": len(frame_paths),
        "validated_frames": len(check_indices),
        "pbrt_lines_per_frame": pbrt_lines,
        "camera_keyframes": kfs,
        "preview": {
            "bg_rgb": rig["bg_rgb"],
            "accent_rgb": rig["accent_rgb"],
            "rim_rgb": rig["rim_rgb"],
            "meshes": preview_meshes,
            "keyframes": kfs,
            "total_frames": len(frame_paths),
            "fps": int(shot.get("fps") or 24),
        },
    }
