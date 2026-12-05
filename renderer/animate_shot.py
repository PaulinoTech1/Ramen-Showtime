#!/usr/bin/env python3
"""Phase 2 cinematography & per-frame scene sequence compiler for PBRT-v4.

Evaluates smooth Catmull-Rom / ease-in-out camera splines, thin-lens focus
pulls, animated object transforms (with optional ActiveTransform motion blur),
and animated light intensities to emit validated per-frame scene JSONs.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - pow(-2.0 * t + 2.0, 3) / 2.0


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_vec(a: Sequence[float], b: Sequence[float], t: float) -> List[float]:
    return [round(lerp(float(a[i]), float(b[i]), t), 6) for i in range(len(a))]


def catmull_rom_vec3(
    p0: Sequence[float],
    p1: Sequence[float],
    p2: Sequence[float],
    p3: Sequence[float],
    t: float,
) -> List[float]:
    t2 = t * t
    t3 = t2 * t
    out = []
    for i in range(3):
        v = 0.5 * (
            (2.0 * p1[i])
            + (-p0[i] + p2[i]) * t
            + (2.0 * p0[i] - 5.0 * p1[i] + 4.0 * p2[i] - p3[i]) * t2
            + (-p0[i] + 3.0 * p1[i] - 3.0 * p2[i] + p3[i]) * t3
        )
        out.append(round(float(v), 6))
    return out


def eval_camera_at_frame(
    keyframes: List[Dict[str, Any]],
    frame: int,
    interpolation: str = "spline",
) -> Dict[str, Any]:
    """Evaluate camera position, lookAt, fov, focaldistance, lensradius at a frame."""
    if not keyframes:
        raise ValueError("keyframes must be non-empty")
    kfs = sorted(keyframes, key=lambda k: int(k["frame"]))
    if frame <= kfs[0]["frame"]:
        return copy.deepcopy(kfs[0])
    if frame >= kfs[-1]["frame"]:
        return copy.deepcopy(kfs[-1])

    idx = 0
    for i in range(len(kfs) - 1):
        if kfs[i]["frame"] <= frame <= kfs[i + 1]["frame"]:
            idx = i
            break

    k1 = kfs[idx]
    k2 = kfs[idx + 1]
    span = max(1, int(k2["frame"]) - int(k1["frame"]))
    raw_t = (frame - int(k1["frame"])) / float(span)
    t = ease_in_out_cubic(raw_t) if interpolation in ("ease", "spline") else raw_t

    if interpolation == "spline" and len(kfs) >= 3:
        k0 = kfs[max(0, idx - 1)]
        k3 = kfs[min(len(kfs) - 1, idx + 2)]
        pos = catmull_rom_vec3(k0["position"], k1["position"], k2["position"], k3["position"], t)
        look = catmull_rom_vec3(k0["lookAt"], k1["lookAt"], k2["lookAt"], k3["lookAt"], t)
    else:
        pos = lerp_vec(k1["position"], k2["position"], t)
        look = lerp_vec(k1["lookAt"], k2["lookAt"], t)

    out: Dict[str, Any] = {"frame": frame, "position": pos, "lookAt": look}
    for scalar in ("fov", "focaldistance", "lensradius"):
        if scalar in k1 and scalar in k2:
            out[scalar] = round(lerp(float(k1[scalar]), float(k2[scalar]), t), 6)
        elif scalar in k1:
            out[scalar] = float(k1[scalar])
    return out


def eval_transform_track(tracks: Dict[str, Any], frame: int, total_frames: int) -> Dict[str, Any]:
    """Evaluate a mesh animation track {translate_start, translate_end, rotate_y_deg_per_sec, ...}."""
    u = frame / float(max(1, total_frames - 1))
    eased = ease_in_out_cubic(u)
    tf: Dict[str, Any] = {}
    if "translate_start" in tracks and "translate_end" in tracks:
        tf["translate"] = lerp_vec(tracks["translate_start"], tracks["translate_end"], eased)
    elif "translate" in tracks:
        tf["translate"] = list(tracks["translate"])
    if "bob_amp" in tracks:
        amp = float(tracks["bob_amp"])
        freq = float(tracks.get("bob_freq", 2.0))
        base = tf.get("translate", [0.0, 0.0, 0.0])
        tf["translate"] = [base[0], round(base[1] + math.sin(u * math.pi * 2.0 * freq) * amp, 6), base[2]]
    if "rotate_y_start" in tracks and "rotate_y_end" in tracks:
        ang = lerp(float(tracks["rotate_y_start"]), float(tracks["rotate_y_end"]), eased)
        tf["rotate"] = [round(ang, 4), 0.0, 1.0, 0.0]
    if "scale_start" in tracks and "scale_end" in tracks:
        tf["scale"] = lerp_vec(tracks["scale_start"], tracks["scale_end"], eased)
    return tf


def generate_animated_sequence(
    base_scene: Dict[str, Any],
    camera_keyframes: List[Dict[str, Any]],
    out_dir: Path,
    *,
    mesh_tracks: Optional[Dict[str, Dict[str, Any]]] = None,
    light_tracks: Optional[Dict[int, Dict[str, Any]]] = None,
    interpolation: str = "spline",
    motion_blur: bool = True,
    shutter_fraction: float = 0.5,
) -> List[Path]:
    """Emit per-frame Schema v2 scene JSONs into out_dir/frame_NNNN.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    kfs = sorted(camera_keyframes, key=lambda k: int(k["frame"]))
    total_frames = int(kfs[-1]["frame"]) + 1
    written: List[Path] = []

    for frame in range(total_frames):
        scene = copy.deepcopy(base_scene)
        cam_eval = eval_camera_at_frame(kfs, frame, interpolation=interpolation)
        scene["camera"]["position"] = cam_eval["position"]
        scene["camera"]["lookAt"] = cam_eval["lookAt"]
        if "fov" in cam_eval:
            scene["camera"]["fov"] = cam_eval["fov"]
        if "focaldistance" in cam_eval:
            scene["camera"]["focaldistance"] = cam_eval["focaldistance"]
        if "lensradius" in cam_eval:
            scene["camera"]["lensradius"] = cam_eval["lensradius"]
        if motion_blur:
            scene["camera"]["shutteropen"] = 0.0
            scene["camera"]["shutterclose"] = round(max(0.0, min(1.0, shutter_fraction)), 4)

        if mesh_tracks:
            for mesh in scene.get("meshes", []):
                track = mesh_tracks.get(mesh["name"])
                if not track:
                    continue
                tf_now = eval_transform_track(track, frame, total_frames)
                if motion_blur and frame + 1 < total_frames:
                    tf_next = eval_transform_track(track, frame + 1, total_frames)
                    if tf_now and tf_next and tf_now != tf_next:
                        mesh.pop("transform", None)
                        mesh["transformStart"] = tf_now
                        mesh["transformEnd"] = tf_next
                    elif tf_now:
                        mesh["transform"] = tf_now
                elif tf_now:
                    mesh["transform"] = tf_now

        if light_tracks:
            u = frame / float(max(1, total_frames - 1))
            for idx, ltrack in light_tracks.items():
                if 0 <= idx < len(scene.get("lights", [])):
                    light = scene["lights"][idx]
                    if "scale_start" in ltrack and "scale_end" in ltrack:
                        base_s = lerp(float(ltrack["scale_start"]), float(ltrack["scale_end"]), u)
                        flicker = float(ltrack.get("flicker", 0.0))
                        if flicker > 0:
                            base_s *= max(0.1, 1.0 + math.sin(frame * 1.7) * flicker)
                        light["scale"] = round(max(0.0, base_s), 4)

        fpath = out_dir / f"frame_{frame:04d}.json"
        fpath.write_text(json.dumps(scene, indent=2), encoding="utf-8")
        written.append(fpath)

    return written
