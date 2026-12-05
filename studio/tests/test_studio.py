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


if __name__ == "__main__":
    unittest.main()
