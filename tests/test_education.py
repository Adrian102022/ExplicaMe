import copy
import json
import math
import os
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
from backend.services.lesson_validation import Lesson, LessonDraft, normalize_lesson
from backend.services.pedagogy import local_lesson
from explicame.verification import VerificationError

FIRST = "Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance."
SECOND = "Una pelota sale del suelo a 15 m/s con un ángulo de 55°. Calcula el tiempo de vuelo, la altura máxima y el alcance."
RECORDED = ("Una pelota es lanzada desde el suelo con una velocidad inicial de 23 m/s y un ángulo de 37°. "
            "Calcula el tiempo de vuelo, la altura máxima y el alcance horizontal. "
            "Explica el procedimiento para un estudiante de preparatoria.")
QWEN_RESPONSE = Path(__file__).with_name("fixtures") / "qwen4_projectile_23_37.json"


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

    def prepare(self, prompt=FIRST, audience="students", orientation="vertical"):
        created = self.client.post("/api/projects", json={"prompt": prompt, "audience": audience, "format": orientation}).json()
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

    def test_two_agent_pipeline(self):
        from backend.services.intelligence import extract_local
        from backend.services.openrouter import QWEN
        from explicame.script import TEACHING_ANCHORS, count_words
        config = dict(EXPLICAME_INTERPRETER="openrouter", EXPLICAME_EDUCATOR="openrouter",
                      OPENROUTER_API_KEY="offline-test", OPENROUTER_MODEL=QWEN,
                      OPENROUTER_QWEN_EXTRACTION="json_schema", OPENROUTER_RETRY="0", OPENROUTER_REASONING="off")
        response = self.http.return_value.getresponse.return_value
        response.status = 200
        for prompt, speed, angle, orientation in [(FIRST, 20, 40, "vertical"), (SECOND, 15, 55, "landscape")]:
            lesson = local_lesson(interpret(prompt), "students")
            lesson.narration.hook = "¿Dónde tocará el suelo esta pelota?"
            response.read.side_effect = [json.dumps({"model": QWEN, "choices": [{"finish_reason": "stop",
                "message": {"role": "assistant", "content": item.model_dump_json()}}]}).encode()
                for item in (extract_local(prompt), lesson)]
            self.http.reset_mock()
            with patch.dict(os.environ, config):
                route, project = self.prepare(prompt, orientation=orientation)
            self.assertEqual(project["phase"], "script", project["error"])
            requests = [json.loads(call.args[2]) for call in self.http.return_value.request.call_args_list]
            self.assertEqual([r["response_format"]["json_schema"]["name"] for r in requests],
                             ["projectile_extraction", "projectile_lesson"])
            self.assertTrue(all(r["response_format"]["json_schema"]["strict"] and "tools" not in r for r in requests))
            ctx = json.loads(requests[1]["messages"][1]["content"])
            expected = reference(speed, angle, 0, 9.8)
            self.assertEqual(ctx["problem"], prompt)
            self.assertAlmostEqual(ctx["verified_results"]["range"]["value"], expected["range"])
            pack = project["educational_package"]
            self.assertEqual(pack["educator_model"], QWEN)
            self.assertEqual(pack["summary"], lesson.summary)
            self.check_solution(pack["solution"], expected, ["range", "t_flight", "h_max"])
            for exercise in pack["exercises"]:
                self.check_solution(exercise["solution"], reference(**exercise["given"]), exercise["unknowns"])
            EducationalPackage.model_validate(pack)
            script = project["explanation"]["script"]
            self.assertTrue(script.startswith(lesson.narration.hook))
            self.assertTrue(90 <= count_words(script) <= 120)
            positions = [script.lower().index(word) for word in TEACHING_ANCHORS]
            self.assertEqual(positions, sorted(positions))
            folder = self.client.app.state.store.folder(project["id"])
            self.assertEqual((folder / "engine" / "voz.txt").read_text("utf-8"), script)
            with TestClient(create_app(self.root)) as reopened:
                self.assertEqual(reopened.get(route).json()["educational_package"], pack)
            if os.getenv("EXPLICAME_TEST_RENDER") == "1":
                for action in ("voice", "render"):
                    self.assertEqual(self.client.post(route + "/generate", json={"action": action}).status_code, 202)
                    state = self.client.get(route).json()
                    self.assertFalse(state["error"], state["error"])
                self.assertEqual(self.client.get(route + "/video", headers={"Range": "bytes=0-31"}).status_code, 206)
                self.assertIn(b"ftyp", self.client.get(route + "/download").content[:32])
                self.assertEqual(self.http.return_value.request.call_count, 2)

    def test_recorded_qwen_lesson_pipeline(self):
        """Replay the saved original content through the adapter, without a live provider."""
        from backend.services.openrouter import QWEN
        from explicame.script import TEACHING_ANCHORS, count_words
        content = QWEN_RESPONSE.read_text("utf8")
        raw = json.loads(content)
        with self.assertRaises(ValidationError):
            Lesson.model_validate_json(content)
        response = self.http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({"model": QWEN, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": content}}]}).encode()
        with patch.dict(os.environ, EXPLICAME_EDUCATOR="openrouter", OPENROUTER_API_KEY="offline-only",
                        OPENROUTER_MODEL=QWEN, OPENROUTER_RETRY="0"):
            route, project = self.prepare(RECORDED)
        self.assertEqual(project["phase"], "script", project["error"])
        pack = project["educational_package"]
        self.assertEqual((pack["provider"], pack["educator_model"]), ("openrouter", QWEN))
        self.assertTrue({"overview", "notes.h_max", "narration.split", "narration.apex", "cards.0"}
                        .issubset(pack["normalized_fields"]))
        self.assertEqual([q["prompt"] for q in pack["quiz"][:3]], raw["quiz"])
        self.assertIn("rapidez inicial", pack["theory"]["overview"])
        self.assertNotIn("se simetra", json.dumps(pack))
        self.assertIn("altura de salida", pack["solution"]["steps"][3]["explanation"])
        targets = ["t_flight", "h_max", "range"]
        self.check_solution(pack["solution"], reference(23, 37, 0, 9.8), targets)
        for exercise in pack["exercises"]:
            self.check_solution(exercise["solution"], reference(**exercise["given"]), targets)
        steps = {step["id"]: step for step in pack["solution"]["steps"]}
        for card, key, topic in zip(pack["flashcards"], ["vx", "vy0", "t_apex", "t_flight", "range"],
                                    ["horizontal", "vertical", "cima", "vuelo", "alcance"], strict=True):
            self.assertIn(topic, card["question"])
            self.assertEqual(card["answer"], steps[key]["explanation"])
        script = project["explanation"]["script"]
        self.assertTrue(script.startswith(raw["narration"]["hook"]))
        for field in ("split", "apex"):
            self.assertIn(raw["narration"][field].split(".")[0] + ".", script)
            self.assertNotIn(raw["narration"][field], script)
        self.assertTrue(90 <= count_words(script) <= 120)
        positions = [script.lower().index(word) for word in TEACHING_ANCHORS]
        self.assertEqual(positions, sorted(positions))
        job = self.client.app.state.store.folder(project["id"]) / "engine"
        self.assertEqual((job / "voz.txt").read_text("utf8"), script)
        with TestClient(create_app(self.root)) as reopened:
            self.assertEqual(reopened.get(route).json()["educational_package"], pack)
        if os.getenv("EXPLICAME_TEST_RENDER") == "1":
            import subprocess
            for action in ("voice", "render"):
                self.assertEqual(self.client.post(route + "/generate", json={"action": action}).status_code, 202)
                state = self.client.get(route).json()
                self.assertFalse(state["error"], state["error"])
            timeline = json.loads((job / "voz" / "timeline.json").read_text("utf8"))
            self.assertEqual([word["w"] for word in timeline["palabras"]], script.split())
            movie = self.client.get(route + "/download")
            self.assertEqual(movie.status_code, 200)
            path = self.root / "download.mp4"
            path.write_bytes(movie.content)
            subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                           check=True, timeout=60)
        self.http.return_value.request.assert_called_once()

    def test_normalization_preserves_raw_and_is_idempotent(self):
        raw = json.loads(QWEN_RESPONSE.read_text("utf8"))
        draft = LessonDraft.model_validate(raw)
        for audience in ("general", "students", "advanced"):
            reference_lesson = local_lesson(interpret(RECORDED), audience)
            clean, changes = normalize_lesson(draft, reference_lesson, elevated=False)
            self.assertEqual(draft.model_dump(), raw)
            self.assertEqual(clean.quiz, raw["quiz"])
            self.assertIn("notes.vy0", changes)
            self.assertEqual(normalize_lesson(clean, reference_lesson, elevated=False), (clean, []))
            self.assertEqual(normalize_lesson(reference_lesson, reference_lesson, elevated=False),
                             (reference_lesson, []))
            padded = reference_lesson.model_dump()
            padded["cards"][0] = "  " + padded["cards"][0]
            self.assertEqual(normalize_lesson(LessonDraft.model_validate(padded), reference_lesson, elevated=False),
                             (reference_lesson, ["cards.0"]))

    def test_normalization_checks_launch_height_questions_and_cues(self):
        ref = local_lesson(interpret("Una pelota sale desde una altura de 8 m a 23 m/s con 37°."), "students")
        raw = json.loads(QWEN_RESPONSE.read_text("utf8"))
        raw["overview"] = "La parábola es simétrica y el objeto cae a la misma altura."
        raw["summary"] = "El tiempo de vuelo determina la distancia y la velocidad de impacto es igual a la inicial."
        raw["quiz"][1] = "¿Qué componente no se anula en la cima?"
        raw["quiz"][2] = "¿Cómo se comparan subida y bajada al volver a la misma altura?"
        raw["narration"]["split"] = "Descompón la velocidad en horizontal y vertical."
        raw["narration"]["hook"] = "   Dónde caerá   la pelota tras el lanzamiento?  "
        lesson, changes = normalize_lesson(LessonDraft.model_validate(raw), ref, elevated=True)
        self.assertIn("por encima del suelo", lesson.overview)
        self.assertEqual(lesson.summary, ref.summary)
        self.assertEqual(lesson.quiz[1:], ref.quiz[1:])
        self.assertEqual(lesson.narration.split, ref.narration.split)
        self.assertEqual(lesson.narration.hook, "¿Dónde caerá la pelota tras el lanzamiento?")
        self.assertIn("narration.hook", changes)
        self.assertEqual(lesson.practice, ref.practice)

    def test_unsafe_draft_is_rejected_before_trimming(self):
        for suffix in (" Altura de 999 metros.", " Son doce segundos.", " <div>texto</div>"):
            raw = json.loads(QWEN_RESPONSE.read_text("utf8"))
            raw["narration"]["split"] += suffix
            with self.subTest(suffix=suffix), self.assertRaises(ValidationError):
                LessonDraft.model_validate(raw)
        raw = json.loads(QWEN_RESPONSE.read_text("utf8"))
        for invalid in ({"answers": {"range": 999}}, {"cards": raw["cards"][:-1]}, {"overview": None}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                LessonDraft.model_validate(raw | invalid)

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

    def test_existing_package_without_summary_still_loads(self):
        _, project = self.prepare()
        original = project["educational_package"]
        original.pop("summary")
        loaded = EducationalPackage.model_validate(original)
        self.assertIsNone(loaded.summary)
        self.assertEqual(loaded.model_dump(exclude={"summary"}), original)

    def test_narration_cues_and_numbers_are_guarded(self):
        lesson = local_lesson(interpret(FIRST), "students")
        for field, line in [("hook", "¿Cuál será el alcance de esta pelota?"),
                            ("split", "Descompón la velocidad inicial en 999 partes."),
                            ("apex", "Al llegar al punto más alto deja de subir.")]:
            data = lesson.model_dump()
            data["narration"][field] = line
            with self.subTest(field=field), self.assertRaises(ValidationError):
                type(lesson).model_validate(data)
        data = lesson.model_dump()
        data["summary"] = "El alcance es de doce metros."
        with self.assertRaises(ValidationError):
            type(lesson).model_validate(data)

    def test_educator_mock_is_opt_in_and_never_owns_numbers(self):
        config = {"EXPLICAME_EDUCATOR": "openrouter", "OPENROUTER_API_KEY": "fake-test",
                  "OPENROUTER_MODEL": "fake/model"}
        spec = interpret(FIRST)
        base = local_lesson(spec, "general").model_dump()
        response = self.http.return_value.getresponse.return_value
        response.status = 200
        for invalid in ["El alcance es de 999 m.", "El tiempo es de doce segundos.", "El alcance es de cuarenta."]:
            payload = base | {"overview": invalid}
            response.read.return_value = json.dumps({"model": "fake/model", "choices": [
                {"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(payload)}}]}).encode()
            with patch.dict("os.environ", config):
                _, project = self.prepare()
            pack = project["educational_package"]
            self.assertEqual(pack["provider"], "local_fallback")
            self.assertEqual(pack["normalized_fields"], [])
            self.assertIsNone(pack["educator_model"])
            self.assertNotEqual(pack["theory"]["overview"], invalid)
            self.assertAlmostEqual(pack["solution"]["answers"]["range"], 40.1962348168)
            self.assertNotIn("fake-test", json.dumps(project))
        self.assertEqual(self.http.call_count, 3)
        body = json.loads(self.http.return_value.request.call_args.args[2])
        self.assertEqual(body["response_format"]["json_schema"]["name"], "projectile_lesson")
        context = json.loads(body["messages"][1]["content"])
        self.assertEqual(context["problem"], FIRST)
        self.assertEqual(context["inputs"]["angle"], {"value": 40, "unit": "°"})
        self.assertEqual(context["verified_results"]["range"], {"value": pack["solution"]["answers"]["range"], "unit": "m"})
        self.assertEqual(body["max_completion_tokens"], 4096)
        self.http.return_value.getresponse.side_effect = TimeoutError("fake-test")
        with patch.dict("os.environ", config):
            _, project = self.prepare()
        self.assertEqual(project["educational_package"]["provider"], "local_fallback")
        self.assertEqual(project["phase"], "script")
