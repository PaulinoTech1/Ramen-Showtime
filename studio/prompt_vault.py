"""Prompt Template Vault reading repo prompts/ plus curated cutscene templates."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List


BUILTIN_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "depths_of_darkness",
        "title": "Depths of Darkness (Phase 1 -> 2 Boss Transition)",
        "rulebook": "ramen_cutscene",
        "fps": 24,
        "duration": 12,
        "prompt": (
            "Giant golden rooster falls onto the wet wooden floor of the ramen shop among spilled bowls and broth; "
            "guttering red paper lanterns flicker as Amaterasu black flames coil around the scorched gold feathers into living armor; "
            "dramatic low-angle push as the flames devour light; close-up hold as the rooster throws its head back and clucks."
        ),
    },
    {
        "id": "the_void_swallow",
        "title": "The Void (Vortex Swallow & Return)",
        "rulebook": "ramen_cutscene",
        "fps": 24,
        "duration": 12,
        "prompt": (
            "Pitch-black flames with electric violet edges erupt around the golden rooster; "
            "a swirling volumetric void vortex pulls the rooster backwards into the abyss; "
            "the golden rooster emerges wings-spread through a glowing disc and lands grounded."
        ),
    },
    {
        "id": "golden_hero_turntable",
        "title": "Golden Hero 3090 Ti Look-Dev Showcase",
        "rulebook": "general_cinematic",
        "fps": 24,
        "duration": 6,
        "prompt": (
            "Hero orbit around the giant golden rooster on a dark reflective floor under dramatic 3-point studio lighting; "
            "slow dolly-in close-up highlighting metallic gold reflections and shallow thin-lens depth of field."
        ),
    },
]


def list_prompt_templates(repo_root: Path) -> List[Dict[str, Any]]:
    """Return built-in cutscene prompt templates plus any Markdown specs in prompts/."""
    templates = list(BUILTIN_TEMPLATES)
    prompts_dir = repo_root / "prompts"
    if prompts_dir.is_dir():
        for md in sorted(prompts_dir.glob("*.md")):
            text = md.read_text(encoding="utf-8", errors="ignore").strip()
            if not text:
                continue
            # Extract main body after --- separator if present
            body = text.split("---", 1)[-1].strip() if "---" in text else text
            templates.append(
                {
                    "id": f"repo_{md.stem}",
                    "title": f"Repo Prompt: {md.stem}",
                    "rulebook": "ramen_cutscene",
                    "fps": 24,
                    "duration": 10,
                    "prompt": body[:1800],
                }
            )
    return templates
