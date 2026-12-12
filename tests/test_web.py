import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import create_app
from backend.schemas.projects import Action
from backend.services.uploads import REQUEST_LIMIT
from explicame.cli import DEMO_PROBLEM


class WebAppTests(unittest.TestCase):
    def setUp(self):
        local = patch.dict("os.environ", {"EXPLICAME_INTERPRETER": "local", "EXPLICAME_EDUCATOR": "local"})
        local.start()
        self.addCleanup(local.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(self.root)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create_project(self, prompt=DEMO_PROBLEM, **options):
        response = self.client.post("/api/projects", json={"prompt": prompt, **options})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), f"/api/projects/{response.json()['id']}"

    def test_startup_health_and_static_frontend(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})
        page = self.client.get("/")
        self.assertIn('lang="es-MX"', page.text)
        self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_create_list_and_retrieve_persist_across_restart(self):
        project, route = self.create_project(format="landscape")
        self.assertEqual(project["status"], "pending")
        with TestClient(create_app(self.root)) as restarted:
            summaries = restarted.get("/api/projects").json()
            self.assertEqual([entry["id"] for entry in summaries], [project["id"]])
            self.assertNotIn("prompt", summaries[0])
            self.assertEqual(restarted.get(route).json(), project)
            self.assertEqual(project["settings"]["format"], "landscape")

    def test_invalid_input_and_missing_project(self):
        for payload in ({"prompt": " "}, {"prompt": "a" * 4001}, {"prompt": DEMO_PROBLEM, "format": "wide"}):
            with self.subTest(payload=payload.keys()):
                self.assertEqual(self.client.post("/api/projects", json=payload).status_code, 422)
        self.assertEqual(self.client.get("/api/projects/00000000-0000-0000-0000-000000000000").status_code, 404)
        self.assertEqual(self.client.get("/api/projects/not-an-id").status_code, 422)

    def test_host_origin_and_request_size_checks(self):
        self.assertEqual(self.client.get("/api/health", headers={"Host": "otro.test"}).status_code, 400)
        self.assertEqual(
            self.client.post("/api/projects", json={"prompt": DEMO_PROBLEM},
                             headers={"Origin": "https://otro.test"}).status_code, 403,
        )
        self.assertEqual(
            self.client.post("/api/projects", headers={"Content-Length": str(REQUEST_LIMIT + 1)}).status_code, 413,
        )

    def test_valid_upload_gets_a_safe_name_and_stays_private(self):
        image = io.BytesIO()
        Image.new("RGB", (10, 10)).save(image, format="PNG")
        result = self.client.post("/api/projects", data={"prompt": DEMO_PROBLEM}, files={
            "materials": ("../../grafica.png", image.getvalue(), "image/png"),
        })
        self.assertEqual(result.status_code, 201, result.text)
        project = result.json()
        self.assertEqual(project["attachments"][0]["name"], "grafica.png")
        target, = (self.root / project["id"] / "references").iterdir()
        self.assertNotEqual(target.name, "grafica.png")
        self.assertEqual(target.read_bytes(), image.getvalue())
        self.assertNotIn(str(self.root), result.text)
        self.assertEqual(self.client.get("/static/" + target.name).status_code, 404)

    def post_form(self, data=None, files=None):
        # The same fields the creation page sends.
        fields = {"prompt": DEMO_PROBLEM, "audience": "students", "format": "vertical", "style": "visual",
                  "subject": "auto", "level": "auto", **(data or {})}
        return self.client.post("/api/projects", data=fields, files=files)

    def test_form_with_only_the_problem_creates_a_project(self):
        result = self.post_form()
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(result.json()["attachments"], [])
        self.assertEqual(result.json()["settings"]["level"], "auto")

    def test_empty_optional_file_inputs_are_not_attachments(self):
        result = self.post_form(files=[("video", ("", b"", "application/octet-stream")),
                                       ("materials", ("", b"", "application/octet-stream"))])
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(result.json()["attachments"], [])

    def test_images_and_documents_together_are_accepted(self):
        image = io.BytesIO()
        Image.new("RGB", (4, 4), "white").save(image, "PNG")
        result = self.post_form(files=[
            ("materials", ("figura.png", image.getvalue(), "image/png")),
            ("materials", ("guia.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n", "application/pdf")),
            ("materials", ("notas.txt", "Apuntes de clase.".encode(), "text/plain")),
        ])
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual([(a["name"], a["kind"]) for a in result.json()["attachments"]],
                         [("figura.png", "material"), ("guia.pdf", "material"), ("notas.txt", "material")])

    def test_form_limits_report_the_specific_problem(self):
        many = [("materials", (f"{i}.txt", b"reference", "text/plain")) for i in range(5)]
        result = self.post_form(files=many)
        self.assertEqual(result.status_code, 400)
        self.assertIn("hasta cuatro archivos", result.json()["detail"])
        result = self.post_form(files=many[:4])
        self.assertEqual(result.status_code, 422)
        self.assertIn("tres imágenes o documentos", result.json()["detail"])
        result = self.post_form({"extra": "x", "otro": "y", "uno_mas": "z", "otro_campo": "w"})
        self.assertEqual(result.status_code, 400)
        self.assertIn("versiones distintas", result.json()["detail"])
        result = self.post_form({"prompt": "a" * 40_000})
        self.assertEqual(result.status_code, 400)
        self.assertIn("4,000 caracteres", result.json()["detail"])
        result = self.post_form({"prompt": "a" * 4001})
        self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_wrong_upload_type_size_and_file_count(self):
        for name, body, code in (
            ("imagen.png", b"plain text", 422),
            ("informe.exe", b"MZ", 422),
            ("informe.txt", b"a" * (10 * 1024 * 1024 + 1), 413),
            ("informe.pdf", b"%PDF-1.5", 422),
        ):
            with self.subTest(name=name, code=code):
                result = self.client.post("/api/projects", data={"prompt": DEMO_PROBLEM}, files={
                    "materials": (name, body, "application/octet-stream"),
                })
                self.assertEqual(result.status_code, code, result.text)
        result = self.client.post("/api/projects", data={"prompt": DEMO_PROBLEM}, files=[
            ("materials", (f"{i}.txt", b"reference", "text/plain")) for i in range(4)
        ])
        self.assertEqual(result.status_code, 422)
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_real_solver_script_scene_and_approval_gate(self):
        project, route = self.create_project()
        self.assertEqual(self.client.post(route + "/generate", json={"action": "voice"}).status_code, 409)
        self.assertEqual(self.client.post(route + "/generate", json={"action": "render"}).status_code, 409)
        start = self.client.post(route + "/generate")
        self.assertEqual(start.status_code, 202, start.text)
        self.assertEqual(start.json()["status"], "processing")
        result = self.client.get(route).json()
        self.assertEqual((result["phase"], result["status"], result["stage"]), ("script", "pending", 3))
        self.assertEqual(result["explanation"]["results"], {"h_max": 8.43, "t_flight": 2.62, "range": 40.2})
        self.assertIn("gravedad", result["explanation"]["script"])
        self.assertGreater(len(result["explanation"]["scenes"]), 1)
        job = self.root / project["id"] / "engine"
        self.assertIn("const N = ", (job / "escena.html").read_text(encoding="utf-8"))
        self.assertTrue((job / "voz.txt").exists())
        self.assertEqual(self.client.get(route + "/status").json()["phase"], "script")
        self.assertEqual(self.client.get(route + "/video").status_code, 404)
        self.assertEqual(self.client.get(route + "/download").status_code, 404)
        self.assertEqual(self.client.post(route + "/generate", json={"action": "render"}).status_code, 409)

    def test_timeline_records_each_real_step_in_order(self):
        _, route = self.create_project()
        self.assertEqual(self.client.get(route + "/status").json()["timeline"], {})
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        timeline = self.client.get(route + "/status").json()["timeline"]
        keys = ["interpret", "solve", "verify", "teach", "materials", "script", "save_package"]
        self.assertEqual(list(timeline), keys)
        for key in keys:
            entry = timeline[key]
            self.assertEqual(entry["state"], "done", key)
            self.assertLessEqual(entry["started"], entry["finished"])
        for earlier, later in zip(keys, keys[1:]):
            self.assertLessEqual(timeline[earlier]["finished"], timeline[later]["started"])
        self.assertEqual(timeline["interpret"]["info"]["tool"], "solve_projectile")
        self.assertEqual(timeline["interpret"]["info"]["interpreter"], "local")
        self.assertEqual(timeline["verify"]["info"]["status"], "verified")
        self.assertEqual(timeline["materials"]["info"], {"exercises": 5, "quiz": 5, "cards": 5})
        self.assertNotIn("voice", timeline)

    def test_timeline_marks_the_failed_step_and_retry_clears_later_steps(self):
        project, route = self.create_project()
        with patch("backend.services.education.write_lesson", side_effect=RuntimeError("caída")):
            self.client.post(route + "/generate")
        state = self.client.get(route + "/status").json()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["timeline"]["teach"]["state"], "failed")
        self.assertNotIn("materials", state["timeline"])
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        timeline = self.client.get(route + "/status").json()["timeline"]
        self.assertEqual({entry["state"] for entry in timeline.values()}, {"done"})

    def test_general_tool_reports_inline_verification(self):
        _, route = self.create_project("Calcula el 15% de 240.")
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        state = self.client.get(route + "/status").json()
        self.assertEqual(state["phase"], "script", state["error"])
        self.assertTrue(state["timeline"]["verify"]["inline"])
        self.assertEqual(state["timeline"]["verify"]["info"]["within"], "solve")
        self.assertEqual(state["timeline"]["solve"]["state"], "done")

    def test_unsupported_prompt_reports_failure(self):
        _, route = self.create_project("Explica el ciclo del agua.")
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        state = self.client.get(route + "/status").json()
        self.assertEqual(state["status"], "failed")
        self.assertIn("tiro parabólico", state["error"])
        self.assertIsNone(state["video_url"])

    def test_negative_launch_angle_is_not_silently_changed(self):
        _, route = self.create_project("Una pelota se lanza a 20 m/s con un ángulo de −40°.")
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        state = self.client.get(route + "/status").json()
        self.assertEqual(state["status"], "failed")
        self.assertIn("ángulo", state["error"])

    def test_claim_is_atomic_and_interrupted_work_recovers(self):
        project, route = self.create_project()
        store = self.app.state.store
        self.assertTrue(store.claim(project["id"], Action.PREPARE))
        self.assertFalse(store.claim(project["id"], Action.PREPARE))
        with TestClient(create_app(self.root)) as restarted:
            self.assertEqual(restarted.get(route + "/status").json()["status"], "failed")
            self.assertEqual(restarted.post(route + "/generate").status_code, 202)
            self.assertEqual(restarted.get(route + "/status").json()["phase"], "script")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requiere FFmpeg")
    def test_video_range_download_and_failed_retry_preserves_actual_mp4(self):
        project, route = self.create_project()
        store = self.app.state.store
        outputs = store.folder(project["id"]) / "videos"
        outputs.mkdir()
        target = outputs / "verified.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=s=64x64:r=10:d=1",
                        "-f", "lavfi", "-i", "anullsrc", "-shortest", "-c:v", "libx264", "-c:a", "aac",
                        str(target)], check=True, timeout=15)
        store.completed(project["id"], "verified", 1.0)
        original = target.read_bytes()
        self.assertEqual(self.client.get(route + "/video", headers={"Range": "bytes=0-31"}).content, original[:32])
        download = self.client.get(route + "/download")
        self.assertEqual(download.content, original)
        self.assertIn("attachment", download.headers["content-disposition"])
        with patch("backend.services.workflow.produce_video", side_effect=RuntimeError("test failure")):
            with self.assertLogs("backend.services.workflow", "ERROR"):
                self.assertEqual(self.client.post(route + "/generate", json={"action": "render"}).status_code, 202)
        self.assertEqual(self.client.get(route + "/status").json()["status"], "failed")
        self.assertEqual(self.client.get(route + "/download").content, original)


if __name__ == "__main__":
    unittest.main()
