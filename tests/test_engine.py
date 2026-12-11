import json, math, tempfile, unittest
from pathlib import Path
from explicame.problem import parse_problem, ProblemParseError
from explicame.solver import ProjectileProblem, solve
from explicame.spanish import numero, entero
from explicame.script import build_script, count_words, MIN_WORDS, MAX_WORDS
from explicame.video_input import build_job
from explicame.cli import DEMO_PROBLEM
from explicame.config import TEMPLATE


class Solver(unittest.TestCase):
    def test_known_values(self):
        r = solve(ProjectileProblem(20, 40))["results"]
        self.assertAlmostEqual(r["vx"], 15.32, 2); self.assertAlmostEqual(r["vy0"], 12.86, 2)
        self.assertAlmostEqual(r["t_flight"], 2.62, 2); self.assertAlmostEqual(r["h_max"], 8.43, 2)
        self.assertAlmostEqual(r["range"], 40.2, 1)

    def test_symmetry_and_energy(self):
        r = solve(ProjectileProblem(30, 55))["results"]
        self.assertAlmostEqual(r["impact_speed"], 30, 1)            # h0=0: misma rapidez al aterrizar
        self.assertAlmostEqual(r["t_flight"], 2 * r["t_apex"], 1)

    def test_launch_height(self):
        s = solve(ProjectileProblem(10, 30, h0=20))
        self.assertGreater(s["results"]["t_flight"], 2 * s["results"]["t_apex"])
        self.assertAlmostEqual(s["trajectory"][-1]["y"], 0.0, 2)
        self.assertGreater(s["results"]["impact_speed"], 10)

    def test_invalid(self):
        for p in (ProjectileProblem(0, 40), ProjectileProblem(20, 90), ProjectileProblem(20, 40, h0=-1)):
            with self.assertRaises(ValueError): solve(p)


class Parser(unittest.TestCase):
    def test_demo(self):
        p = parse_problem(DEMO_PROBLEM)
        self.assertEqual((p.v0, p.angle_deg, p.h0, p.g), (20, 40, 0, 9.8))

    def test_height_and_comma(self):
        p = parse_problem("Una piedra se lanza desde una altura de 15 m a 12,5 m/s con 30 grados.")
        self.assertEqual((p.v0, p.angle_deg, p.h0, p.object_name), (12.5, 30, 15, "piedra"))

    def test_missing(self):
        with self.assertRaises(ProblemParseError): parse_problem("Lanzo algo con 40°")
        with self.assertRaises(ProblemParseError): parse_problem("Lanzo algo a 20 m/s")


class Script(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(numero(15.32), "quince coma tres"); self.assertEqual(entero(145), "ciento cuarenta y cinco")
        self.assertEqual(numero(40.0, 0), "cuarenta")

    def test_demo_script(self):
        s = build_script(solve(parse_problem(DEMO_PROBLEM)))
        self.assertTrue(MIN_WORDS <= s["words"] <= MAX_WORDS)
        self.assertEqual(s["words"], count_words(s["text"]))
        self.assertTrue(s["hook"].endswith("?"))
        self.assertIn("quince coma tres", s["text"])               # el número sale del solver

    def test_with_height_in_range(self):
        s = build_script(solve(ProjectileProblem(10, 30, h0=20, object_name="piedra")))
        self.assertIn("Después cae", s["text"]); self.assertIn("una piedra", s["text"])


class VideoInput(unittest.TestCase):
    def test_job_folder(self):
        sol = solve(parse_problem(DEMO_PROBLEM)); scr = build_script(sol)
        with tempfile.TemporaryDirectory() as d:
            job = build_job(Path(d), DEMO_PROBLEM, sol, scr, TEMPLATE)
            self.assertEqual(job["status"], "ready_for_voice")
            for f in ("voz.txt", "escena.html", "estilo.json", "solution.json", "fuentes.md", "plan-de-planos.md"):
                self.assertTrue((Path(d) / f).exists(), f)
            html = (Path(d) / "escena.html").read_text("utf-8")
            self.assertNotIn("/*__NUMS__*/", html); self.assertIn('"RANGE": 40.2', html)
            self.assertEqual((Path(d) / "voz.txt").read_text("utf-8"), scr["text"])


if __name__ == "__main__":
    unittest.main()
