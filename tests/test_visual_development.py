"""Offline automated tests for step-by-step math development, angle fidelity, and generalist SVG scenes."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.academy.coordinator import Evidence, GeneralStrategy, OperationSpec, RoutingPlan, remote_plan
from backend.academy.development import build_math_development
from backend.academy.scenes import plan_visual_scene
from backend.main import create_app
from backend.services.intake import _clean_ocr_angles
from explicame.config import ENGINE_DIR, TEMPLATE
from explicame.video_input import build_job


SLED_PROMPT = (
    "Un niño jala un trineo con una fuerza de 60 N. "
    "La cuerda forma un ángulo de 40° con el suelo. "
    "Calcula las componentes horizontal y vertical de la fuerza."
)


class VisualAndMathDevelopmentTests(unittest.TestCase):
    def test_reference_sled_force_components_degrees_development_and_scene_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, EXPLICAME_INTERPRETER="local", EXPLICAME_EDUCATOR="local"):
                with TestClient(create_app(Path(td))) as client:
                    res = client.post("/api/projects", json={"prompt": SLED_PROMPT})
                    self.assertEqual(res.status_code, 201, res.text)
                    pid = res.json()["id"]
                    self.assertEqual(client.post(f"/api/projects/{pid}/generate").status_code, 202)
                    proj = client.get(f"/api/projects/{pid}").json()

            self.assertEqual(proj["phase"], "script", proj.get("error"))
            exp = proj["explanation"]
            spec = exp["problem_spec"]

            # 1. Angle preserved strictly as 40° (never 6.98132 or 0.698132 rad)
            self.assertAlmostEqual(spec["inputs"]["F"]["value"], 60.0)
            self.assertEqual(spec["inputs"]["F"]["unit"], "N")
            self.assertAlmostEqual(spec["inputs"]["theta"]["value"], 40.0)
            self.assertEqual(spec["inputs"]["theta"]["unit"], "°")

            # 2. Both verified components match 60 cos(40°) and 60 sin(40°)
            self.assertAlmostEqual(exp["results"]["Fx"], 60.0 * math.cos(math.radians(40.0)), places=4)
            self.assertAlmostEqual(exp["results"]["Fy"], 60.0 * math.sin(math.radians(40.0)), places=4)

            # 3. Complete mathematical development present without degree/radian leakage
            dev = exp["calculation"]["development"]
            dev_json = json.dumps(dev, ensure_ascii=False)
            self.assertNotIn("6.9813", dev_json)
            self.assertNotIn("0.6981", dev_json)
            self.assertGreaterEqual(len(dev["frames"]), 4)
            self.assertIn("40°", dev_json)
            self.assertIn("cos(40°)", dev_json)
            self.assertIn("sin(40°)", dev_json)
            self.assertIn("45.96", dev_json)
            self.assertIn("38.57", dev_json)

            # 4. Narration speaks inputs and BOTH components (45.96 N and 38.57 N)
            script_txt = exp["script"].lower()
            self.assertIn("40 grados", script_txt)
            self.assertIn("45,96", script_txt)
            self.assertIn("38,57", script_txt)

            # 5. Scene HTML generated accurately in project job folder
            job = Path(td) / pid / "engine"
            html = (job / "escena.html").read_text("utf-8")
            self.assertIn('"kind": "vector_pull"', html)
            self.assertIn('"actor": "child"', html)
            self.assertIn('"object": "sled"', html)
            self.assertIn('"angle_deg": 40.0', html)
            self.assertIn("Fx = 45.96 N", html)
            self.assertIn("Fy = 38.57 N", html)

            # 6. Validate real Chromium + Videos Explicativos Claude `render.mjs comprobar` (zero MP4 render)
            render_mjs = ENGINE_DIR / "scripts" / "render.mjs"
            if render_mjs.is_file():
                words = [w for w in (job / "voz.txt").read_text("utf-8").split() if w.strip()]
                palabras = [
                    {"w": w, "s": round(i * 0.35, 3), "e": round(i * 0.35 + 0.3, 3)}
                    for i, w in enumerate(words)
                ]
                tl = {"palabras": palabras, "dur": round(len(words) * 0.35, 3), "fuente": "test"}
                (job / "voz").mkdir(exist_ok=True)
                (job / "voz" / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
                (job / "voz" / "timeline.js").write_text("window.TIMELINE = " + json.dumps(tl, ensure_ascii=False) + ";\n", "utf-8")
                env = dict(os.environ)
                root_nm = str(Path(__file__).resolve().parents[1] / "jobs" / "node_modules")
                env["NODE_PATH"] = os.pathsep.join(filter(None, [root_nm, env.get("NODE_PATH")]))
                chk = subprocess.run(
                    ["node", str(render_mjs), str(job), "comprobar"],
                    capture_output=True, text=True, env=env, timeout=60,
                )
                self.assertEqual(chk.returncode, 0, f"{chk.stdout}\n{chk.stderr}")
                self.assertIn("0 anclas perdidas", chk.stdout)

    def test_remote_qwen_plan_preserves_degrees_not_radians(self):
        prompt = "Un niño jala un trineo con una fuerza de 60 N a un ángulo de 40° con el suelo."
        mock_plan = RoutingPlan(
            tool="general_solver",
            topic="Componentes rectangulares de una fuerza",
            method="Descomposición trigonométrica Fx = F cos(θ), Fy = F sin(θ)",
            target="Fx, Fy",
            data=[
                Evidence(field="F", quote="60 N", label="Fuerza", unit="N"),
                Evidence(field="theta", quote="40°", label="Ángulo", unit="°"),
            ],
            strategy=GeneralStrategy(
                subject="physics",
                discipline="mechanics_vectors",
                constants=[],
                operations=[
                    OperationSpec(kind="evaluate_formula", id="Fx", title="Componente horizontal",
                                  formula="Fx = F * cos(theta)", expression="F * cos(theta)",
                                  target_symbol="Fx", output_unit="N"),
                    OperationSpec(kind="evaluate_formula", id="Fy", title="Componente vertical",
                                  formula="Fy = F * sin(theta)", expression="F * sin(theta)",
                                  target_symbol="Fy", output_unit="N"),
                ],
                targets=["Fx", "Fy"],
            ),
        )
        with patch("backend.services.openrouter.request_structured",
                   side_effect=lambda *a, metadata=None, **kw: (metadata.update({"model": "qwen/qwen4-35b-a3b"}) if metadata is not None else None) or mock_plan):
            plan = remote_plan(prompt, "auto", "high", ("fake", "qwen/qwen4-35b-a3b", None))

        self.assertEqual(plan.inputs["theta"].value, 40.0)
        self.assertEqual(plan.inputs["theta"].unit, "°")

    def test_ocr_angle_cleanup_fixes_400_artifact_without_corrupting_valid_angles(self):
        noisy = "Un niño jala una cuerda con fuerza de 60 N. La cuerda hace un ángulo de 400 con el suelo. Fx = 60 cos 400."
        cleaned = _clean_ocr_angles(noisy)
        self.assertIn("ángulo de 40°", cleaned)
        self.assertIn("60 cos 40°", cleaned)
        valid = "Un ángulo de 120 con la horizontal y 180 grados y una distancia de 400 m."
        self.assertEqual(_clean_ocr_angles(valid), valid)

    def test_generalist_scene_planner_constructs_diverse_scenes_without_fixed_template(self):
        cases = [
            ("Calcula la integral definida de x² de 0 a 3.", "math_graph"),
            ("Resuelve x² - 5x + 6 = 0.", "math_graph"),
            ("Un gas ideal de 2 moles está a 300 K en un volumen de 10 L. Calcula su presión.", "thermo"),
            ("Un rayo de luz pasa del aire n1 = 1 al vidrio n2 = 1.5 con ángulo de incidencia de 30 grados.", "optics"),
            ("En un circuito hay una fuente de 12 V y una resistencia de 6 Ω. Calcula la corriente.", "circuit"),
            ("Un bloque descansa sobre un plano inclinado de 25° sin fricción. Calcula su aceleración.", "inclined_plane"),
            ("Calcula la probabilidad binomial para n = 10, p = 0.2 y k = 2.", None),  # handled via local_planner -> probability
        ]
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, EXPLICAME_INTERPRETER="local", EXPLICAME_EDUCATOR="local"):
                with TestClient(create_app(Path(td))) as client:
                    for prompt, expected_kind in cases:
                        with self.subTest(prompt=prompt):
                            r = client.post("/api/projects", json={"prompt": prompt})
                            self.assertEqual(r.status_code, 201)
                            pid = r.json()["id"]
                            client.post(f"/api/projects/{pid}/generate")
                            proj = client.get(f"/api/projects/{pid}").json()
                            self.assertEqual(proj["phase"], "script", proj.get("error"))
                            html = (Path(td) / pid / "engine" / "escena.html").read_text("utf-8")
                            if expected_kind:
                                self.assertIn(f'"kind": "{expected_kind}"', html)
                            if expected_kind == "math_graph":
                                self.assertIn('"points": [[', html)
                            if expected_kind == "inclined_plane":
                                self.assertIn('"angle_deg": 25.0', html)
                            self.assertGreaterEqual(len(proj["explanation"]["calculation"]["steps"]), 1)

    def test_qwen_general_solver_free_fall_50m_never_shows_cart_or_fake_defaults(self):
        """Reproduce the exact production bug (free fall from 50 m via general_solver) and prove coherent scene."""
        prompt = (
            "Se deja caer una pelota, inicialmente en reposo, desde una altura de 50 m sobre el nivel del suelo. "
            "a) ¿Cuál será la rapidez de la pelota justo en el momento anterior al choque contra el suelo? "
            "b) ¿Cuánto tiempo requiere para llegar al suelo?"
        )
        mock_plan = RoutingPlan(
            tool="general_solver",
            topic="Caída libre: rapidez y tiempo",
            method="Cinemática de caída libre con gravedad constante",
            target="v_impacto, t_caida",
            data=[
                Evidence(field="v0", quote="inicialmente en reposo", label="Rapidez inicial", unit="m/s"),
                Evidence(field="h", quote="50 m", label="Altura de caída", unit="m"),
            ],
            strategy=GeneralStrategy(
                subject="physics",
                discipline="mecánica: cinemática de caída libre",
                constants=["g"],
                operations=[
                    OperationSpec(
                        kind="evaluate_formula", id="v_impacto", title="Rapidez justo antes del suelo",
                        formula="v = sqrt(v0^2 + 2*g*h)", expression="sqrt(v0**2 + 2*g*h)",
                        target_symbol="v_impacto", output_unit="m/s",
                    ),
                    OperationSpec(
                        kind="evaluate_formula", id="t_caida", title="Tiempo de caída hasta el suelo",
                        formula="t = sqrt(2*h/g)", expression="sqrt(2*h/g)",
                        target_symbol="t_caida", output_unit="s",
                    ),
                ],
                targets=["v_impacto", "t_caida"],
            ),
        )
        mock_lesson = {
            "hook": "¿Cómo calculamos la rapidez y el tiempo en esta caída libre?",
            "concept": "Un cuerpo que se deja caer desde cincuenta metros acelera verticalmente por acción de la gravedad.",
            "hint": "Comprueba siempre que la altura esté en metros antes de aplicar la raíz cuadrada.",
            "takeaway": "Con una altura de cincuenta metros, la rapidez de impacto es {{v_impacto}} y el tiempo de caída es {{t_caida}}.",
        }
        with tempfile.TemporaryDirectory() as td:
            with (
                patch.dict(os.environ, {
                    "EXPLICAME_INTERPRETER": "openrouter",
                    "EXPLICAME_EDUCATOR": "openrouter",
                    "OPENROUTER_API_KEY": "or-dummy-key",
                    "OPENROUTER_MODEL": "qwen/qwen4-35b-a3b",
                }),
                patch("backend.services.openrouter.request_structured",
                      side_effect=lambda *a, schema=None, metadata=None, **kw: (
                          metadata.update({"model": "qwen/qwen4-35b-a3b"}) if metadata is not None else None
                      ) or (mock_plan if schema is RoutingPlan else schema.model_validate(mock_lesson))),
            ):
                with TestClient(create_app(Path(td))) as client:
                    res = client.post("/api/projects", json={"prompt": prompt})
                    self.assertEqual(res.status_code, 201)
                    pid = res.json()["id"]
                    self.assertEqual(client.post(f"/api/projects/{pid}/generate").status_code, 202)
                    proj = client.get(f"/api/projects/{pid}").json()

            self.assertEqual(proj["phase"], "script", proj.get("error"))
            job = Path(td) / pid / "engine"
            html = (job / "escena.html").read_text("utf-8")
            self.assertIn('"kind": "free_fall"', html)
            self.assertNotIn('"kind": "linear_dynamics"', html)
            self.assertIn('"height": 50.0', html)
            self.assertIn('"gravity": 9.8', html)
            self.assertNotIn('"mass": 5.0', html)
            self.assertNotIn('"acceleration": 3.0', html)

            # Validate real Chromium `render.mjs comprobar` on the free_fall scene
            render_mjs = ENGINE_DIR / "scripts" / "render.mjs"
            if render_mjs.is_file():
                words = [w for w in (job / "voz.txt").read_text("utf-8").split() if w.strip()]
                palabras = [{"w": w, "s": round(i * 0.35, 3), "e": round(i * 0.35 + 0.3, 3)} for i, w in enumerate(words)]
                tl = {"palabras": palabras, "dur": round(len(words) * 0.35, 3), "fuente": "test"}
                (job / "voz").mkdir(exist_ok=True)
                (job / "voz" / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
                (job / "voz" / "timeline.js").write_text("window.TIMELINE = " + json.dumps(tl, ensure_ascii=False) + ";\n", "utf-8")
                env = dict(os.environ)
                env["NODE_PATH"] = os.pathsep.join(filter(None, [str(Path(__file__).resolve().parents[1] / "jobs" / "node_modules"), env.get("NODE_PATH")]))
                chk = subprocess.run(["node", str(render_mjs), str(job), "comprobar"], capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual(chk.returncode, 0, f"{chk.stdout}\n{chk.stderr}")
                self.assertIn("0 anclas perdidas", chk.stdout)

    def test_pre_render_validation_rejects_mismatched_phenomenon_or_invented_magnitudes(self):
        from backend.academy.contracts import Datum, Plan, Solution, step
        from backend.academy.scenes import validate_job_scene_before_render, validate_scene_coherence
        from backend.services import workflow

        spec = Plan(
            subject="physics", tool="general_solver", topic="Caída libre desde 50 m",
            method="v = sqrt(2*g*h)", level="high", interpreter="openrouter",
            inputs={"h": Datum(label="Altura", value=50.0, unit="m", source="enunciado", evidence="50 m")},
            unknowns=["t_caida"], assumptions=[],
            strategy={"constants": ["g"], "operations": [{"id": "t_caida", "kind": "evaluate_formula"}]},
        )
        sol = Solution(
            steps=[step("t_caida", "Tiempo de caída", "t = sqrt(2*h/g)", "h=50, g=9.8", "Tiempo vertical.", 3.19438, "s")],
            answers={"t_caida": 3.19438}, checks=["Comprobado"], exact=False,
        )
        bad_visual = {
            "title": "Caída libre",
            "scene": {"kind": "linear_dynamics", "mass": 5.0, "acceleration": 3.0},
            "frames": [{"formula": "F = m * a", "step_id": "bad"}],
        }
        ok, reasons = validate_scene_coherence(bad_visual, spec, sol, prompt="Caída libre desde 50 m")
        self.assertFalse(ok)
        self.assertTrue(any("caída libre" in r.lower() for r in reasons))
        self.assertTrue(any("mass=5.0" in r for r in reasons))
        self.assertTrue(any("F = m * a" in r for r in reasons))

        # Verify `produce_video` blocks render immediately if escena.html contains mismatched scene
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            job = root / "engine"
            (job / "voz").mkdir(parents=True)
            (job / "voz" / "voz.wav").write_bytes(b"RIFF")
            (job / "intelligence.json").write_text(json.dumps({
                "problem_spec": spec.model_dump(),
                "calculation": {"results": sol.answers, "steps": [s.model_dump() for s in sol.steps]},
                "source_text": "Caída libre desde 50 m",
            }), "utf-8")
            (job / "solution.json").write_text(json.dumps({"results": sol.answers, "steps": [s.model_dump() for s in sol.steps]}), "utf-8")
            (job / "escena.html").write_text(f"<script>const N = {json.dumps(bad_visual)};\n</script>", "utf-8")
            with self.assertRaises(ValueError):
                validate_job_scene_before_render(job)
            with (root / "render.log").open("wb") as log, self.assertRaises(workflow.WorkflowError) as ctx:
                workflow.produce_video(job, root, {"format": "vertical"}, log)
            self.assertIn("rechazada antes del render", str(ctx.exception).lower())

        # Verify fallback to neutral math_board when a physical scene cannot be built faithfully
        missing_phys = Plan(
            subject="physics", tool="general_solver", topic="Fuerza neta sin magnitudes de movimiento",
            method="Evaluación abstracta", level="high", interpreter="local",
            inputs={"c": Datum(label="Constante", value=7.0, unit="", source="enunciado", evidence="7")},
            unknowns=["ans"], assumptions=[],
        )
        missing_sol = Solution(
            steps=[step("ans", "Resultado", "k = c", "c=7", "Valor.", 7.0, "")],
            answers={"ans": 7.0}, checks=["Comprobado"], exact=True,
        )
        vis_fallback, _ = plan_visual_scene(
            missing_phys, missing_sol,
            {"anchors": ["uno", "dos", "tres", "cuatro", "cinco"]},
            "Calcula el coeficiente adimensional de fuerza 7.",
            build_math_development(missing_phys, missing_sol),
        )
        self.assertEqual(vis_fallback["scene"]["kind"], "math_board")


if __name__ == "__main__":
    unittest.main()
