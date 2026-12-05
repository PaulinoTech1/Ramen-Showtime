"""Filmic color grading and cinematic finishing presets for FFmpeg master exports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class ColorGradePreset:
    id: str
    label: str
    description: str
    vf_chain: str


COLOR_GRADES: Dict[str, ColorGradePreset] = {
    "none": ColorGradePreset(
        id="none",
        label="None (Neutral / ACES Passthrough)",
        description="No extra FFmpeg color filter; preserves exact PBRT ACES Filmic output.",
        vf_chain="",
    ),
    "warm_ramen_lantern": ColorGradePreset(
        id="warm_ramen_lantern",
        label="Warm Ramen Lantern Chiaroscuro",
        description="Rich shadows, warm amber highlights, subtle cinema vignette.",
        vf_chain="eq=contrast=1.12:brightness=-0.02:saturation=1.10,colorbalance=rs=0.06:gs=0.01:bs=-0.05:rh=0.05:bh=-0.04,vignette=angle=PI/5",
    ),
    "void_violet_crush": ColorGradePreset(
        id="void_violet_crush",
        label="The Void (Deep Obsidian & Violet)",
        description="Crushed blacks with electric violet midtone lift and crisp contrast.",
        vf_chain="eq=contrast=1.22:brightness=-0.05:saturation=1.18,colorbalance=bs=0.08:rs=0.04:gs=-0.04:bm=0.06,vignette=angle=PI/4.5",
    ),
    "cinematic_teal_orange": ColorGradePreset(
        id="cinematic_teal_orange",
        label="Theatrical Teal & Gold",
        description="Cool shadow separation with warm golden specular highlights.",
        vf_chain="eq=contrast=1.10:saturation=1.08,colorbalance=bs=0.07:gs=0.02:rs=-0.05:rh=0.07:gh=0.02:bh=-0.06",
    ),
    "anamorphic_239": ColorGradePreset(
        id="anamorphic_239",
        label="Anamorphic 2.39:1 Letterbox + Filmic Contrast",
        description="Adds 2.39:1 theatrical matte bars with subtle contrast boost and vignette.",
        vf_chain="eq=contrast=1.10:saturation=1.06,drawbox=x=0:y=0:w=iw:h=ih*0.12:color=black@1:t=fill,drawbox=x=0:y=ih*0.88:w=iw:h=ih*0.12:color=black@1:t=fill,vignette=angle=PI/5",
    ),
}


def list_color_grades() -> List[Dict[str, str]]:
    return [
        {"id": g.id, "label": g.label, "description": g.description}
        for g in COLOR_GRADES.values()
    ]


def get_grade_vf(grade_id: str) -> str:
    g = COLOR_GRADES.get(grade_id or "none", COLOR_GRADES["none"])
    return g.vf_chain
