import copy
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services import openrouter
from backend.services.intelligence import calculate, interpret
from explicame.script import TEACHING_ANCHORS, count_words
from explicame.verification import VerificationError, verify
from explicame.solver import ProjectileProblem, solve

PROMPTS = (
    "Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance.",
    "Una pelota sale del suelo a 15 m/s con un ángulo de 55°. Calcula el tiempo de vuelo, la altura máxima y el alcance.",
)
EXPECTED = (
    {"t_flight": 2.62, "h_max": 8.43, "range": 40.2},
    {"t_flight": 2.51, "h_max": 7.7, "range": 21.57},
)


class IntelligenceTests(unittest.TestCase):
    def activate(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        self.activate(patch.dict("os.environ", {"EXPLICAME_INTERPRETER": "local", "EXPLICAME_EDUCATOR": "local"}))
        self.transport = self.activate(patch("backend.services.openrouter.http.client.HTTPSConnection"))
        self.response = self.transport.return_value.getresponse.return_value
        self.response.status = 200
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def start(self, prompt, **options):
        created = self.client.post("/api/projects", json={"prompt": prompt, **options})
        self.assertEqual(created.status_code, 201, created.text)
        url = "/api/projects/" + created.json()["id"]
        self.assertEqual(self.client.post(url + "/generate").status_code, 202)
        return url, self.client.get(url).json()

    def enable_remote(self, payload, *, finish="stop", status=200):
        self.activate(patch.dict("os.environ", {
            "EXPLICAME_INTERPRETER": "openrouter", "OPENROUTER_API_KEY": "fixture-key", "EXPLICAME_PLANNER": "legacy",
            "OPENROUTER_MODEL": "fixture/model",
        }))
        self.response.status = status
        self.response.read.return_value = json.dumps({"model": "fixture/model", "choices": [{
            "finish_reason": finish, "message": {"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)}
        }]}).encode()

    def extraction(self, **changes):
        return {"phenomenon": "projectile", "tool": "solve_projectile", "speed": "20 m/s", "angle": "40°", "height": None, "gravity": None,
                "elevated": False, "custom_gravity": False, "unknowns": ["t_flight", "h_max", "range"],
                "object_name": "pelota"} | changes

    def test_two_problems_have_verified_distinct_results_and_coherent_media_inputs(self):
        saved = []
        for prompt, expected, audience, range_phrase in zip(
            PROMPTS, EXPECTED, ["students", "advanced"],
            ["cuarenta coma dos", "veintiuno coma cinco siete"], strict=True
        ):
            url, project = self.start(prompt, audience=audience)
            saved.append((url, project))
            self.assertEqual(project["phase"], "script", project.get("error"))
            explanation = project["explanation"]
            self.assertEqual(explanation["results"], expected)
            self.assertEqual(explanation["verification"]["status"], "verified")
            self.assertIn(range_phrase, explanation["script"])
            self.assertTrue(90 <= count_words(explanation["script"]) <= 120)
            self.assertGreaterEqual(len(explanation["verification"]["checks"]), 6)
            directory = self.root / project["id"] / "engine"
            self.assertEqual((directory / "voz.txt").read_text("utf-8"), explanation["script"])
            self.assertEqual(json.loads((directory / "script.json").read_text("utf-8"))["anchors"], TEACHING_ANCHORS)
            embedded = re.search(r"const N = (\{.+?\});", (directory / "escena.html").read_text("utf-8"))
            scene = json.loads(embedded.group(1))
            calculated = explanation["calculation"]["results"]
            self.assertEqual(scene["RANGE"], calculated["range"])
            self.assertEqual(scene["T_FLIGHT"], calculated["t_flight"])
            self.assertEqual(scene["H_MAX"], calculated["h_max"])
            file = json.loads((directory / "intelligence.json").read_text("utf-8"))
            self.assertEqual(file["scene_plan"][-1]["variables"]["range"], scene["RANGE"])
            self.assertEqual(file["problem_spec"], explanation["problem_spec"])
        self.assertNotEqual(saved[0][1]["explanation"]["results"], saved[1][1]["explanation"]["results"])
        self.assertIn("Imagina", saved[0][1]["explanation"]["script"])
        self.assertIn("Modelamos", saved[1][1]["explanation"]["script"])
        self.transport.assert_not_called()
        with TestClient(create_app(self.root)) as restarted:
            for url, project in saved:
                self.assertEqual(restarted.get(url).json(), project)
            self.assertEqual(len(restarted.get("/api/projects").json()), 2)

    def test_clarification_resumes_locally_even_after_switching_provider(self):
        url, project = self.start("Una pelota sale del suelo a 20 m/s. Calcula el alcance.")
        self.enable_remote({}, status=401)
        self.assertEqual(project["phase"], "clarification")
        self.assertEqual(project["clarification"]["field"], "angle")
        self.assertIsNone(project["explanation"])
        self.assertIsNone(project["video_url"])
        with TestClient(create_app(self.root)) as restarted:
            self.assertEqual(restarted.get(url + "/status").json()["clarification"], project["clarification"])
            self.assertEqual(restarted.post(url + "/generate", json={"action": "voice"}).status_code, 409)
            reply_url = url + "/clarification"
            self.assertEqual(restarted.post(reply_url, json={"field": "speed", "answer": "20"}).status_code, 409)
            self.assertEqual(restarted.post(reply_url, json={"field": "angle", "answer": "40 m/s"}).status_code, 422)
            self.assertEqual(restarted.post(reply_url, json={"field": "angle", "answer": "40"}).status_code, 202)
            self.assertEqual(restarted.post(reply_url, json={"field": "angle", "answer": "55"}).status_code, 409)
            ready = restarted.get(url).json()
        self.assertEqual(ready["explanation"]["results"], EXPECTED[0])
        self.assertEqual(ready["explanation"]["problem_spec"]["angle"]["source"], "aclaración")
        self.transport.assert_not_called()

    def test_remote_transport_constrains_model_on_rejected_request(self):
        self.enable_remote({}, status=401)
        _, ready = self.start(PROMPTS[0])
        self.assertEqual(ready["status"], "failed")
        self.transport.assert_called_once_with(openrouter.HOST, timeout=openrouter.TIMEOUT_SECONDS)
        method, path, body, headers = self.transport.return_value.request.call_args.args
        payload = json.loads(body)
        self.assertEqual((method, path), ("POST", "/api/v1/chat/completions"))
        self.assertEqual(payload["model"], "fixture/model")
        self.assertEqual(payload["max_completion_tokens"], openrouter.MAX_COMPLETION_TOKENS)
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertTrue(payload["provider"]["require_parameters"])
        self.assertFalse(payload["provider"]["allow_fallbacks"])
        self.assertEqual(headers["Authorization"], "Bearer fixture-key")
        self.assertNotIn("fixture-key", json.dumps(ready))

    def test_remote_rejects_invented_quotes_truncation_errors_and_timeout(self):
        scenarios = [
            (self.extraction(tool="shell"), "stop", 200, "inválida"),
            (self.extraction(tool="none"), "stop", 200, "inválida"),
            (self.extraction(speed="25 m/s"), "stop", 200, "localizar"),
            (self.extraction(results={"range": 300}), "stop", 200, "inválida"),
            (self.extraction(speed="40°"), "stop", 200, "incompatibles"),
            (self.extraction(), "length", 200, "inválida"),
            (self.extraction(), "stop", 401, "clave"),
            (self.extraction(), "stop", 402, "créditos"),
            (self.extraction(), "stop", 429, "límite"),
        ]
        for payload, finish, status, expected in scenarios:
            with self.subTest(expected=expected):
                self.enable_remote(payload, finish=finish, status=status)
                _, project = self.start(PROMPTS[0])
                self.assertEqual(project["status"], "failed")
                self.assertIn(expected, project["error"])
                self.assertIsNone(project["video_url"])
                self.assertIsNone(project["explanation"])
        self.transport.return_value.getresponse.side_effect = TimeoutError("fixture-key")
        _, result = self.start(PROMPTS[0])
        self.assertIn("tardó demasiado", result["error"])
        self.assertNotIn("fixture-key", result["error"])

    def test_remote_cannot_default_to_ground_or_earth_against_evidence(self):
        self.enable_remote(self.extraction())
        for text in ["desde una altura de 5 m", "en Marte", "con gravedad de 3.7 m/s²"]:
            _, project = self.start(f"Una pelota se lanza a 20 m/s con 40° {text}.")
            self.assertEqual(project["status"], "failed")
            self.assertIn("omitió", project["error"])
            self.assertIsNone(project["explanation"])

    def test_local_normalizes_units_and_asks_only_missing_required_fields(self):
        problem = interpret("Una pelota se lanza a 72 km/h con 0.7 rad desde una altura de 250 cm. Usa 980 cm/s².")
        self.assertAlmostEqual(problem.speed.value, 20)
        self.assertAlmostEqual(problem.angle.value, 40.10704566)
        self.assertEqual(problem.height.value, 2.5)
        self.assertEqual(problem.gravity.value, 9.8)
        _, report = calculate(problem)
        self.assertEqual(report["status"], "verified")
        url, draft = self.start("Lanza una pelota desde una torre en Marte a 15 m/s.")
        for field, answer in (("angle", "55°"), ("height", "5 m"), ("gravity", "3.7 m/s²")):
            self.assertEqual(draft["clarification"]["field"], field)
            self.assertIsNone(draft["explanation"])
            self.assertEqual(self.client.post(url + "/clarification", json={"field": field, "answer": answer}).status_code, 202)
            draft = self.client.get(url).json()
        self.assertEqual(draft["phase"], "script", draft.get("error"))
        self.assertEqual(draft["explanation"]["problem_spec"]["gravity"]["value"], 3.7)
        self.transport.assert_not_called()

    def test_below_horizontal_does_not_yield_upward_launch(self):
        _, project = self.start("Una pelota se lanza a 20 m/s con 40° por debajo de la horizontal.")
        self.assertEqual(project["status"], "failed")
        self.assertIn("por encima de la horizontal", project["error"])
        self.assertIsNone(project["explanation"])

    def test_independent_verifier_fails_on_units_equations_and_trajectory(self):
        problem = ProjectileProblem(20, 40)
        solution = solve(problem, full_precision=True)
        for case in ("unit", "equation", "trajectory"):
            with self.subTest(case=case):
                corrupt = copy.deepcopy(solution)
                if case == "unit":
                    corrupt["steps"][0]["unit"] = "s"
                elif case == "equation":
                    corrupt["results"]["range"] += 1
                    next(step for step in corrupt["steps"] if step["id"] == "range")["value"] += 1
                else:
                    corrupt["trajectory"][12]["y"] += 1
                with self.assertRaises(VerificationError):
                    verify(problem, corrupt)
        with patch("backend.services.intelligence.solve", return_value=corrupt), self.assertLogs(
            "backend.services.workflow", "WARNING"
        ):
            _, rejected = self.start(PROMPTS[0], audience="general")
        self.assertEqual(rejected["status"], "failed")
        self.assertIsNone(rejected["explanation"])
        self.assertIsNone(rejected["video_url"])

    def test_existing_sqlite_migrates_and_preserves_old_history(self):
        old_root = self.root / "phase1"
        old_root.mkdir()
        project_id = "bfda0a78-4105-47b6-99a0-cc0a22040d2e"
        conn = sqlite3.connect(old_root / "projects.sqlite3")
        with conn:
            conn.execute("""CREATE TABLE projects (
                id TEXT PRIMARY KEY, title TEXT, topic TEXT, prompt TEXT, created_at TEXT, settings TEXT, attachments TEXT,
                status TEXT, phase TEXT, stage INTEGER, error TEXT, explanation TEXT, video_key TEXT, video_seconds REAL
            )""")
            conn.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, '{}', '[]', 'completed', 'complete', 4, NULL, ?, 'old', 32)", (
                project_id, "Tiro previo", "Tiro parabólico", PROMPTS[0], "2026-12-01T12:00:00Z", json.dumps({"results": EXPECTED[0]}),
            ))
        conn.close()
        with TestClient(create_app(old_root)) as migrated:
            project = migrated.get("/api/projects/" + project_id).json()
            self.assertEqual(project["explanation"], {"results": EXPECTED[0]})
            self.assertEqual(project["video_seconds"], 32)
            self.assertIsNone(project["clarification"])
        with TestClient(create_app(old_root)) as restarted:
            self.assertEqual(restarted.get("/api/projects/" + project_id).json(), project)
