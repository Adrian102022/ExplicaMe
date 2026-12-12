import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.main import create_app
from backend.schemas.education import EducationalPackage
from backend.services import education
from backend.services.intelligence import interpret
from backend.services.pedagogy import local_lesson
from explicame.verification import VerificationError

FIRST = "Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance."
SECOND = "Una pelota sale del suelo a 15 m/s con un ángulo de 55°. Calcula el tiempo de vuelo, la altura máxima y el alcance."


def reference(speed, angle, height, gravity):
    theta = math.radians(angle)
    horizontal = speed * math.cos(theta)
    vertical = speed * math.sin(theta)
    up = vertical / gravity
    top = height + vertical * up - gravity * up ** 2 / 2
    flight = up + math.sqrt(2 * top / gravity)
    impact = math.sqrt(speed ** 2 + 2 * gravity * height)
    return dict(vx=horizontal, vy0=vertical, t_apex=up, h_max=top, t_flight=flight, range=flight * horizontal,
                impact_speed=impact, impact_angle_deg=math.degrees(math.acos(horizontal / impact)))


class EducationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"EXPLICAME_INTERPRETER": "local", "EXPLICAME_EDUCATOR": "local"}))
        self.http = self.enterContext(patch("backend.services.openrouter.http.client.HTTPSConnection"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(TestClient(create_app(self.root)))

    def prepare(self, prompt=FIRST, audience="students"):
        created = self.client.post("/api/projects", json={"prompt": prompt, "audience": audience}).json()
        self.assertIsNone(created["educational_package"])
        route = "/api/projects/" + created["id"]
        self.assertEqual(self.client.post(route + "/generate").status_code, 202)
        return route, self.client.get(route).json()

    def check_solution(self, solution, expected, targets):
        self.assertEqual(set(solution["answers"]), set(targets))
        self.assertEqual(len(solution["steps"]), 8)
        for step in solution["steps"]:
            name = step["id"]
            self.assertAlmostEqual(step["value"], expected[name], places=8)
            unit = {"vx": "m/s", "vy0": "m/s", "impact_speed": "m/s", "t_flight": "s", "t_apex": "s",
                    "range": "m", "h_max": "m", "impact_angle_deg": "°"}[name]
            self.assertEqual(step["unit"], unit)
            self.assertIn(unit, step["display"])
            self.assertTrue(step["explanation"] and step["substitution"] and step["formula"])
            if name in targets:
                self.assertEqual(solution["answers"][name], step["value"])

    def test_two_projects_all_exercises_keys_and_reopening(self):
        saved = []
        for prompt, speed, angle, audience in [(FIRST, 20, 40, "students"), (SECOND, 15, 55, "advanced")]:
            route, project = self.prepare(prompt, audience)
            self.assertEqual(project["phase"], "script", project["error"])
            pack = project["educational_package"]
            self.assertTrue(project["has_package"])
            self.assertEqual((pack["provider"], pack["audience"]), ("local", audience))
            expected = reference(speed, angle, 0, 9.8)
            targets = ["t_flight", "h_max", "range"]
            self.check_solution(pack["solution"], expected, targets)
            self.assertEqual(pack["theory"]["assumptions"], project["explanation"]["problem_spec"]["assumptions"])
            self.assertEqual(len(pack["theory"]["equations"]), 3)
            self.assertEqual(len(pack["flashcards"]), 5)
            self.assertEqual(len({card["question"] for card in pack["flashcards"]}), 5)
            self.assertTrue(all(card["answer"] for card in pack["flashcards"]))
            self.assertEqual(pack["input_units"], {"speed": "m/s", "angle": "°", "height": "m", "gravity": "m/s²"})
            seen = {(speed, angle)}
            for exercise in pack["exercises"]:
                given = exercise["given"]
                self.assertIn(f"{given['speed']:g} m/s", exercise["statement"])
                self.assertIn(f"{given['angle']:g}°", exercise["statement"])
                self.assertEqual(exercise["unknowns"], targets)
                seen.add((given["speed"], given["angle"]))
                self.check_solution(exercise["solution"], reference(**given), targets)
            self.assertEqual(len(seen), 6)
            self.assertEqual(len(pack["quiz"]), 5)
            self.assertEqual({q["quantity"] for q in pack["quiz"] if q["quantity"]}, {"range", "t_flight"})
            for q, answer in zip(pack["quiz"], [
                "Permanece constante.", "La componente vertical de la velocidad.", "La bajada dura más que la subida.",
                f"{expected['t_flight']:.2f} s", f"{expected['range']:.2f} m",
            ], strict=True):
                self.assertEqual(len(set(q["options"])), 4)
                self.assertEqual(q["options"][q["correct_index"]], answer)
                self.assertTrue(q["difficulty"] and q["explanation"])
                if q["quantity"]:
                    self.assertIn(answer, q["explanation"])
            saved.append((route, pack))
        for name in ["solution", "exercises", "quiz", "theory"]:
            self.assertNotEqual(saved[0][1][name], saved[1][1][name])
        with TestClient(create_app(self.root)) as restarted:
            for route, pack in saved:
                self.assertEqual(restarted.get(route).json()["educational_package"], pack)
                self.assertNotIn("educational_package", restarted.get(route + "/status").json())
            history = restarted.get("/api/projects").json()
            self.assertEqual(len(history), 2)
            self.assertTrue(all(x["has_package"] and "educational_package" not in x for x in history))
        self.http.assert_not_called()

    def test_clarification_and_nonstandard_gravity(self):
        route, draft = self.prepare("Se lanza una pelota desde una torre a 72 km/h y 37° con 3.7 m/s². Calcula el alcance.")
        self.assertIsNone(draft["educational_package"])
        self.assertEqual(self.client.post(route + "/clarification", json={"field": "height", "answer": "250 cm"}).status_code, 202)
        pack = self.client.get(route).json()["educational_package"]
        self.assertIn("por encima del suelo", pack["theory"]["overview"])
        self.check_solution(pack["solution"], reference(20, 37, 2.5, 3.7), ["range"])
        for exercise in pack["exercises"]:
            self.assertEqual(exercise["given"]["height"], 2.5)
            self.assertEqual(exercise["given"]["gravity"], 3.7)
            self.check_solution(exercise["solution"], reference(**exercise["given"]), ["range"])

    def test_unverified_exercise_cannot_reach_script_or_history_as_ready(self):
        with patch.object(education, "solve_verified", side_effect=VerificationError("corrupt")):
            route, project = self.prepare()
        self.assertEqual(project["status"], "failed")
        self.assertFalse(project["has_package"])
        self.assertIsNone(project["educational_package"])
        self.assertIsNone(project["explanation"])
        self.assertEqual(self.client.post(route + "/generate", json={"action": "voice"}).status_code, 409)
        self.client.post(route + "/generate")
        self.assertTrue(self.client.get(route).json()["has_package"])

    def test_schema_rejects_wrong_units_or_keys(self):
        _, project = self.prepare()
        for field, value in [("unit", "s"), ("value", 999)]:
            pack = copy.deepcopy(project["educational_package"])
            pack["exercises"][0]["solution"]["steps"][5][field] = value
            with self.assertRaises(ValidationError):
                EducationalPackage.model_validate(pack)

        for field in ["display", "key", "input_units"]:
            pack = copy.deepcopy(project["educational_package"])
            if field == "display":
                pack["solution"]["steps"][0]["display"] = "999 m/s"
            elif field == "key":
                pack["quiz"][-1]["correct_index"] = 3
            else:
                pack["input_units"]["speed"] = "m"
            with self.assertRaises(ValidationError):
                EducationalPackage.model_validate(pack)

    def test_other_unknowns_and_boundary_angles(self):
        for speed, angle in [(0.03, 1), (1000, 89), (15, 2)]:
            _, project = self.prepare(f"Una pelota sale a {speed} m/s con {angle}°. Calcula la rapidez de impacto.")
            pack = project["educational_package"]
            self.assertIsNotNone(pack, project["error"])
            self.assertEqual(list(pack["solution"]["answers"]), ["impact_speed"])
            self.assertAlmostEqual(pack["solution"]["answers"]["impact_speed"], speed)
            for exercise in pack["exercises"]:
                self.assertEqual(exercise["unknowns"], ["impact_speed"])
                self.assertAlmostEqual(exercise["solution"]["answers"]["impact_speed"], exercise["given"]["speed"])

    def test_swapped_quiz_topics_are_rejected(self):
        lesson = local_lesson(interpret(FIRST), "students")
        data = lesson.model_dump()
        data["quiz"].reverse()
        with self.assertRaises(ValidationError):
            type(lesson).model_validate(data)

    def test_educator_mock_is_opt_in_and_never_owns_numbers(self):
        config = {"EXPLICAME_EDUCATOR": "openrouter", "OPENROUTER_API_KEY": "fake-test",
                  "OPENROUTER_MODEL": "fake/model"}
        spec = interpret(FIRST)
        base = local_lesson(spec, "general").model_dump()
        response = self.http.return_value.getresponse.return_value
        response.status = 200
        for invalid in [None, "El alcance es de 999 m.", "El tiempo es de doce segundos.", "El alcance es de cuarenta."]:
            payload = base | {"overview": invalid or "La curva surge al combinar el avance con la caída vertical."}
            response.read.return_value = json.dumps({"choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]}).encode()
            with patch.dict("os.environ", config):
                _, project = self.prepare()
            pack = project["educational_package"]
            self.assertEqual(pack["provider"], "local_fallback" if invalid else "openrouter")
            self.assertEqual(pack["theory"]["overview"] == payload["overview"], not invalid)
            self.assertAlmostEqual(pack["solution"]["answers"]["range"], 40.1962348168)
            self.assertNotIn("fake-test", json.dumps(project))
        self.assertEqual(self.http.call_count, 4)
        body = json.loads(self.http.return_value.request.call_args.args[2])
        self.assertEqual(body["response_format"]["json_schema"]["name"], "projectile_lesson")
        self.assertNotIn(FIRST, body["messages"][1]["content"])
        self.assertEqual(body["max_completion_tokens"], 2200)
        self.http.return_value.getresponse.side_effect = TimeoutError("fake-test")
        with patch.dict("os.environ", config):
            _, project = self.prepare()
        self.assertEqual(project["educational_package"]["provider"], "local_fallback")
        self.assertEqual(project["phase"], "script")
