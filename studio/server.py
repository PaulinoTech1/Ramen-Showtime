"""FastAPI application for Ramen Showtime Studio (Phases 0 through 8)."""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .color_grade import COLOR_GRADES, list_color_grades
from .config import StudioConfig, load_config
from .contact_sheet import export_portable_3090ti_bundle, generate_contact_sheet
from .db import StudioDB
from .director import CAMERA_PRESETS, compile_shot_sequence, generate_storyboard, list_hero_assets
from .ffmpeg_renderer import EXPORT_PRESETS, probe_media, render_project_to_mp4
from .jobs import JobManager
from .libraries import (
    LIGHTING_RIGS,
    MATERIAL_PRESETS,
    RULEBOOKS,
    convert_obj_to_ply,
    list_audio_library,
)
from .render_pipeline import QUALITY_LADDERS, estimate_render_budget, render_shot_clip, render_single_lookdev_frame
from .prompt_vault import list_prompt_templates
from .telemetry import get_live_telemetry, run_hardware_benchmark
from .toolchain import probe_toolchain
from .worker_ps5killer import run_pbrt_proof_check


def _safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return cleaned or f"file_{uuid.uuid4().hex[:8]}"


class ProjectPayload(BaseModel):
    title: str = Field(default="Untitled", min_length=1, max_length=200)
    fps: int = Field(default=30)
    data: Dict[str, Any]


class RenderRequest(BaseModel):
    preset: str = Field(default="master_1080p")
    grade: str = Field(default="none")
    loudnorm: bool = Field(default=False)
    master_fade_sec: float = Field(default=0.0, ge=0.0, le=5.0)
    output_name: Optional[str] = None


class CustomMaterialRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    type: str = Field(default="conductor")
    reflectance: List[float] = Field(default=[0.95, 0.78, 0.30])
    roughness: Optional[float] = Field(default=0.18)
    eta: Optional[float] = Field(default=None)


class SaveStoryboardRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    prompt: str = Field(default="")
    storyboard: Dict[str, Any]


class ContactSheetRequest(BaseModel):
    shot: Dict[str, Any]
    spp: int = Field(default=16, ge=1, le=256)


class ExportBundleRequest(BaseModel):
    storyboard: Dict[str, Any]
    ladder: str = Field(default="pbrt_prod_1080p")


class PbrtProofRequest(BaseModel):
    scene_name: str = Field(default="cornell.json")
    spp: int = Field(default=16, ge=1, le=256)


class StoryboardRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    rulebook: str = Field(default="ramen_cutscene")
    fps: int = Field(default=24)
    total_duration: float = Field(default=9.0, ge=2.0, le=120.0)


class CompileShotRequest(BaseModel):
    shot: Dict[str, Any]
    ladder: str = Field(default="pbrt_prod_1080p")


class LookdevFrameRequest(BaseModel):
    shot: Dict[str, Any]
    frame_index: int = Field(default=0, ge=0)
    spp: int = Field(default=32, ge=1, le=512)


class RenderStoryboardRequest(BaseModel):
    storyboard: Dict[str, Any]
    ladder: str = Field(default="previz_3d_fast")
    include_sfx: bool = Field(default=True)


