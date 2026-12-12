"""Generalization tests: unseen math & physics branches, multi-step plans, dynamic Qwen4 strategies,
missing-data clarification, clear limitations, and anti-injection/anti-hallucination guards.

Zero real OpenRouter requests are made.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services import openrouter
from backend.academy.scientific import safe_parse


def _mock_openrouter(body_dict: dict, *, model: str = openrouter.QWEN):
    return json.dumps({
        "model": model,
        "choices": [{
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps(body_dict, ensure_ascii=False)},
        }],
        "usage": {"prompt_tokens": 300, "completion_tokens": 160, "total_tokens": 460, "cost": 0.00014},
    }).encode("utf-8")


class GeneralizationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "EXPLICAME_INTERPRETER": "local",
            "EXPLICAME_EDUCATOR": "local",
            "OPENROUTER_RETRY": "0",
        }))
        self.net = self.enterContext(patch("backend.services.openrouter.http.client.HTTPSConnection"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(TestClient(create_app(self.root)))

    def run_problem(self, prompt: str, **settings):
        created = self.client.post("/api/projects", json={"prompt": prompt, **settings})
        self.assertEqual(created.status_code, 201, created.text)
        url = "/api/projects/" + created.json()["id"]
        self.assertEqual(self.client.post(url + "/generate").status_code, 202)
        return url, self.client.get(url).json()

    def assert_valid_study_package(self, project: dict):
        self.assertEqual(project["phase"], "script", project.get("error"))
        self.assertEqual(project["explanation"]["verification"]["status"], "verified")
        pack = project["educational_package"]
        self.assertIsNotNone(pack)
        self.assertEqual(len(pack["exercises"]), 5)
        self.assertEqual(len(pack["quiz"]), 5)
        self.assertEqual(len(pack["flashcards"]), 5)
        for q in pack["quiz"]:
            ex_steps = {s["id"]: s["display"] for s in pack["exercises"][q["exercise"]]["solution"]["steps"]}
            self.assertEqual(q["options"][q["correct_index"]], ex_steps[q["quantity"]])
        job = self.root / project["id"] / "engine"
        self.assertTrue((job / "voz.txt").is_file())
        self.assertTrue((job / "escena.html").is_file())
        self.assertNotIn("/*__NUMS__*/", (job / "escena.html").read_text("utf-8"))

    def test_advanced_calculus_odes_limits_series_and_extrema(self):
        cases = [
            ("Deriva x*exp(x)", "answer", "(x + 1)·exp(x)"),
            ("Calcula la segunda derivada de x^4 - 3x^2", "answer", "12·x^2 - 6"),
            ("Integra sin(x)", "answer", "-cos(x) + C"),
            ("Integra cos(x) de 0 a pi/2", "answer", "1"),
            ("Calcula el límite de sin(x)/x cuando x tiende a 0", "answer", "1"),
            ("Resuelve la ecuación diferencial y' + 2y = 0 con y(0) = 3", "answer", "3·exp(-2·x)"),
            ("Halla los máximos y mínimos de x^3 - 3x", "answer", "mínimo"),
            ("Serie de Taylor de sin(x) de orden 3 en x = 0", "answer", "-x^3/6 + x"),
        ]
        for prompt, key, expected_substr in cases:
            with self.subTest(prompt=prompt):
                _, proj = self.run_problem(prompt, subject="math")
                self.assert_valid_study_package(proj)
                self.assertIn(expected_substr, str(proj["explanation"]["results"][key]))
        self.net.assert_not_called()

    def test_definite_gaussian_integral_verified_numerically(self):
        _, proj = self.run_problem("Integra exp(-x^2) de 0 a 1", subject="math")
        self.assert_valid_study_package(proj)
        # Either exact erf(1)*sqrt(pi)/2 or numeric ~0.746824
        ans = proj["explanation"]["results"]["answer"]
        if isinstance(ans, (int, float)):
            self.assertAlmostEqual(ans, 0.7468241328, places=4)
        else:
            self.assertIn("erf", ans)

    def test_linear_algebra_systems_equations_geometry_and_probability(self):
        symbolic_cases = [
            ("Calcula el determinante de [[2, 1], [5, 3]]", "1"),
            ("Calcula la inversa de [[2, 1], [5, 3]]", "[[3, -1]; [-5, 2]]"),
            ("Calcula los valores propios de [[4, 1], [2, 3]]", "λ = 5"),
            ("Producto punto de [1, 2, 3] y [4, 5, 6]", "32"),
            ("Producto cruz de [1, 0, 0] y [0, 1, 0]", "(0, 0, 1)"),
            ("Resuelve el sistema 2x + y = 7 y x - y = 2", "x = 3; y = 1"),
            ("Resuelve 2^x = 16", "4"),
            ("Resuelve sqrt(x + 3) = 5", "22"),
            ("Combinaciones de 10 elementos tomados de 3 en 3", "120"),
        ]
        for prompt, expected in symbolic_cases:
            with self.subTest(prompt=prompt):
                _, proj = self.run_problem(prompt, subject="math")
                self.assert_valid_study_package(proj)
                self.assertIn(expected, str(proj["explanation"]["results"]["answer"]))

        numeric_cases = [
            ("Distribución binomial con n = 10, p = 0.5, k = 3", 120 / 1024, 5),
            ("Un triángulo rectángulo tiene catetos de 3 cm y 4 cm. Calcula la hipotenusa.", 0.05, 5),
            ("Calcula el volumen de una esfera de radio 3 m.", (4 / 3) * math.pi * 27, 4),
            ("Calcula la distancia entre los puntos (1, 2) y (4, 6).", 5.0, 5),
        ]
        for prompt, expected, places in numeric_cases:
            with self.subTest(prompt=prompt):
                _, proj = self.run_problem(prompt, subject="math")
                self.assert_valid_study_package(proj)
                self.assertAlmostEqual(proj["explanation"]["results"]["answer"], expected, places=places)
        self.net.assert_not_called()

    def test_diverse_physics_branches_and_multistep_chaining(self):
        cases = [
            # Multi-step chained dynamics: F=10N, m=2kg, t=4s -> a=5, v_f=20, E_k=400
            (
                "Un bloque de 2 kg parte del reposo y recibe una fuerza neta de 10 N durante 4 s. "
                "Calcula su aceleración, velocidad final y energía cinética final.",
                {"acceleration": 5.0, "v_final": 20.0, "kinetic_energy": 400.0},
            ),
            # MRUA kinematics
            (
                "Un automóvil parte del reposo con aceleración de 2 m/s² durante 5 s. "
                "Calcula la velocidad final y la distancia recorrida.",
                {"v_final": 10.0, "distance": 25.0},
            ),
            # Inclined plane
            (
                "Un bloque de 4 kg se desliza por un plano inclinado de 30° sin fricción. "
                "Calcula su aceleración y fuerza normal.",
                {"acceleration": 9.8 * 0.5, "normal_force": 4 * 9.8 * math.cos(math.radians(30))},
            ),
            # Simple pendulum
            (
                "Un péndulo simple tiene una longitud de 2 m. Calcula su periodo y frecuencia.",
                {"period": 2 * math.pi * math.sqrt(2 / 9.8), "frequency": 1 / (2 * math.pi * math.sqrt(2 / 9.8))},
            ),
            # Thermodynamics: Ideal Gas PV=nRT
            (
                "Un gas ideal de 2 moles ocupa 10 L a 300 K. Calcula la presión.",
                {"pressure": 2 * 8.314462618 * 300 / 0.01},
            ),
            # Calorimetry Q=mcΔT
            (
                "Calcula la cantidad de calor para calentar 2 kg de agua con calor específico de 4184 J/(kg·K) de 20 °C a 50 °C.",
                {"heat": 2 * 4184 * 30},
            ),
            # Electromagnetism: Capacitor
            (
                "Un capacitor de 10 μF se conecta a 12 V. Calcula la carga almacenada y la energía.",
                {"charge": 10e-6 * 12, "energy": 0.5 * 10e-6 * 144},
            ),
            # Electromagnetism: Coulomb's law
            (
                "Dos cargas puntuales de 2 μC y 3 μC están separadas 30 cm. Calcula la fuerza eléctrica por ley de Coulomb.",
                {"force": 8.9875517923e9 * (2e-6 * 3e-6) / (0.30 ** 2)},
            ),
            # Optics: Thin lens
            (
                "Una lente convergente tiene distancia focal de 10 cm y un objeto está a 30 cm. "
                "Calcula la distancia de la imagen y el aumento.",
                {"image_distance": 0.15, "magnification": -0.5},
            ),
            # Waves & acoustics
            (
                "Una onda sonora tiene frecuencia de 440 Hz y rapidez de 340 m/s. Calcula su longitud de onda y periodo.",
                {"wavelength": 340 / 440, "period": 1 / 440},
            ),
            # Modern physics: Photon energy
            (
                "Calcula la energía de un fotón de longitud de onda 500 nm.",
                {"energy": 6.62607015e-34 * 2.99792458e8 / 500e-9},
            ),
            # Hooke's law
            (
                "Un resorte de constante 200 N/m se estira 5 cm. Calcula la fuerza elástica y la energía potencial elástica.",
                {"force": 10.0, "elastic_energy": 0.25},
            ),
        ]
        for prompt, expected_dict in cases:
            with self.subTest(prompt=prompt[:55]):
                _, proj = self.run_problem(prompt, subject="physics")
                self.assert_valid_study_package(proj)
                for key, expected_val in expected_dict.items():
                    self.assertAlmostEqual(
                        proj["explanation"]["results"][key],
                        expected_val,
                        delta=max(1e-6, abs(expected_val) * 1e-4),
                    )
        self.net.assert_not_called()

    def test_missing_data_clarification_and_reopen_for_generalist_physics(self):
        # Pendulum missing length -> asks clarification -> user answers in cm -> solves in SI
        url, proj = self.run_problem("Calcula el periodo de un péndulo simple en la Tierra.")
        self.assertEqual(proj["phase"], "clarification")
        self.assertEqual(proj["clarification"]["field"], "L")
        self.assertEqual(proj["clarification"]["unit"], "m")

        # Reject wrong dimension (e.g. seconds instead of length)
        bad = self.client.post(url + "/clarification", json={"field": "L", "answer": "5 s"})
        self.assertEqual(bad.status_code, 422)

        # Resume after server restart with 200 cm (= 2 m)
        with TestClient(create_app(self.root)) as reopened:
            ok = reopened.post(url + "/clarification", json={"field": "L", "answer": "200 cm"})
            self.assertEqual(ok.status_code, 202)
            done = reopened.get(url).json()
            self.assert_valid_study_package(done)
            self.assertAlmostEqual(done["explanation"]["results"]["period"], 2 * math.pi * math.sqrt(2 / 9.8), places=4)

        # Ideal gas missing temperature -> user replies in °C -> converted to K automatically!
        url2, proj2 = self.run_problem("Un gas ideal de 2 moles ocupa 10 L. Calcula la presión.")
        self.assertEqual(proj2["phase"], "clarification")
        self.assertEqual(proj2["clarification"]["field"], "T")
        self.assertEqual(self.client.post(url2 + "/clarification", json={"field": "T", "answer": "27 °C"}).status_code, 202)
        done2 = self.client.get(url2).json()
        self.assert_valid_study_package(done2)
        self.assertAlmostEqual(done2["explanation"]["results"]["pressure"], 2 * 8.314462618 * 300.15 / 0.01, places=1)

    def test_dynamic_qwen4_general_solver_synthesizes_unseen_branch_end_to_end(self):
        """A brand-new physics branch (Relativistic Lorentz factor + Snell's law) NOT in local_planner,
        planned dynamically by simulated Qwen4, executed & verified in Python, and taught with placeholders!"""
        prompt = (
            "Un rayo de luz pasa del aire (n1 = 1.0) al vidrio (n2 = 1.5) con un ángulo de incidencia "
            "de 30 grados. Calcula el ángulo de refracción por la ley de Snell y el ángulo crítico vidrio-aire."
        )
        qwen_dynamic_plan = {
            "tool": "general_solver",
            "topic": "Ley de Snell y ángulo crítico",
            "method": "Refracción óptica con n1·sin(θ1) = n2·sin(θ2) y reflexión interna total.",
            "target": "",
            "data": [
                {"field": "n1", "quote": "1.0", "label": "Índice del aire", "unit": ""},
                {"field": "n2", "quote": "1.5", "label": "Índice del vidrio", "unit": ""},
                {"field": "theta1", "quote": "30 grados", "label": "Ángulo de incidencia", "unit": "°"},
            ],
            "strategy": {
                "subject": "physics",
                "discipline": "Óptica geométrica",
                "constants": [],
                "operations": [
                    {
                        "kind": "evaluate_formula",
                        "id": "theta2_deg",
                        "title": "Ángulo de refracción",
                        "formula": "θ₂ = arcsin((n₁/n₂)·sin(θ₁))",
                        "expression": "deg(asin((n1 / n2) * sin(theta1)))",
                        "target_symbol": "theta2_deg",
                        "output_unit": "°",
                        "explanation": "Despeja el ángulo refractado aplicando la ley de Snell.",
                    },
                    {
                        "kind": "evaluate_formula",
                        "id": "critical_deg",
                        "title": "Ángulo crítico",
                        "formula": "θ_c = arcsin(n₁ / n₂)",
                        "expression": "deg(asin(n1 / n2))",
                        "target_symbol": "critical_deg",
                        "output_unit": "°",
                        "explanation": "Determina el ángulo límite de reflexión interna total del vidrio al aire.",
                    },
                ],
                "targets": ["theta2_deg", "critical_deg"],
                "assumptions": ["Medios homogéneos e isotrópicos con interfaz plana."],
            },
            "missing_data": [],
            "limitation": None,
        }
        qwen_lesson = {
            "hook": "¿Cómo se desvía la luz al entrar del aire al vidrio?",
            "concept": (
                "Según la ley de Snell n₁·sin(θ₁) = n₂·sin(θ₂), al pasar a un medio más denso el rayo se acerca "
                "a la normal con θ₂ = {{theta2_deg}} y ángulo crítico {{critical_deg}}."
            ),
            "hint": "Recuerda medir ambos ángulos respecto a la recta normal, nunca respecto a la superficie.",
            "takeaway": "El cociente de índices determina tanto la refracción ({{theta2_deg}}) como el límite de reflexión total.",
        }

        with patch.dict(os.environ, {
            "EXPLICAME_INTERPRETER": "openrouter",
            "EXPLICAME_EDUCATOR": "openrouter",
            "EXPLICAME_PLANNER": "general",
            "EXPLICAME_STRICT_REMOTE": "1",
            "OPENROUTER_API_KEY": "offline-key-only",
            "OPENROUTER_MODEL": openrouter.QWEN,
            "OPENROUTER_RETRY": "0",
        }):
            resp = self.net.return_value.getresponse.return_value
            resp.status = 200
            resp.read.side_effect = [
                _mock_openrouter(qwen_dynamic_plan),
                _mock_openrouter(qwen_lesson),
            ]
            url, proj = self.run_problem(prompt, subject="physics")

        self.assert_valid_study_package(proj)
        expected_theta2 = math.degrees(math.asin((1.0 / 1.5) * math.sin(math.radians(30))))
        expected_crit = math.degrees(math.asin(1.0 / 1.5))
        self.assertAlmostEqual(proj["explanation"]["results"]["theta2_deg"], expected_theta2, places=4)
        self.assertAlmostEqual(proj["explanation"]["results"]["critical_deg"], expected_crit, places=4)
        self.assertEqual(proj["educational_package"]["provider"], "openrouter")
        self.assertIn("ley de Snell", proj["educational_package"]["theory"]["overview"])
        self.assertIn("19.47", proj["educational_package"]["theory"]["overview"])
        self.assertEqual(self.net.return_value.request.call_count, 2)

        # Persists cleanly across restart
        with TestClient(create_app(self.root)) as reopened:
            self.assertEqual(reopened.get(url).json()["educational_package"], proj["educational_package"])

    def test_qwen4_limitation_and_anti_injection_and_fake_quote_guards(self):
        # 1. Explicit limitation from Qwen4 is reported cleanly (never fabricated)
        limitation_plan = {
            "tool": "unsupported",
            "topic": "Magnetización de material desconocido",
            "method": "No disponible sin curva B-H ni susceptibilidad magnética",
            "target": "",
            "data": [],
            "limitation": "Falta la curva de histéresis o la susceptibilidad magnética del material para calcular la magnetización.",
        }
        # 2. Code injection attempt inside general_solver expression is blocked by AST sandbox
        malicious_plan = {
            "tool": "general_solver",
            "topic": "Intento malicioso",
            "method": "Inyección",
            "target": "",
            "data": [{"field": "x", "quote": "5", "label": "x", "unit": ""}],
            "strategy": {
                "subject": "math",
                "discipline": "Álgebra",
                "constants": [],
                "operations": [{
                    "kind": "evaluate_formula",
                    "id": "answer",
                    "title": "Malicioso",
                    "formula": "evil",
                    "expression": "__import__('os').system('echo pwned')",
                }],
                "targets": ["answer"],
            },
        }
        # 3. Fabricated quote not present in prompt is rejected
        fake_quote_plan = {
            "tool": "general_solver",
            "topic": "Dato inventado",
            "method": "Fórmula",
            "target": "",
            "data": [{"field": "m", "quote": "999 kg", "label": "Masa", "unit": "kg"}],
            "strategy": {
                "subject": "physics",
                "discipline": "Mecánica",
                "constants": ["g"],
                "operations": [{
                    "kind": "evaluate_formula",
                    "id": "answer",
                    "title": "Peso",
                    "formula": "W = m*g",
                    "expression": "m * g",
                    "output_unit": "N",
                }],
                "targets": ["answer"],
            },
        }

        with patch.dict(os.environ, {
            "EXPLICAME_INTERPRETER": "openrouter",
            "EXPLICAME_EDUCATOR": "local",
            "EXPLICAME_PLANNER": "general",
            "OPENROUTER_API_KEY": "offline-key-only",
            "OPENROUTER_MODEL": openrouter.QWEN,
            "OPENROUTER_RETRY": "0",
        }):
            resp = self.net.return_value.getresponse.return_value
            resp.status = 200

            resp.read.return_value = _mock_openrouter(limitation_plan)
            _, p1 = self.run_problem("Calcula la magnetización de este material desconocido.")
            self.assertEqual(p1["status"], "failed")
            self.assertIn("susceptibilidad magnética", p1["error"])
            self.assertIsNone(p1["educational_package"])

            resp.read.return_value = _mock_openrouter(malicious_plan)
            _, p2 = self.run_problem("Calcula con x = 5.")
            self.assertEqual(p2["status"], "failed")
            self.assertIsNone(p2["educational_package"])

            resp.read.return_value = _mock_openrouter(fake_quote_plan)
            _, p3 = self.run_problem("Calcula el peso de un objeto de 5 kg.")
            self.assertEqual(p3["status"], "failed")
            self.assertIn("localizar", p3["error"])
            self.assertIsNone(p3["educational_package"])

        # Direct AST sandbox check
        for bad_expr in ("__import__('os')", "x.__class__.__mro__", "open('x')", "eval('1+1')", "2**999999"):
            with self.subTest(bad_expr=bad_expr), self.assertRaises(openrouter.InterpretationError):
                safe_parse(bad_expr)

    def test_live_qwen_patterns_descriptive_quotes_unicode_math_and_symbolic_chaining(self):
        from backend.academy.units import extract_measurement_from_quote
        from backend.academy.scientific import ComputationPlan, OperationSpec, execute_plan
        from backend.academy.contracts import Datum
        from backend.services.teaching import validate_teaching_copy

        # 1. Descriptive quotes & implicit physics phrases
        _, _, si_v, si_u, _ = extract_measurement_from_quote("agua (n1 = 1.33)", expected_unit="dimensionless")
        self.assertAlmostEqual(si_v, 1.33)
        self.assertEqual(si_u, "")
        _, _, si_t, si_tu, _ = extract_measurement_from_quote("se encuentra a 27 °C", expected_unit="°C")
        self.assertAlmostEqual(si_t, 300.15)
        self.assertEqual(si_tu, "K")
        _, _, si_ang, si_au, _ = extract_measurement_from_quote(
            "entra perpendicularmente a un campo magnético", expected_unit="degrees", field_name="theta",
        )
        self.assertAlmostEqual(si_ang, math.pi / 2)
        self.assertEqual(si_au, "rad")
        _, _, si_v0, _, _ = extract_measurement_from_quote("partiendo del reposo", expected_unit="m/s")
        self.assertEqual(si_v0, 0.0)

        # 2. Chained differentiate -> evaluate_formula -> dynamics & energy
        comp = ComputationPlan(
            discipline="Mecánica clásica", topic="Cinemática y dinámica con derivadas",
            method="Derivación sucesiva y leyes de Newton",
            operations=[
                OperationSpec(kind="differentiate", id="v_expr", title="Velocidad", formula="",
                              expression="2*t**3 - 6*t**2 + 9*t", variable="t", target_symbol="v", order=1),
                OperationSpec(kind="differentiate", id="a_expr", title="Aceleración", formula="",
                              expression="2*t**3 - 6*t**2 + 9*t", variable="t", target_symbol="a", order=2),
                OperationSpec(kind="evaluate_formula", id="v_inst", title="Velocidad en t=3", formula="v(3)",
                              expression="v", target_symbol="v_inst", output_unit="m/s"),
                OperationSpec(kind="evaluate_formula", id="a_inst", title="Aceleración en t=3", formula="a(3)",
                              expression="a", target_symbol="a_inst", output_unit="m/s²"),
                OperationSpec(kind="evaluate_formula", id="f_net", title="Fuerza neta", formula="F=m·a",
                              expression="m*a_inst", target_symbol="F", output_unit="N"),
                OperationSpec(kind="evaluate_formula", id="k_en", title="Energía cinética", formula="K=½mv²",
                              expression="0.5*m*v_inst**2", target_symbol="K", output_unit="J"),
            ],
            targets=["v_inst", "a_inst", "f_net", "k_en"],
        )
        sol = execute_plan(comp, {
            "m": Datum(label="Masa", value=4.0, unit="kg"),
            "t": Datum(label="Tiempo", value=3.0, unit="s"),
        })
        self.assertAlmostEqual(sol.answers["v_inst"], 27.0)
        self.assertAlmostEqual(sol.answers["a_inst"], 24.0)
        self.assertAlmostEqual(sol.answers["f_net"], 96.0)
        self.assertAlmostEqual(sol.answers["k_en"], 1458.0)

        # 3. Pedagogical validator accepts Unicode symbols (∼, ½, 10⁻⁶), sin(θ)=1, unit conversion 1000, and spaced -3
        ctx = {
            "problem": "Resuelve y' - 3y = 6 con y(0) = 5.",
            "topic": "EDO lineal",
            "verified": {"answers": {"y": "y(x) = 7·exp(3·x) - 2"}, "steps": []},
        }
        copy, _, _ = validate_teaching_copy({
            "hook": "¿Cómo resolvemos esta ecuación diferencial con factor integrante?",
            "concept": "Aquí p(x) = -3 y q(x) = 6; además en modelos físicos Ec = ½ m v², X ∼ B(n, p) y sin(θ) = 1.",
            "hint": "Recuerda dividir entre 1000 al pasar de litros a m³ y aplicar el prefijo micro (10⁻⁶) cuando corresponda.",
            "takeaway": "La solución verificada es y(x) = 7·exp(3·x) - 2 con condición inicial y(0) = 5.",
        }, ctx)
        self.assertIn("p(x) = -3", copy["concept"])

        # 4. Combinatorial verification C(n,k)=val, percentage conversion, radians/degrees, and OperationSpec schema guard
        from pydantic import ValidationError
        from backend.academy.coordinator import RoutingPlan
        from backend.academy.scientific import safe_parse
        from backend.services.teaching import PedagogicalValidationError

        self.assertAlmostEqual(float(safe_parse("sin(radians(90))").evalf()), 1.0)
        self.assertAlmostEqual(float(safe_parse("degrees(pi/2)").evalf()), 90.0)

        bin_ctx = {
            "problem": "Con p = 0.08, n = 15 y k = 2 calcula la probabilidad binomial.",
            "topic": "Probabilidad binomial",
            "verified": {"answers": {"P": 0.227306}, "steps": [{"id": "P", "result": "0.227306", "substitution": "C(15, 2) = 105; p^2 = 0.0064; (0.92)^13 = 0.340562"}]},
        }
        bin_draft = {
            "hook": "¿Cómo calcular la probabilidad puntual con n = 15 y k = 2?",
            "concept": "La binomial usa P(X = k) = C(n,k) · p^k · (1-p)^(n-k) con n = 15, p = 0.08 y k = 2.",
            "hint": "El coeficiente combinatorio C(15,2) = 105 y p² = 0.0064 son factores verificados.",
            "takeaway": "El resultado verificado es {{P}}, es decir aproximadamente 22.7 % de probabilidad.",
        }
        out_bin, _, _ = validate_teaching_copy(bin_draft, bin_ctx)
        self.assertIn("22.7 %", out_bin["takeaway"])
        with self.assertRaises(PedagogicalValidationError) as cm_comb:
            validate_teaching_copy(bin_draft | {"hint": "El coeficiente combinatorio C(15,2) = 999 es clave."}, bin_ctx)
        self.assertEqual(cm_comb.exception.rule, "combinatorial_mismatch")
        with self.assertRaises(PedagogicalValidationError) as cm_pct:
            validate_teaching_copy(bin_draft | {"takeaway": "El resultado es aproximadamente 80 % de probabilidad."}, bin_ctx)
        self.assertEqual(cm_pct.exception.rule, "unverified_number")

        plan_payload = {
            "tool": "general_solver", "topic": "Fuerza de Lorentz", "method": "F = qvB", "target": "F",
            "data": [{"field": "q", "quote": "4 μC", "label": "carga", "unit": "μC"}],
            "strategy": {
                "subject": "physics", "discipline": "electromagnetismo", "notes": "harmless",
                "constants": [], "targets": ["F"], "assumptions": [],
                "operations": [{"kind": "evaluate_formula", "id": "F", "title": "Fuerza", "formula": "F=q*v*B", "expression": "q*v*B", "unit": "N"}],
            },
            "missing_data": [], "limitation": None,
        }
        parsed_plan = RoutingPlan.model_validate_json(json.dumps(plan_payload), strict=True)
        self.assertEqual(parsed_plan.strategy.operations[0].output_unit, "N")
        plan_payload["strategy"]["operations"][0]["result"] = "0.004"
        with self.assertRaises(ValidationError):
            RoutingPlan.model_validate_json(json.dumps(plan_payload), strict=True)


if __name__ == "__main__":
    unittest.main()
