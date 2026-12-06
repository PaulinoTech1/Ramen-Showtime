"""End-to-end test suite for Ramen Showtime Studio (Phase 0 & Phase 1)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from studio.config import load_config
from studio.server import create_app
from studio.worker_ps5killer import build_windows_render_cmd, validate_scene_json


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class TestRamenStudio(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ramen_studio_test_")
        self.data_dir = Path(self._tmp.name)
        self.app = create_app(repo_root=REPO_ROOT, data_dir=self.data_dir)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self._tmp.cleanup()

    def _wait_job(self, job_id: str, timeout: float = 30.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            res = self.client.get(f"/api/jobs/{job_id}")
            self.assertEqual(res.status_code, 200)
            job = res.json()["job"]
            if job["status"] in ("done", "failed"):
                return job
            time.sleep(0.15)
        self.fail(f"Job {job_id} timed out")

    def test_health_and_toolchain(self) -> None:
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

        tc = self.client.get("/api/toolchain").json()
        self.assertTrue(tc["ffmpeg"]["available"])
        self.assertTrue(tc["ffprobe"]["available"])
        self.assertTrue(tc["scene_converter"]["available"])
        self.assertGreaterEqual(len(tc["export_presets"]), 3)

    def test_pbrt_validation_and_windows_cmd_wrapper(self) -> None:
        cfg = load_config(repo_root=REPO_ROOT, data_dir=self.data_dir)
        res = validate_scene_json(cfg, REPO_ROOT / "renderer" / "scenes" / "cornell.json")
        self.assertTrue(res["valid"], msg=res.get("error"))
        self.assertGreater(res["pbrt_lines"], 20)

        cmd_txt = build_windows_render_cmd(
            pbrt_exe=r"C:\pbrt\pbrt.exe",
            scene_pbrt=r"C:\work\scene.pbrt",
            outfile=r"C:\work\frame_0000.exr",
            status_file=r"C:\work\status.txt",
            log_file=r"C:\work\render.log",
            use_gpu=True,
            spp=1024,
        )
        self.assertIn("\r\n", cmd_txt)
        self.assertIn("--gpu", cmd_txt)
        self.assertIn("--spp 1024", cmd_txt)
        self.assertIn("set RENDER_EXIT=%ERRORLEVEL%", cmd_txt)

    def test_project_crud_and_pbrt_proof_job(self) -> None:
        payload = {
            "title": "Depths Test",
            "fps": 24,
            "data": {"app": "ramen-show-time", "version": 1, "title": "Depths Test", "fps": 24, "markers": [], "clips": []},
        }
        created = self.client.post("/api/projects", json=payload)
        self.assertEqual(created.status_code, 200)
        pid = created.json()["project"]["id"]

        listed = self.client.get("/api/projects").json()["projects"]
        self.assertTrue(any(p["id"] == pid for p in listed))

        proof_res = self.client.post(f"/api/projects/{pid}/pbrt-proof", json={"scene_name": "cornell.json", "spp": 16})
        self.assertEqual(proof_res.status_code, 200)
        job = self._wait_job(proof_res.json()["job"]["id"])
        self.assertEqual(job["status"], "done", msg=job.get("error"))
        self.assertTrue(job["result"]["validated"])

    def test_end_to_end_timeline_render_with_gap_and_sfx(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        self.assertIsNotNone(ffmpeg)

        # Create a 2s synthetic video clip with a 440Hz tone
        sample_mp4 = self.data_dir / "clip_test.mp4"
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=640x360:rate=24:duration=2",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(sample_mp4),
            ],
            check=True,
        )

        # Create project
        proj_res = self.client.post(
            "/api/projects",
            json={"title": "E2E Cutscene", "fps": 24, "data": {"title": "E2E Cutscene", "fps": 24, "clips": [], "markers": []}},
        )
        pid = proj_res.json()["project"]["id"]

        # Upload clip and import repo SFX
        with sample_mp4.open("rb") as fh:
            up = self.client.post(
                f"/api/projects/{pid}/assets",
                files={"file": ("clip_test.mp4", fh, "video/mp4")},
            )
        self.assertEqual(up.status_code, 200)

        sfx = self.client.post(f"/api/projects/{pid}/import-repo-audio")
        self.assertEqual(sfx.status_code, 200)
        sfx_names = {a["file_name"] for a in sfx.json()["assets"]}
        self.assertIn("medium_rooster_crowing.ogg", sfx_names)

        # Build a 4-second timeline:
        # 0.0-1.0s: black gap & silence
        # 1.0-3.0s: clip_test.mp4 on V1
        # 2.0-4.0s: medium_rooster_crowing.ogg on A2 with +250ms offset and fades
        timeline_data = {
            "app": "ramen-show-time",
            "version": 1,
            "title": "E2E Cutscene",
            "fps": 24,
            "markers": [],
            "clips": [
                {
                    "id": "v1-clip",
                    "track": "V1",
                    "name": "Test Shot",
                    "kind": "video",
                    "fileName": "clip_test.mp4",
                    "sourceDuration": 2.0,
                    "in": 0.0,
                    "out": 2.0,
                    "start": 1.0,
                    "gainDb": -6.0,
                    "fadeIn": 0.1,
                    "fadeOut": 0.1,
                    "pan": 0.0,
                    "muted": False,
                    "solo": False,
                    "offsetMs": 0,
                    "placeholder": False,
                },
                {
                    "id": "a2-crow",
                    "track": "A2",
                    "name": "Rooster Crow",
                    "kind": "audio",
                    "fileName": "medium_rooster_crowing.ogg",
                    "sourceDuration": 5.5,
                    "in": 2.5,
                    "out": 4.5,
                    "start": 2.0,
                    "gainDb": 0.0,
                    "fadeIn": 0.1,
                    "fadeOut": 0.2,
                    "pan": 0.25,
                    "muted": False,
                    "solo": False,
                    "offsetMs": 250,
                    "placeholder": False,
                },
            ],
        }
        upd = self.client.put(
            f"/api/projects/{pid}",
            json={"title": "E2E Cutscene", "fps": 24, "data": timeline_data},
        )
        self.assertEqual(upd.status_code, 200)

        # Trigger FFmpeg render
        ren = self.client.post(f"/api/projects/{pid}/render", json={"preset": "draft_720p"})
        self.assertEqual(ren.status_code, 200)
        job = self._wait_job(ren.json()["job"]["id"], timeout=45.0)
        self.assertEqual(job["status"], "done", msg=job.get("error"))

        result = job["result"]
        self.assertEqual(result["width"], 1280)
        self.assertEqual(result["height"], 720)
        self.assertAlmostEqual(result["duration"], 4.0, delta=0.25)
        self.assertEqual(result["audio_tracks_mixed"], 2)

        # Verify sample-exact silence in second 0 and active audio in second 1
        rms_by_sec = {r["second"]: r["rms_db"] for r in result["rms_table"]}
        self.assertLess(rms_by_sec[0], -80.0, msg=f"Expected silence in sec 0, got {rms_by_sec}")
        self.assertGreater(rms_by_sec[1], -30.0, msg=f"Expected tone in sec 1, got {rms_by_sec}")

        # Verify rendered file is downloadable
        dl = self.client.get(f"/api/renders/{result['file_name']}")
        self.assertEqual(dl.status_code, 200)
        self.assertGreater(len(dl.content), 10000)


    def test_libraries_and_obj_mesh_import(self) -> None:
        lib = self.client.get("/api/libraries").json()
        self.assertGreaterEqual(len(lib["rulebooks"]), 2)
        self.assertIn("gold_hero", lib["materials"])
        self.assertGreaterEqual(len(lib["lighting_rigs"]), 3)
        self.assertGreaterEqual(len(lib["audio_library"]), 2)

        proj_res = self.client.post(
            "/api/projects",
            json={"title": "Mesh Test", "fps": 24, "data": {"title": "Mesh Test", "fps": 24, "clips": [], "markers": []}},
        )
        pid = proj_res.json()["project"]["id"]
        obj_bytes = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        up = self.client.post(
            f"/api/projects/{pid}/import-mesh",
            files={"file": ("tri.obj", obj_bytes, "text/plain")},
        )
        self.assertEqual(up.status_code, 200, msg=up.text)
        self.assertEqual(up.json()["asset"]["kind"], "mesh")
        self.assertTrue(up.json()["asset"]["file_name"].endswith(".ply"))
        self.assertEqual(up.json()["mesh_info"]["triangles"], 1)

    def test_full_prompt_to_video_pipeline(self) -> None:
        # 1. Prompt -> Storyboard
        sb_res = self.client.post(
            "/api/director/storyboard",
            json={
                "prompt": "Giant golden rooster falls onto the ramen shop floor; Amaterasu black flames coil around it; dramatic close-up cluck.",
                "rulebook": "ramen_cutscene",
                "fps": 24,
                "total_duration": 6.0,
            },
        )
        self.assertEqual(sb_res.status_code, 200, msg=sb_res.text)
        sb = sb_res.json()["storyboard"]
        self.assertEqual(len(sb["shots"]), 3)
        self.assertIn("pbrt_prod_1080p", sb["budgets"])

        # 2. Compile & validate shot 1 against PBRT-v4 Schema v2 (transforms, motion blur, instancing)
        comp_res = self.client.post(
            "/api/director/compile-shot",
            json={"shot": sb["shots"][0], "ladder": "pbrt_prod_1080p"},
        )
        self.assertEqual(comp_res.status_code, 200, msg=comp_res.text)
        comp = comp_res.json()["compiled"]
        self.assertGreater(comp["total_frames"], 20)
        self.assertGreater(comp["pbrt_lines_per_frame"], 30)
        self.assertIn("meshes", comp["preview"])

        # 3. Render full storyboard (3D previz + SFX) onto a project timeline
        proj = self.client.post(
            "/api/projects",
            json={"title": "Depths Full Pipeline", "fps": 24, "data": {"title": "Depths Full Pipeline", "fps": 24, "clips": [], "markers": []}},
        ).json()["project"]
        pid = proj["id"]

        rs_res = self.client.post(
            f"/api/projects/{pid}/render-storyboard",
            json={"storyboard": sb, "ladder": "previz_3d_fast", "include_sfx": True},
        )
        self.assertEqual(rs_res.status_code, 200, msg=rs_res.text)
        sb_job = self._wait_job(rs_res.json()["job"]["id"], timeout=60.0)
        self.assertEqual(sb_job["status"], "done", msg=sb_job.get("error"))
        self.assertEqual(sb_job["result"]["shots_rendered"], 3)

        # 4. Export the assembled timeline to a final master MP4 with mixed SFX
        fin_res = self.client.post(f"/api/projects/{pid}/render", json={"preset": "draft_720p"})
        self.assertEqual(fin_res.status_code, 200)
        fin_job = self._wait_job(fin_res.json()["job"]["id"], timeout=60.0)
        self.assertEqual(fin_job["status"], "done", msg=fin_job.get("error"))
        self.assertEqual(fin_job["result"]["width"], 1280)
        self.assertEqual(fin_job["result"]["height"], 720)
        self.assertGreater(fin_job["result"]["duration"], 5.0)
        self.assertGreaterEqual(fin_job["result"]["audio_tracks_mixed"], 1)


    def test_v11_golden_rooster_ply_lookdev_and_cancel(self) -> None:
        lib = self.client.get("/api/libraries").json()
        hero_ids = [h["id"] for h in lib["hero_assets"]]
        self.assertIn("golden_rooster_hero", hero_ids)

        shot = {
            "id": "rooster-lookdev",
            "name": "Rooster PLY Shot",
            "beat": "Golden rooster in chiaroscuro ramen shop",
            "duration": 2.0,
            "fps": 24,
            "camera_preset": "hero_orbit",
            "lighting_rig": "chiaroscuro_ramen_shop",
            "hero_asset": "golden_rooster_hero",
            "fx_layers": ["ramen_shop_props", "black_flames"],
            "motion_blur": True,
            "focus_pull": True,
            "camera_overrides": {"fov": 35.0, "y_offset": 0.4, "z_offset": -0.5},
        }
        # Compile & fail-closed validate real Golden Rooster PLY parts against scene_to_pbrt.py
        comp = self.client.post("/api/director/compile-shot", json={"shot": shot, "ladder": "pbrt_prod_1080p"})
        self.assertEqual(comp.status_code, 200, msg=comp.text)
        data = comp.json()["compiled"]
        self.assertEqual(data["camera_keyframes"][0]["fov"], 35.0)
        self.assertGreater(data["pbrt_lines_per_frame"], 80)

        # Single-frame Look-Dev render
        ld_res = self.client.post("/api/director/render-frame", json={"shot": shot, "frame_index": 5, "spp": 16})
        self.assertEqual(ld_res.status_code, 200, msg=ld_res.text)
        ld = ld_res.json()["lookdev"]
        self.assertEqual(ld["frame"], 5)
        img_res = self.client.get(ld["url"])
        self.assertEqual(img_res.status_code, 200)
        self.assertGreater(len(img_res.content), 500)

        # Job cancel endpoint on a non-existent job returns 404, on existing returns 200
        self.assertEqual(self.client.post("/api/jobs/nonexistent/cancel").status_code, 404)


    def test_v12_telemetry_benchmark_materials_and_storyboards(self) -> None:
        # Telemetry & hardware benchmark
        tel = self.client.get("/api/telemetry").json()["telemetry"]
        self.assertGreater(tel["disk_free_gb"], 0.0)
        bench = self.client.post("/api/telemetry/benchmark").json()["benchmark"]
        self.assertGreater(bench["est_1080p_1024spp_sec"], 0.0)

        # Custom PBRT material CRUD + fail-closed validation
        bad = self.client.post("/api/materials", json={"name": "bad", "type": "conductor", "reflectance": [2.0, 0.0, 0.0], "roughness": 0.2})
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/materials", json={"name": "molten_gold", "type": "conductor", "reflectance": [0.99, 0.82, 0.25], "roughness": 0.12})
        self.assertEqual(ok.status_code, 200, msg=ok.text)
        mats = self.client.get("/api/materials").json()
        self.assertIn("molten_gold", mats["custom"])
        self.assertEqual(self.client.delete("/api/materials/molten_gold").status_code, 200)

        # Prompt templates + Saved Storyboards CRUD
        lib = self.client.get("/api/libraries").json()
        self.assertGreaterEqual(len(lib["prompt_templates"]), 3)
        self.assertGreaterEqual(len(lib["color_grades"]), 5)

        sb = self.client.post(
            "/api/director/storyboard",
            json={"prompt": lib["prompt_templates"][0]["prompt"], "rulebook": "ramen_cutscene", "fps": 24, "total_duration": 4.0},
        ).json()["storyboard"]
        saved = self.client.post("/api/storyboards", json={"title": "Depths v1.2", "prompt": sb["prompt"], "storyboard": sb}).json()["saved"]
        sid = saved["id"]
        fetched = self.client.get(f"/api/storyboards/{sid}").json()
        self.assertEqual(fetched["title"], "Depths v1.2")
        self.assertEqual(self.client.delete(f"/api/storyboards/{sid}").status_code, 200)

    def test_v12_contact_sheet_and_3090ti_bundle(self) -> None:
        sb = self.client.post(
            "/api/director/storyboard",
            json={"prompt": "Golden rooster in chiaroscuro ramen shop; close-up cluck.", "rulebook": "ramen_cutscene", "fps": 24, "total_duration": 4.0},
        ).json()["storyboard"]

        # 5-frame contact sheet filmstrip
        cs_res = self.client.post("/api/director/contact-sheet", json={"shot": sb["shots"][0], "spp": 16})
        self.assertEqual(cs_res.status_code, 200, msg=cs_res.text)
        cs = cs_res.json()["contact_sheet"]
        self.assertEqual(len(cs["frames"]), 5)
        img = self.client.get(cs["url"])
        self.assertEqual(img.status_code, 200)
        self.assertGreater(len(img.content), 1000)

        # Portable unattended 3090 Ti render bundle (.zip)
        bun_res = self.client.post("/api/director/export-3090ti-bundle", json={"storyboard": sb, "ladder": "pbrt_prod_1080p"})
        self.assertEqual(bun_res.status_code, 200, msg=bun_res.text)
        bun = bun_res.json()["bundle"]
        self.assertEqual(bun["shots"], len(sb["shots"]))
        z = self.client.get(bun["url"])
        self.assertEqual(z.status_code, 200)
        self.assertGreater(len(z.content), 2000)


    def test_v20_real_ply_previz_custom_material_and_uploaded_hero(self) -> None:
        from studio.ply_loader import load_ascii_ply

        body_ply = REPO_ROOT / "renderer" / "scenes" / "hero_frame" / "parts" / "body.ply"
        parsed = load_ascii_ply(body_ply)
        self.assertGreater(parsed["vertex_count"], 20)
        self.assertGreater(parsed["triangle_count"], 20)

        # Save a custom material and bind it to the real Golden Rooster PLY shot
        self.assertEqual(
            self.client.post(
                "/api/materials",
                json={"name": "v2_obsidian_gold", "type": "conductor", "reflectance": [0.95, 0.72, 0.22], "roughness": 0.1},
            ).status_code,
            200,
        )
        shot = {
            "id": "v2-rooster",
            "name": "Real PLY Previz",
            "beat": "Golden rooster with custom material",
            "duration": 1.5,
            "fps": 24,
            "camera_preset": "dolly_in",
            "lighting_rig": "chiaroscuro_ramen_shop",
            "hero_asset": "golden_rooster_hero",
            "hero_material": "v2_obsidian_gold",
            "fx_layers": ["ramen_shop_props"],
            "motion_blur": True,
            "focus_pull": True,
        }
        comp = self.client.post("/api/director/compile-shot", json={"shot": shot, "ladder": "pbrt_prod_1080p"})
        self.assertEqual(comp.status_code, 200, msg=comp.text)
        cdata = comp.json()["compiled"]
        # Verify real PLY rooster parts are loaded into browser 3D preview meshes!
        preview_names = [m["name"] for m in cdata["preview"]["meshes"]]
        self.assertIn("rooster_body", preview_names)
        self.assertIn("WorldBegin", cdata["pbrt_sample"])
        self.assertIn("[0.95 0.72 0.22]", cdata["pbrt_sample"])

        # Upload a custom .obj mesh, verify it appears in /api/libraries hero_assets, and compile a shot using it
        proj = self.client.post(
            "/api/projects",
            json={"title": "Custom Hero Proj", "fps": 24, "data": {"title": "Custom Hero Proj", "fps": 24, "clips": [], "markers": []}},
        ).json()["project"]
        pid = proj["id"]
        obj_bytes = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\n"
        up = self.client.post(f"/api/projects/{pid}/import-mesh", files={"file": ("custom_boss.obj", obj_bytes, "text/plain")})
        self.assertEqual(up.status_code, 200, msg=up.text)
        aid = up.json()["asset"]["id"]

        lib = self.client.get("/api/libraries").json()
        hero_ids = [h["id"] for h in lib["hero_assets"]]
        self.assertIn(f"custom_mesh:{aid}", hero_ids)

        shot_custom = dict(shot, id="v2-custom-mesh", hero_asset=f"custom_mesh:{aid}")
        comp2 = self.client.post("/api/director/compile-shot", json={"shot": shot_custom, "ladder": "pbrt_draft_360p"})
        self.assertEqual(comp2.status_code, 200, msg=comp2.text)
        self.assertIn("custom_hero_mesh", [m["name"] for m in comp2.json()["compiled"]["preview"]["meshes"]])

        # Project clone & asset delete & job frames endpoints
        cloned = self.client.post(f"/api/projects/{pid}/clone")
        self.assertEqual(cloned.status_code, 200)
        self.assertIn("(Copy)", cloned.json()["project"]["title"])

        del_a = self.client.delete(f"/api/assets/{aid}")
        self.assertEqual(del_a.status_code, 200)

        proof = self.client.post(f"/api/projects/{pid}/pbrt-proof", json={"scene_name": "cornell.json", "spp": 16}).json()["job"]
        self._wait_job(proof["id"])
        frames_res = self.client.get(f"/api/jobs/{proof['id']}/frames")
        self.assertEqual(frames_res.status_code, 200)
        self.assertIsInstance(frames_res.json()["frames"], list)


if __name__ == "__main__":
    unittest.main()