def create_app(
    repo_root: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> FastAPI:
    cfg: StudioConfig = load_config(repo_root=repo_root, data_dir=data_dir)
    db = StudioDB(cfg.db_path)
    jobs = JobManager(db=db, max_workers=2)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        jobs.attach_loop(asyncio.get_running_loop())
        try:
            yield
        finally:
            jobs.shutdown()

    app = FastAPI(title="Ramen Showtime Studio", version="1.0.0", lifespan=lifespan)
    app.state.cfg = cfg
    app.state.db = db
    app.state.jobs = jobs

    # ---- Health, Toolchain & Libraries ----

    @app.get("/api/health")
    def api_health() -> Dict[str, Any]:
        return {"status": "ok", "app": "ramen-showtime-studio", "version": "1.0.0"}

    @app.get("/api/toolchain")
    def api_toolchain() -> Dict[str, Any]:
        info = probe_toolchain(cfg)
        info["export_presets"] = [
            {
                "id": p.id,
                "label": p.label,
                "width": p.width,
                "height": p.height,
                "crf": p.crf,
            }
            for p in EXPORT_PRESETS.values()
        ]
        info["quality_ladders"] = [
            {
                "id": l.id,
                "label": l.label,
                "backend": l.backend,
                "width": l.width,
                "height": l.height,
                "spp": l.spp,
                "film": l.film,
                "denoise": l.denoise,
                "est_sec_per_frame_3090ti": l.est_sec_per_frame_3090ti,
            }
            for l in QUALITY_LADDERS.values()
        ]
        return info

    @app.get("/api/libraries")
    def api_libraries() -> Dict[str, Any]:
        return {
            "rulebooks": list(RULEBOOKS.values()),
            "materials": MATERIAL_PRESETS,
            "lighting_rigs": list(LIGHTING_RIGS.values()),
            "camera_presets": [
                {"id": k, "label": v["label"]} for k, v in CAMERA_PRESETS.items()
            ],
            "quality_ladders": [
                {
                    "id": l.id,
                    "label": l.label,
                    "backend": l.backend,
                    "width": l.width,
                    "height": l.height,
                    "spp": l.spp,
                    "est_sec_per_frame_3090ti": l.est_sec_per_frame_3090ti,
                }
                for l in QUALITY_LADDERS.values()
            ],
            "audio_library": list_audio_library(cfg.audio_dir),
            "hero_assets": list_hero_assets(cfg.renderer_dir, uploaded_meshes=db.list_mesh_assets()),
            "color_grades": list_color_grades(),
            "prompt_templates": list_prompt_templates(cfg.repo_root),
            "custom_materials": db.list_custom_materials(),
        }

    # ---- Phase 3: AI Director & Shot Compiler ----

    @app.post("/api/director/storyboard")
    def api_generate_storyboard(req: StoryboardRequest) -> Dict[str, Any]:
        fps = req.fps if req.fps in (24, 30, 60) else 24
        sb = generate_storyboard(
            prompt=req.prompt,
            rulebook_id=req.rulebook,
            fps=fps,
            total_duration=req.total_duration,
        )
        total_frames = sum(
            max(2, int(round(int(s.get("fps") or fps) * float(s.get("duration") or 3.0))))
            for s in sb["shots"]
        )
        sb["budgets"] = {
            lid: estimate_render_budget(total_frames, lid)
            for lid in QUALITY_LADDERS
        }
        return {"storyboard": sb}

    @app.post("/api/director/compile-shot")
    def api_compile_shot(req: CompileShotRequest) -> Dict[str, Any]:
        ladder = QUALITY_LADDERS.get(req.ladder, QUALITY_LADDERS["pbrt_prod_1080p"])
        shot = req.shot
        shot_id = _safe_filename(str(shot.get("id") or f"shot_{uuid.uuid4().hex[:6]}"))
        out_dir = cfg.jobs_dir / f"compiled_{shot_id}"
        try:
            custom_mesh_path = None
            ha = str(shot.get("hero_asset") or "")
            if ha.startswith("custom_mesh:"):
                a = db.get_asset(ha.split(":", 1)[1])
                if a and Path(a["stored_path"]).is_file():
                    custom_mesh_path = Path(a["stored_path"])
            compiled = compile_shot_sequence(
                cfg=cfg,
                shot=shot,
                out_dir=out_dir,
                width=ladder.width,
                height=ladder.height,
                spp=ladder.spp,
                film=ladder.film,
                custom_materials=db.list_custom_materials(),
                custom_mesh_path=custom_mesh_path,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        compiled["budget"] = estimate_render_budget(compiled["total_frames"], ladder.id)
        return {"compiled": compiled}

    # ---- Projects CRUD ----

    @app.get("/api/projects")
    def api_list_projects() -> Dict[str, Any]:
        return {"projects": db.list_projects()}

    @app.post("/api/projects")
    def api_create_project(payload: ProjectPayload) -> Dict[str, Any]:
        fps = payload.fps if payload.fps in (24, 30, 60) else 30
        proj = db.create_project(title=payload.title, fps=fps, data=payload.data)
        return {"project": proj}

    @app.get("/api/projects/{project_id}")
    def api_get_project(project_id: str) -> Dict[str, Any]:
        proj = db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"project": proj, "assets": db.list_assets(project_id)}

    @app.put("/api/projects/{project_id}")
    def api_update_project(project_id: str, payload: ProjectPayload) -> Dict[str, Any]:
        fps = payload.fps if payload.fps in (24, 30, 60) else 30
        proj = db.update_project(project_id, title=payload.title, fps=fps, data=payload.data)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"project": proj}

    @app.delete("/api/projects/{project_id}")
    def api_delete_project(project_id: str) -> Dict[str, Any]:
        if not db.delete_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return {"deleted": True, "id": project_id}

    # ---- Project Assets (Media + 3D Meshes) ----

    @app.get("/api/projects/{project_id}/assets")
    def api_list_assets(project_id: str) -> Dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return {"assets": db.list_assets(project_id)}

    @app.post("/api/projects/{project_id}/assets")
    async def api_upload_asset(project_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        orig_name = Path(file.filename or "upload.bin").name
        safe_name = _safe_filename(orig_name)
        proj_dir = cfg.assets_dir / project_id
        proj_dir.mkdir(parents=True, exist_ok=True)
        dest = proj_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"

        contents = await file.read()
        dest.write_bytes(contents)

        try:
            meta = probe_media(dest)
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=f"Unreadable media file: {exc}") from exc

        asset = db.add_asset(
            project_id=project_id,
            file_name=orig_name,
            kind=meta["kind"],
            stored_path=str(dest),
            duration=meta["duration"],
            width=meta["width"],
            height=meta["height"],
            has_audio=meta["has_audio"],
            size_bytes=dest.stat().st_size,
        )
        return {"asset": asset}

    @app.post("/api/projects/{project_id}/import-mesh")
    async def api_import_mesh(project_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
        """Upload a .ply or .obj 3D mesh (converting .obj to PBRT-ready .ply)."""
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        orig_name = Path(file.filename or "mesh.obj").name
        ext = Path(orig_name).suffix.lower()
        if ext not in (".obj", ".ply"):
            raise HTTPException(status_code=400, detail="Only .obj and .ply 3D meshes are supported")
        proj_dir = cfg.assets_dir / project_id / "meshes"
        proj_dir.mkdir(parents=True, exist_ok=True)
        raw_dest = proj_dir / f"{uuid.uuid4().hex[:8]}_{_safe_filename(orig_name)}"
        raw_dest.write_bytes(await file.read())

        if ext == ".obj":
            ply_dest = raw_dest.with_suffix(".ply")
            try:
                stats = convert_obj_to_ply(raw_dest, ply_dest)
            except Exception as exc:
                raw_dest.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            final_path = ply_dest
            final_name = Path(orig_name).with_suffix(".ply").name
        else:
            final_path = raw_dest
            final_name = orig_name
            stats = {"ply_path": str(final_path)}

        asset = db.add_asset(
            project_id=project_id,
            file_name=final_name,
            kind="mesh",
            stored_path=str(final_path),
            duration=0.0,
            width=None,
            height=None,
            has_audio=False,
            size_bytes=final_path.stat().st_size,
        )
        return {"asset": asset, "mesh_info": stats}

    @app.post("/api/projects/{project_id}/import-repo-audio")
    def api_import_repo_audio(project_id: str) -> Dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        existing_names = {a["file_name"] for a in db.list_assets(project_id)}
        imported: List[Dict[str, Any]] = []
        proj_dir = cfg.assets_dir / project_id
        proj_dir.mkdir(parents=True, exist_ok=True)

        if cfg.audio_dir.is_dir():
            for src in sorted(cfg.audio_dir.iterdir()):
                if not src.is_file() or src.suffix.lower() not in (".mp3", ".wav", ".ogg", ".flac"):
                    continue
                if src.name in existing_names:
                    continue
                dest = proj_dir / f"{uuid.uuid4().hex[:8]}_{_safe_filename(src.name)}"
                shutil.copy2(src, dest)
                meta = probe_media(dest)
                asset = db.add_asset(
                    project_id=project_id,
                    file_name=src.name,
                    kind=meta["kind"],
                    stored_path=str(dest),
                    duration=meta["duration"],
                    width=meta["width"],
                    height=meta["height"],
                    has_audio=meta["has_audio"],
                    size_bytes=dest.stat().st_size,
                )
                imported.append(asset)
        return {"imported": imported, "assets": db.list_assets(project_id)}

    @app.get("/api/assets/{asset_id}/file")
    def api_get_asset_file(asset_id: str) -> FileResponse:
        asset = db.get_asset(asset_id)
        if not asset:
            raise HTTPException(status_code=404, detail="Asset not found")
        path = Path(asset["stored_path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Asset file missing on disk")
        return FileResponse(path, filename=asset["file_name"])

    # ---- Rendering & Jobs ----

    @app.post("/api/projects/{project_id}/render-storyboard")
    def api_render_storyboard(project_id: str, req: RenderStoryboardRequest) -> Dict[str, Any]:
        """Render every shot in a storyboard and assemble a ready-to-edit project timeline."""
        proj = db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        sb = req.storyboard
        shots = list(sb.get("shots") or [])
        if not shots:
            raise HTTPException(status_code=400, detail="Storyboard contains no shots")
        ladder_id = req.ladder if req.ladder in QUALITY_LADDERS else "previz_3d_fast"

        def _run_storyboard(cb):
            n = len(shots)
            fps = int(sb.get("fps") or proj["fps"] or 24)
            timeline_clips: List[Dict[str, Any]] = []
            rendered_shots: List[Dict[str, Any]] = []
            cursor = 0.0

            # Ensure repo SFX are registered if requested
            sfx_assets_by_name: Dict[str, Dict[str, Any]] = {}
            if req.include_sfx:
                api_import_repo_audio(project_id)
                for a in db.list_assets(project_id):
                    if a["kind"] == "audio":
                        sfx_assets_by_name[a["file_name"]] = a

            for idx, shot in enumerate(shots):
                def _sub_cb(pct: float, msg: str, _i=idx):
                    cb((_i + pct) / max(1, n), f"Shot {_i + 1}/{n}: {msg}")

                out_name = f"{_safe_filename(shot.get('id', f'shot_{idx+1}'))}_{ladder_id}.mp4"
                out_mp4 = cfg.assets_dir / project_id / out_name
                res = render_shot_clip(
                    cfg=cfg,
                    shot=shot,
                    output_mp4=out_mp4,
                    ladder_id=ladder_id,
                    progress_cb=_sub_cb,
                )
                meta = probe_media(out_mp4)
                asset = db.add_asset(
                    project_id=project_id,
                    file_name=out_name,
                    kind="video",
                    stored_path=str(out_mp4),
                    duration=meta["duration"],
                    width=meta["width"],
                    height=meta["height"],
                    has_audio=meta["has_audio"],
                    size_bytes=out_mp4.stat().st_size,
                )
                dur = meta["duration"] or float(shot.get("duration") or 3.0)
                timeline_clips.append(
                    {
                        "id": f"clip-v1-{idx + 1}-{uuid.uuid4().hex[:5]}",
                        "track": "V1",
                        "name": shot.get("name") or f"Shot {idx + 1}",
                        "kind": "video",
                        "fileName": asset["file_name"],
                        "sourceDuration": dur,
                        "in": 0.0,
                        "out": dur,
                        "start": round(cursor, 3),
                        "gainDb": 0.0,
                        "fadeIn": 0.0,
                        "fadeOut": 0.0,
                        "pan": 0.0,
                        "muted": False,
                        "solo": False,
                        "offsetMs": 0,
                        "placeholder": False,
                    }
                )

                # Attach matched SFX cues onto A1/A2
                for cue_i, cue_name in enumerate(shot.get("sfx_cues") or []):
                    sfx_a = sfx_assets_by_name.get(cue_name)
                    if not sfx_a:
                        continue
                    sfx_dur = min(dur, float(sfx_a["duration"] or dur))
                    if sfx_dur <= 0.1:
                        continue
                    timeline_clips.append(
                        {
                            "id": f"clip-sfx-{idx + 1}-{cue_i}-{uuid.uuid4().hex[:5]}",
                            "track": "A2" if "rooster" in cue_name else "A1",
                            "name": cue_name,
                            "kind": "audio",
                            "fileName": sfx_a["file_name"],
                            "sourceDuration": float(sfx_a["duration"]),
                            "in": 0.5 if "forge" in cue_name and sfx_a["duration"] > 2.0 else 0.0,
                            "out": min(
                                float(sfx_a["duration"]),
                                (0.5 if "forge" in cue_name and sfx_a["duration"] > 2.0 else 0.0) + sfx_dur,
                            ),
                            "start": round(cursor, 3),
                            "gainDb": -8.0 if "forge" in cue_name else -2.0,
                            "fadeIn": 0.25,
                            "fadeOut": 0.35,
                            "pan": 0.0,
                            "muted": False,
                            "solo": False,
                            "offsetMs": 0,
                            "placeholder": False,
                        }
                    )

                rendered_shots.append(res)
                cursor += dur

            # Save assembled timeline straight into the project
            new_project_data = {
                "app": "ramen-show-time",
                "version": 1,
                "title": proj["title"],
                "fps": fps,
                "markers": [
                    {"id": f"m-{i + 1}", "time": round(float(s.get("start", 0.0)), 3)}
                    for i, s in enumerate(shots)
                ],
                "clips": timeline_clips,
            }
            db.update_project(project_id, title=proj["title"], fps=fps, data=new_project_data)
            cb(1.0, f"Assembled {len(rendered_shots)} shots onto timeline")
            return {
                "project_id": project_id,
                "ladder": ladder_id,
                "shots_rendered": len(rendered_shots),
                "total_duration": round(cursor, 2),
                "shots": rendered_shots,
            }

        job = jobs.submit(
            kind="storyboard_render",
            project_id=project_id,
            params={"ladder": ladder_id, "shot_count": len(shots)},
            fn=_run_storyboard,
        )
        return {"job": job}

    @app.post("/api/projects/{project_id}/render")
    def api_render_timeline(project_id: str, req: RenderRequest) -> Dict[str, Any]:
        proj = db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        preset_id = req.preset if req.preset in EXPORT_PRESETS else "master_1080p"
        assets = db.list_assets(project_id)
        slug = _safe_filename(req.output_name or f"{proj['title']}_{preset_id}")
        if not slug.lower().endswith(".mp4"):
            slug = f"{slug}_{uuid.uuid4().hex[:6]}.mp4"
        out_path = cfg.renders_dir / slug

        job = jobs.submit(
            kind="timeline_render",
            project_id=project_id,
            params={"preset": preset_id, "output_name": slug},
            fn=lambda cb: render_project_to_mp4(
                project=proj["data"],
                assets=assets,
                output_path=out_path,
                preset_id=preset_id,
                grade_id=req.grade if req.grade in COLOR_GRADES else "none",
                loudnorm=req.loudnorm,
                master_fade_sec=req.master_fade_sec,
                progress_cb=cb,
            ),
        )
        return {"job": job}

    @app.post("/api/projects/{project_id}/pbrt-proof")
    def api_pbrt_proof(project_id: str, req: PbrtProofRequest) -> Dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        scene_name = Path(req.scene_name).name
        job = jobs.submit(
            kind="pbrt_proof",
            project_id=project_id,
            params={"scene_name": scene_name, "spp": req.spp},
            fn=lambda cb: run_pbrt_proof_check(
                cfg=cfg,
                scene_name=scene_name,
                spp=req.spp,
                progress_cb=cb,
            ),
        )
        return {"job": job}


    @app.post("/api/director/render-frame")
    def api_render_lookdev_frame(req: LookdevFrameRequest) -> Dict[str, Any]:
        out_name = f"lookdev_{_safe_filename(str(req.shot.get('id', 'shot')))}_f{req.frame_index:04d}_{uuid.uuid4().hex[:5]}.png"
        out_png = cfg.renders_dir / out_name
        try:
            res = render_single_lookdev_frame(
                cfg=cfg,
                shot=req.shot,
                frame_index=req.frame_index,
                output_png=out_png,
                spp=req.spp,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res["url"] = f"/api/renders/{out_name}"
        return {"lookdev": res}

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(job_id: str) -> Dict[str, Any]:
        job = jobs.cancel(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"job": job}


    # ---- v1.2 Telemetry, Materials, Storyboards, Contact Sheet & 3090 Ti Bundle ----

    @app.get("/api/telemetry")
    def api_telemetry() -> Dict[str, Any]:
        return {"telemetry": get_live_telemetry(cfg)}

    @app.post("/api/telemetry/benchmark")
    def api_benchmark() -> Dict[str, Any]:
        return {"benchmark": run_hardware_benchmark(cfg)}

    @app.get("/api/materials")
    def api_list_materials() -> Dict[str, Any]:
        merged = dict(MATERIAL_PRESETS)
        merged.update(db.list_custom_materials())
        return {"builtin": MATERIAL_PRESETS, "custom": db.list_custom_materials(), "all": merged}

    @app.post("/api/materials")
    def api_save_material(req: CustomMaterialRequest) -> Dict[str, Any]:
        allowed_types = {"diffuse", "coateddiffuse", "conductor", "dielectric", "subsurface"}
        if req.type not in allowed_types:
            raise HTTPException(status_code=400, detail=f"Unsupported PBRT material type: {req.type}")
        if len(req.reflectance) != 3 or any(c < 0.0 or c > 1.0 for c in req.reflectance):
            raise HTTPException(status_code=400, detail="reflectance must be 3 floats in [0, 1]")
        mat: Dict[str, Any] = {"type": req.type}
        if req.type != "dielectric":
            mat["reflectance"] = [round(float(c), 4) for c in req.reflectance]
        if req.type != "diffuse" and req.roughness is not None:
            if req.roughness < 0.0 or req.roughness > 1.0:
                raise HTTPException(status_code=400, detail="roughness must be in [0, 1]")
            mat["roughness"] = round(float(req.roughness), 4)
        if req.type in ("coateddiffuse", "dielectric", "subsurface") and req.eta is not None:
            if req.eta <= 0.0:
                raise HTTPException(status_code=400, detail="eta must be > 0")
            mat["eta"] = round(float(req.eta), 4)
        clean_name = _safe_filename(req.name)
        saved = db.upsert_custom_material(clean_name, mat)
        return {"saved": saved, "custom": db.list_custom_materials()}

    @app.delete("/api/materials/{name}")
    def api_delete_material(name: str) -> Dict[str, Any]:
        if not db.delete_custom_material(name):
            raise HTTPException(status_code=404, detail="Custom material not found")
        return {"deleted": True, "name": name}

    @app.get("/api/storyboards")
    def api_list_storyboards() -> Dict[str, Any]:
        return {"storyboards": db.list_storyboards()}

    @app.post("/api/storyboards")
    def api_save_storyboard(req: SaveStoryboardRequest) -> Dict[str, Any]:
        saved = db.save_storyboard(title=req.title, prompt=req.prompt, storyboard=req.storyboard)
        return {"saved": saved}

    @app.get("/api/storyboards/{sb_id}")
    def api_get_storyboard(sb_id: str) -> Dict[str, Any]:
        sb = db.get_storyboard(sb_id)
        if not sb:
            raise HTTPException(status_code=404, detail="Saved storyboard not found")
        return sb

    @app.delete("/api/storyboards/{sb_id}")
    def api_delete_storyboard(sb_id: str) -> Dict[str, Any]:
        if not db.delete_storyboard(sb_id):
            raise HTTPException(status_code=404, detail="Saved storyboard not found")
        return {"deleted": True, "id": sb_id}

    @app.post("/api/director/contact-sheet")
    def api_contact_sheet(req: ContactSheetRequest) -> Dict[str, Any]:
        out_name = f"sheet_{_safe_filename(str(req.shot.get('id', 'shot')))}_{uuid.uuid4().hex[:5]}.png"
        out_png = cfg.renders_dir / out_name
        try:
            res = generate_contact_sheet(cfg=cfg, shot=req.shot, output_png=out_png, spp=req.spp)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res["url"] = f"/api/renders/{out_name}"
        return {"contact_sheet": res}

    @app.post("/api/director/export-3090ti-bundle")
    def api_export_3090ti_bundle(req: ExportBundleRequest) -> Dict[str, Any]:
        out_name = f"ramen_3090ti_bundle_{req.ladder}_{uuid.uuid4().hex[:6]}.zip"
        out_zip = cfg.renders_dir / out_name
        try:
            res = export_portable_3090ti_bundle(
                cfg=cfg,
                storyboard=req.storyboard,
                ladder_id=req.ladder,
                out_zip=out_zip,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res["url"] = f"/api/renders/{out_name}"
        return {"bundle": res}

    @app.get("/api/jobs")
    def api_list_jobs(project_id: Optional[str] = None, limit: int = 30) -> Dict[str, Any]:
        return {"jobs": db.list_jobs(project_id=project_id, limit=limit)}


    @app.post("/api/projects/{project_id}/clone")
    def api_clone_project(project_id: str) -> Dict[str, Any]:
        orig = db.get_project(project_id)
        if not orig:
            raise HTTPException(status_code=404, detail="Project not found")
        new_title = f"{orig['title']} (Copy)"
        cloned_data = dict(orig["data"])
        cloned_data["title"] = new_title
        cloned = db.create_project(title=new_title, fps=orig["fps"], data=cloned_data)
        for a in db.list_assets(project_id):
            db.add_asset(
                project_id=cloned["id"],
                file_name=a["file_name"],
                kind=a["kind"],
                stored_path=a["stored_path"],
                duration=a["duration"],
                width=a["width"],
                height=a["height"],
                has_audio=a["has_audio"],
                size_bytes=a["size_bytes"],
            )
        return {"project": cloned}

    @app.delete("/api/assets/{asset_id}")
    def api_delete_asset(asset_id: str) -> Dict[str, Any]:
        deleted = db.delete_asset(asset_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Asset not found")
        return {"deleted": True, "id": asset_id, "file_name": deleted["file_name"]}

    @app.get("/api/jobs/{job_id}/frames")
    def api_list_job_frames(job_id: str) -> Dict[str, Any]:
        if not db.get_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found")
        return {"frames": db.list_job_frames(job_id)}

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {"job": job}

    @app.get("/api/renders/{filename}")
    def api_get_render(filename: str) -> FileResponse:
        safe = Path(filename).name
        target = (cfg.renders_dir / safe).resolve()
        if target.parent != cfg.renders_dir.resolve() or not target.is_file():
            raise HTTPException(status_code=404, detail="Render output not found")
        return FileResponse(target, filename=safe)

    @app.websocket("/ws/jobs")
    async def ws_jobs(ws: WebSocket) -> None:
        await jobs.connect(ws)
        try:
            await ws.send_json({"type": "snapshot", "jobs": db.list_jobs(limit=20)})
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            jobs.disconnect(ws)

    # ---- Static frontend (app/) ----

    if cfg.app_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(cfg.app_dir), html=True), name="frontend")

    return app


app = create_app()
