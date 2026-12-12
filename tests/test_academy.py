"""Coordinator acceptance tests. All transports are isolated from OpenRouter."""
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.academy import coordinator as brain
from backend.academy.contracts import StudyPackage
from backend.academy.studio import humanize
from backend.main import create_app
from backend.services import openrouter

BASEBALL = ("Un lanzador de béisbol arroja una pelota horizontalmente desde lo alto de un barranco, dicha "
            "pelota posee una velocidad de 9 m/s, se pide calcular, la distancia horizontal y vertical "
            "a los 1.5 segundos de caída.")
PLATFORM = ("A ball is launched horizontally from a platform 12 meters above the ground with an initial "
            "horizontal velocity of 8 m/s. Calculate its flight time, horizontal range and final velocity.")


def concept_fixture():
    cards = [
        ("Energía", "¿Qué ocurre al frenar la bicicleta?", "Las ruedas dejan de girar y parte de la energía se transfiere a los frenos."),
        ("Transferencia", "¿Dónde encuentras esa energía?", "La fricción calienta los frenos y parte de ese calor se transfiere al aire."),
        ("Sistema", "¿Por qué importa el entorno?", "Si observas solamente la bicicleta puedes perder de vista la energía que recibe el aire."),
        ("Conservación", "¿Qué significa conservar la energía?", "En un sistema aislado la energía total permanece constante aunque cambie de forma."),
        ("Balance", "¿Cómo puedes comprobarlo al frenar?", "Identifica las partes del sistema y sigue las transferencias entre la bicicleta y su entorno."),
    ]
    return {"topic": "Conservación de energía", "summary": "La energía se transforma al frenar.",
            "flashcards": [dict(title=t, question=q, answer=a) for t, q, a in cards],
            "exercises": [dict(question="Explica con un ejemplo. " + q, answer=a) for _, q, a in cards],
            "quiz": [dict(prompt="Elige el tema. " + q, options=[t, "Luz", "Óptica", "Carga"],
                          correct_index=0, explanation=a, difficulty="básico") for t, q, a in cards]}


class AcademyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EXPLICAME_INTERPRETER="local", EXPLICAME_EDUCATOR="local",
                                     OPENROUTER_RETRY="0", OPENROUTER_API_KEY="offline",
                                     OPENROUTER_MODEL=openrouter.QWEN))
        self.net = self.enterContext(patch("backend.services.openrouter.http.client.HTTPSConnection"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(TestClient(create_app(self.root)))

    def submit(self, text, **settings):
        fields = dict(prompt=text, audience="students", subject="auto", format="vertical", style="steps", level="high")
        fields.update(settings)
        created = self.client.post("/api/projects", files={k: (None, v) for k, v in fields.items()})
        self.assertEqual(created.status_code, 201, created.text)
        url = "/api/projects/" + created.json()["id"]
        self.assertEqual(self.client.post(url+"/generate").status_code, 202)
        return url, self.client.get(url).json()

    def test_registered_examples_and_persistence(self):
        catalog = self.client.get("/api/projects/capabilities").json()
        self.assertEqual(set(catalog["skills"]), {"videos-explicativos-claude", "content-studio-pro", "humanizer"})
        self.assertEqual(len(catalog["tools"]), len(brain.REGISTRY)+1)
        saved = []
        for entry in catalog["tools"]:
            with self.subTest(tool=entry["tool"]):
                url, item = self.submit(entry["example"], subject=entry["subject"])
                self.assertEqual(item["phase"], "script", item["error"])
                self.assertEqual(item["topic"], entry["title"])
                explanation = item["explanation"]
                self.assertEqual(explanation["problem_spec"]["tool"], entry["tool"])
                self.assertEqual(explanation["verification"]["status"], "verified")
                self.assertEqual(len(explanation["studio"]["hooks"]), 3)
                pack = item["educational_package"]
                for section in ["exercises", "quiz", "flashcards"]:
                    self.assertEqual(len(pack[section]), 5)
                job = self.root / item["id"] / "engine"
                self.assertEqual((job / "voz.txt").read_text("utf8"), explanation["script"])
                self.assertNotIn("/*__NUMS__*/", (job / "escena.html").read_text("utf8"))
                saved.append((url, item))
        with TestClient(create_app(self.root)) as restarted:
            for url, item in saved:
                self.assertEqual(restarted.get(url).json(), item)
        self.net.assert_not_called()

    def test_horizontal_without_height_and_with_height(self):
        _, ball = self.submit(BASEBALL)
        exp = ball["explanation"]
        self.assertIsNone(ball["clarification"])
        self.assertNotIn("height", exp["problem_spec"]["inputs"])
        self.assertAlmostEqual(exp["results"]["x"], 13.5)
        self.assertAlmostEqual(exp["results"]["drop"], 11.025)
        self.assertIn("11,025", exp["script"])
        for ex in ball["educational_package"]["exercises"]:
            t = ex["given"]["time"]["value"]
            self.assertAlmostEqual(ex["solution"]["answers"]["drop"], 4.9*t*t)
            self.assertAlmostEqual(ex["solution"]["answers"]["x"], ex["given"]["speed"]["value"]*t)
        _, platform = self.submit(PLATFORM)
        results = platform["explanation"]["results"]
        self.assertAlmostEqual(results["flight"], math.sqrt(24/9.8))
        self.assertAlmostEqual(results["x"], 8*results["flight"])
        self.assertAlmostEqual(results["vy"], -9.8*results["flight"])
        self.assertAlmostEqual(results["speed"], math.sqrt(64+2*9.8*12))

    def test_missing_only_required_data_and_reopen(self):
        url, item = self.submit("La pelota se lanza horizontalmente a 18 km/h. Halla su alcance.")
        self.assertEqual(item["clarification"]["field"], "height")
        with TestClient(create_app(self.root)) as reopened:
            self.assertEqual(reopened.post(url+"/clarification", json={"field":"height","answer":"7 s"}).status_code, 422)
            self.assertEqual(reopened.post(url+"/clarification", json={"field":"height","answer":"490 cm"}).status_code, 202)
            self.assertAlmostEqual(reopened.get(url).json()["explanation"]["results"]["x"], 5)
        self.net.assert_not_called()

    def test_exact_arithmetic_and_si(self):
        for expr, expected in (("2+2", "4"), ("1/3+1/6", "1/2"), ("3x+5=2x-4", "-9"),
                               ("Calcula el 25% de 48", "12"), ("Deriva (x+1)^3", "3x^2 + 6x + 3"),
                               ("Integra 6x^2 - 4", "2x^3 - 4x + C")):
            with self.subTest(expr=expr):
                _, item = self.submit(expr, subject="math")
                self.assertEqual(item["phase"], "script", item["error"])
                self.assertEqual(item["explanation"]["results"]["answer"], expected)
        for prompt, key, expected in (("Fuerza neta de 500 g a 2 m/s²", "force", 1),
                                      ("Voltaje con 30 mA y 1 kΩ", "voltage", 30),
                                      ("Energía cinética de 2 kg a 36 km/h", "energy", 100),
                                      ("Movimiento rectilíneo uniforme a 72 km/h por 3 minutos", "distance", 3600)):
            _, item = self.submit(prompt)
            self.assertAlmostEqual(item["explanation"]["results"][key], expected)

    def test_cannot_fabricate_verified_outputs(self):
        for expr in ["3/0", "Resuelve x=x", "2^999999", "Deriva __import__('os')",
                     "Integra exp(x^3)", "Deriva x.__class__", "Resuelve x=1;print(2)",
                     "Una pelota sale horizontalmente a 4 m/s desde 5 m. ¿Qué distancia cae a los 3 s?"]:
            with self.subTest(expr=expr):
                _, item = self.submit(expr)
                self.assertEqual(item["status"], "failed")
                self.assertIsNone(item["explanation"])
                self.assertIsNone(item["educational_package"])
        # Non-polynomial calculus is now genuinely solved and independently verified (never fabricated).
        _, deriv = self.submit("Deriva sin(x)")
        self.assertEqual(deriv["phase"], "script", deriv["error"])
        self.assertEqual(deriv["explanation"]["results"]["answer"], "cos(x)")
        _, integ = self.submit("Integra 1/x")
        self.assertEqual(integ["phase"], "script", integ["error"])
        self.assertEqual(integ["explanation"]["results"]["answer"], "ln(x) + C")
        _, item = self.submit("2+3")
        bad = item["educational_package"]
        bad["quiz"][1]["correct_index"] = (bad["quiz"][1]["correct_index"]+1)%4
        with self.assertRaises(ValidationError):
            StudyPackage.model_validate(bad)

    def remote(self, *contents):
        response = self.net.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [json.dumps({"model": openrouter.QWEN, "choices":[{"finish_reason":"stop",
            "message":{"role":"assistant","content":json.dumps(body)}}]}).encode() for body in contents]
        return patch.dict(os.environ, EXPLICAME_INTERPRETER="openrouter", EXPLICAME_EDUCATOR="openrouter",
                          EXPLICAME_PLANNER="legacy")

    def test_structured_planner_educator_and_humanizer(self):
        selection = {"tool":"horizontal_time", "evidence":["9 m/s", "1.5 segundos"]}
        lesson = {"hook":"¿Hasta dónde viaja esta pelota?", "concept":"Claro, la gravedad modifica la velocidad vertical.",
                  "takeaway":"El tiempo conecta el avance y la caída.", "hint":"Ten en cuenta el sentido del eje vertical."}
        with self.remote(selection, lesson):
            _, item = self.submit(BASEBALL, level="primary")
        self.assertEqual(item["phase"], "script", item["error"])
        pack = item["educational_package"]
        self.assertEqual(pack["audience"], "primaria")
        self.assertEqual(pack["educator_model"], openrouter.QWEN)
        self.assertTrue(pack["theory"]["overview"].startswith("La gravedad modifica la velocidad vertical."))
        self.assertEqual(pack["normalized_fields"], ["concept"])
        self.assertEqual(humanize("En conclusión, la altura es 12 m."), "La altura es 12 m.")
        requests = [json.loads(c.args[2]) for c in self.net.return_value.request.call_args_list]
        self.assertEqual([r["response_format"]["json_schema"]["name"] for r in requests],["learning_plan","learning_lesson"])
        self.assertTrue(all(r["response_format"]["json_schema"]["strict"] for r in requests))
        self.assertEqual(json.loads(requests[1]["messages"][1]["content"])["verified"]["answers"]["x"],13.5)
        self.assertNotIn("offline", json.dumps(item))

    def test_forbidden_tool_false_evidence_and_invented_result(self):
        for draft in [{"tool":"exec","evidence":[]},{"tool":"linear","evidence":["2x=9"]},
                      {"tool":"linear","evidence":["2x=8"],"result":"4"}]:
            with self.remote(draft):
                _, item = self.submit("Resuelve 2x=8")
            self.assertEqual(item["status"], "failed")
        self.assertEqual(self.net.return_value.request.call_count, 3)

    def test_concepts_are_explicitly_unverified_and_saved(self):
        with self.remote({"tool":"concept_physics", "evidence":[]}, concept_fixture()):
            self.assertTrue(self.client.get("/api/projects/capabilities").json()["concepts"])
            url, item = self.submit("¿Por qué se conserva la energía?", level="university")
        self.assertEqual(self.net.return_value.request.call_count, 2)
        self.assertEqual(item["phase"], "script", item["error"])
        self.assertEqual(item["educational_package"]["version"], 3)
        self.assertEqual(item["explanation"]["results"], {})
        self.assertEqual(item["explanation"]["verification"], {"status":"conceptual","checks":[]})
        self.assertEqual(len(item["explanation"]["scene_plan"]), 5)
        with TestClient(create_app(self.root)) as reopened:
            self.assertEqual(reopened.get(url).json(), item)

    def test_concept_cannot_bypass_solver_or_hide_invalid_content(self):
        draft = concept_fixture()
        draft["exercises"][0]["answer"] = "La respuesta es 200 J."
        selection = {"tool":"concept_physics", "evidence":[]}
        with self.remote(selection):
            _, item = self.submit(BASEBALL)
        self.assertEqual(item["status"], "failed")
        with self.remote(selection, draft):
            _, item = self.submit("Explica la energía térmica.")
        self.assertEqual(item["status"], "failed")
        self.assertIsNone(item["educational_package"])
        self.assertEqual(self.net.return_value.request.call_count, 3)

    def test_wrong_target_does_not_become_verified_distance(self):
        _, item = self.submit("A velocidad constante de 10 m/s recorre 100 m. Calcula el tiempo.")
        self.assertEqual(item["phase"], "script", item["error"])
        self.assertNotIn("distance", item["explanation"]["results"])
        self.assertAlmostEqual(item["explanation"]["results"]["time"], 10.0)
        self.assertEqual(item["explanation"]["verification"]["status"], "verified")

    def test_literal_expression_inside_natural_language(self):
        problem = "Ayúdame a resolver 3x + 7 = 22 y explícame cómo comprobarlo."
        with self.remote({"tool":"linear", "evidence":["3x + 7 = 22"]}), patch.dict(os.environ, EXPLICAME_EDUCATOR="local"):
            _, item = self.submit(problem)
        self.assertEqual(item["phase"], "script", item["error"])
        self.assertEqual(item["explanation"]["results"], {"answer":"5"})
        for problem, quote in [("Resuelve 3x + 7 = 22", "x + 7 = 22"), ("Calcula 2+4*3", "2+4"),
                               ("Deriva sin(x)", "x"), ("Integra 6x+2", "6x")]:
            key = brain.candidates(problem)[0]
            with self.remote({"tool":key, "evidence":[quote]}):
                _, item = self.submit(problem)
            self.assertEqual(item["status"], "failed")
        self.assertEqual(self.net.return_value.request.call_count, 5)
