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
from .ply_loader import load_ascii_ply
from .worker_ps5killer import validate_scene_json



import json
import os
import urllib.request


def list_hero_assets(renderer_dir: Path, uploaded_meshes: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Discover built-in hero 3D geometry sets (including real Golden Rooster PLY parts)."""
    parts_dir = renderer_dir / "scenes" / "hero_frame" / "parts"
    plys = sorted(parts_dir.glob("*.ply")) if parts_dir.is_dir() else []
    assets = [
        {
            "id": "procedural_hero",
            "label": "Procedural Hero Proxy (Zero External Files)",
            "kind": "procedural",
            "part_count": 3,
        }
    ]
    if plys:
        assets.insert(
            0,
            {
                "id": "golden_rooster_hero",
                "label": f"Golden Rooster Hero ({len(plys)} real PLY parts)",
                "kind": "ply_bundle",
                "part_count": len(plys),
                "parts_dir": str(parts_dir),
            },
        )
    for m in (uploaded_meshes or []):
        if Path(m["stored_path"]).is_file():
            assets.append(
                {
                    "id": f"custom_mesh:{m['id']}",
                    "label": f"Uploaded Mesh: {m['file_name']}",
                    "kind": "custom_ply",
                    "part_count": 1,
                    "path": m["stored_path"],
                }
            )
    return assets


def _try_gemini_storyboard(prompt: str, rulebook: Dict[str, Any], fps: int, total_duration: float) -> Optional[List[Dict[str, Any]]]:
    """Optional live Gemini API Director when GEMINI_API_KEY is set (stdlib urllib, zero extra deps)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("RAMEN_DIRECTOR_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    sys_prompt = (
        "You are a cinematic 3D cutscene director for PBRT-v4. Return ONLY valid JSON: "
        '{"shots":[{"beat":"...","duration":3.0,"camera_preset":"dolly_in|hero_orbit|low_angle_push|vortex_pull|dramatic_hold",'
        '"lighting_rig":"chiaroscuro_ramen_shop|void_vortex|golden_hero_studio",'
        '"fx_layers":["black_flames","ramen_shop_props","void_spires"],'
        '"sfx_cues":["forge_fire.mp3","medium_rooster_crowing.ogg"]}]}. '
        f"Total duration approx {total_duration}s at {fps}fps. Standing rules: {'; '.join(rulebook['constraints'])}"
    )
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": f"{sys_prompt}\n\nUser prompt: {prompt}"}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        raw_shots = parsed.get("shots")
        if isinstance(raw_shots, list) and raw_shots:
            return raw_shots[:6]
    except Exception:
        return None
    return None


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
    llm_shots = _try_gemini_storyboard(prompt, rb, fps, total_duration)
    if llm_shots:
        shots = []
        cursor = 0.0
        for i, item in enumerate(llm_shots):
            dur = round(max(1.5, float(item.get("duration") or (total_duration / len(llm_shots)))), 2)
            beat = str(item.get("beat") or f"Beat {i + 1}").strip()
            cam_p = item.get("camera_preset") if item.get("camera_preset") in CAMERA_PRESETS else "dolly_in"
            rig_id = item.get("lighting_rig") if item.get("lighting_rig") in LIGHTING_RIGS else rb["default_lighting"]
            fx = [x for x in (item.get("fx_layers") or []) if isinstance(x, str)] or ["ramen_shop_props"]
            sfx = [x for x in (item.get("sfx_cues") or []) if x in ("forge_fire.mp3", "medium_rooster_crowing.ogg")]
            shots.append({
                "id": f"shot-{i + 1:02d}-{uuid.uuid4().hex[:6]}",
                "index": i + 1,
                "name": f"Shot {i + 1}: {beat[:42]}",
                "beat": beat,
                "start": round(cursor, 2),
                "duration": dur,
                "fps": fps,
                "camera_preset": cam_p,
                "lighting_rig": rig_id,
                "hero_asset": "golden_rooster_hero" if any(w in full_low for w in ("rooster", "chicken", "ramen", "darkness")) else "procedural_hero",
                "hero_asset": "golden_rooster_hero" if "rooster" in (prompt + beat).lower() or "chicken" in (prompt + beat).lower() else "procedural_hero",
                "fx_layers": fx,
                "motion_blur": True,
                "focus_pull": True,
                "sfx_cues": sfx,
                "backend": "pbrt_gpu",
            })
            cursor += dur
        return {
            "id": f"sb-{uuid.uuid4().hex[:8]}",
            "prompt": prompt.strip(),
            "director_engine": "gemini_api",
            "rulebook": rb["id"],
            "rulebook_name": rb["name"],
            "constraints": list(rb["constraints"]),
            "fps": fps,
            "total_duration": round(cursor, 2),
            "shots": shots,
        }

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
        "director_engine": "local_deterministic",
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
    renderer_dir: Optional[Path] = None,
    custom_materials: Optional[Dict[str, Dict[str, Any]]] = None,
    custom_mesh_path: Optional[Path] = None,
) -> tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Build a valid Schema v2 base scene + camera/mesh/light animation tracks for a shot."""
    rig = LIGHTING_RIGS.get(shot.get("lighting_rig", ""), LIGHTING_RIGS["chiaroscuro_ramen_shop"])
    cam_p = CAMERA_PRESETS.get(shot.get("camera_preset", ""), CAMERA_PRESETS["dolly_in"])
    fx_layers = set(shot.get("fx_layers") or [])

    materials = copy.deepcopy(MATERIAL_PRESETS)
    if custom_materials:
        materials.update(copy.deepcopy(custom_materials))
    meshes: List[Dict[str, Any]] = []
    instances: List[Dict[str, Any]] = []
    mesh_tracks: Dict[str, Dict[str, Any]] = {}
    light_tracks: Dict[int, Dict[str, Any]] = {}

    # Floor
    floor_mat = "void_obsidian" if rig["id"] == "void_vortex" else "wet_wood"
    meshes.append(make_plane_mesh("floor", floor_mat, y=0.0, half_w=7.0, half_d=7.0))

    # Hero subject: bind real Golden Rooster PLY parts when selected & present, else procedural proxy
    override_mat = shot.get("hero_material")
    hero_mat = override_mat if (override_mat and override_mat in materials) else ("gold_scorched" if "black_flames" in fx_layers else "gold_hero")
    parts_dir = (renderer_dir / "scenes" / "hero_frame" / "parts") if renderer_dir else None
    ply_parts = sorted(parts_dir.glob("*.ply")) if (shot.get("hero_asset") == "golden_rooster_hero" and parts_dir and parts_dir.is_dir()) else []
    if custom_mesh_path and Path(custom_mesh_path).is_file():
        meshes.append({
            "name": "custom_hero_mesh",
            "kind": "ply",
            "material": hero_mat,
            "file": Path(custom_mesh_path).resolve().as_posix(),
        })
        mesh_tracks["custom_hero_mesh"] = {"bob_amp": 0.03, "bob_freq": 1.0, "rotate_y_start": -12.0, "rotate_y_end": 18.0}
    elif ply_parts:
        for idx_p, ply_file in enumerate(ply_parts):
            stem = ply_file.stem
            if "black_flame" in stem:
                mat_name = "violet_rim_flame" if idx_p % 2 == 0 else "black_flame_core"
            elif "crest" in stem or "wattle" in stem:
                mat_name = "paper_lantern_red"
            elif "armor" in stem or "scar" in stem:
                mat_name = "gold_scorched"
            elif "eye" in stem:
                mat_name = "void_obsidian"
            else:
                mat_name = hero_mat
            mname = f"rooster_{stem}"
            meshes.append({
                "name": mname,
                "kind": "ply",
                "material": mat_name,
                "file": ply_file.resolve().as_posix(),
            })
            mesh_tracks[mname] = {"bob_amp": 0.03, "bob_freq": 1.0, "rotate_y_start": -6.0, "rotate_y_end": 10.0}
    else:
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

    cam_ov = shot.get("camera_overrides") or {}
    y_off = float(cam_ov.get("y_offset") or 0.0)
    z_off = float(cam_ov.get("z_offset") or 0.0)
    fov_ov = cam_ov.get("fov")
    for kf in kfs:
        kf["position"] = [kf["position"][0], round(kf["position"][1] + y_off, 5), round(kf["position"][2] + z_off, 5)]
        if fov_ov is not None:
            kf["fov"] = max(15.0, min(110.0, float(fov_ov)))
        kf["focaldistance"] = _dist(kf["position"], kf["lookAt"])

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
    custom_materials: Optional[Dict[str, Dict[str, Any]]] = None,
    custom_mesh_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Compile a shot into per-frame Schema v2 JSONs and validate fail-closed against scene_to_pbrt.py."""
    renderer_dir = str(cfg.renderer_dir)
    if renderer_dir not in sys.path:
        sys.path.insert(0, renderer_dir)
    import animate_shot  # type: ignore

    base_scene, kfs, mesh_tracks, light_tracks = build_shot_base_scene(
        shot, width=width, height=height, spp=spp, film=film, renderer_dir=cfg.renderer_dir,
        custom_materials=custom_materials, custom_mesh_path=custom_mesh_path,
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
        parts_root = cfg.renderer_dir / "scenes" / "hero_frame" / "parts"
        roots = [r for r in (parts_root, cfg.assets_dir) if r.is_dir()]
        v = validate_scene_json(
            cfg,
            frame_paths[idx],
            output_image_name=f"frame_{idx:04d}.{ext}",
            film=film,
            asset_roots=roots,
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
        pos_list = m.get("positions", [])
        idx_list = m.get("indices", [])
        if m.get("kind") == "ply" and m.get("file"):
            try:
                ply_data = load_ascii_ply(Path(m["file"]), max_triangles=1200)
                pos_list = ply_data["positions"]
                idx_list = ply_data["indices"]
            except Exception:
                continue
        if not pos_list or not idx_list:
            continue
        preview_meshes.append(
            {
                "name": m["name"],
                "color": [int(max(0, min(1, c)) * 255) for c in col] if isinstance(col, list) else [180, 180, 180],
                "positions": pos_list,
                "indices": idx_list,
            }
        )

    # Generate a readable PBRT-v4 snippet for frame 0 so users can inspect directives in Tab 2
    import subprocess as _sp
    pbrt_sample = ""
    try:
        sample_pbrt_path = out_dir / "frame_0000_preview.pbrt"
        cmd = [sys.executable, str(cfg.renderer_dir / "scene_to_pbrt.py"), str(frame_paths[0]), str(sample_pbrt_path), "--output-image", f"frame_0000.{ext}"]
        for r in (cfg.renderer_dir / "scenes" / "hero_frame" / "parts", cfg.assets_dir):
            if r.is_dir():
                cmd.extend(["--asset-root", str(r)])
        if _sp.run(cmd, stdout=_sp.PIPE, stderr=_sp.PIPE).returncode == 0 and sample_pbrt_path.is_file():
            pbrt_sample = "\n".join(sample_pbrt_path.read_text(encoding="utf-8").splitlines()[:120])
    except Exception:
        pbrt_sample = ""

    return {
        "shot_id": shot["id"],
        "frames_dir": str(out_dir),
        "total_frames": len(frame_paths),
        "validated_frames": len(check_indices),
        "pbrt_lines_per_frame": pbrt_lines,
        "pbrt_sample": pbrt_sample,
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
