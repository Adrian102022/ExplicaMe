"""Automated unit & integration tests for the 3-stage pedagogical validator, diagnostics, and recovery.

All HTTP calls are isolated with mocks. Zero live OpenRouter requests are made.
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

from backend.academy import coordinator
from backend.main import create_app
from backend.services import openrouter
from backend.services.intelligence import calculate, interpret
from backend.services.teaching import (
    PedagogicalValidationError,
    build_verification_facts,
    load_rejected_response,
    recover_teaching_response,
    redact,
    save_rejected_response,
    validate_teaching_copy,
)


def _solve_local(prompt: str, subject: str = "auto"):
    spec = coordinator.plan(prompt, {"subject": subject, "level": "high", "audience": "students"})
    solution, report = coordinator.solve(spec)
    return spec, solution, report


def _context_for_plan(prompt: str, spec, solution):
    tool = coordinator.REGISTRY.get(spec.tool)
    target = spec.inputs.get("target")
    context = {
        "problem": prompt,
        "topic": spec.topic or (tool.title if tool else ""),
        "level": coordinator.LEVELS[spec.level],
        "assumptions": spec.assumptions,
        "verified": {
            "answers": solution.answers,
            "steps": [
                {"id": s.id, "quantity": s.title, "formula": s.formula, "value": s.display}
                for s in solution.steps
            ],
        },
    }
    verification = {
        "tool": spec.tool,
        "inputs": spec.inputs,
        "steps": solution.steps,
        "target": target.value if target else None,
    }
    return context, verification


def _mock_openrouter_response(body_dict: dict, *, model: str = openrouter.QWEN, finish_reason: str = "stop",
                              prompt_tokens: int = 320, completion_tokens: int = 180, cost: float = 0.00012):
    return json.dumps({
        "model": model,
        "choices": [{
            "finish_reason": finish_reason,
            "message": {"role": "assistant", "content": json.dumps(body_dict, ensure_ascii=False)},
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "cost": cost,
        },
    }).encode("utf-8")


class PedagogicalValidationUnitTests(unittest.TestCase):
    """Covers all 12 mandatory scenarios + placeholders + diagnostics + local recovery."""

    # 1. Quadratic equation (exact confirmed bug: 3x² - 12x + 9 = 0)
    def test_01_quadratic_confirmed_case_accepts_academic_terminology_and_placeholders(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, report = _solve_local(prompt, subject="math")
        self.assertEqual(report["status"], "verified")
        self.assertEqual(solution.answers["answer"], "1; 3")
        disc_step = next(s for s in solution.steps if s.id == "discriminant")
        self.assertEqual(disc_step.value, "36")

        context, verification = _context_for_plan(prompt, spec, solution)
        facts = build_verification_facts(context, verification)
        self.assertEqual(facts.placeholders["discriminant"], "36")
        self.assertEqual(facts.placeholders["root_1"], "1")
        self.assertEqual(facts.placeholders["root_2"], "3")

        # Natural academic prose mentioning "segundo grado", "discriminante", "dos raíces reales", "cero", "1 y 3"
        natural = {
            "hook": "¿Qué valores de x anulan esta ecuación de segundo grado?",
            "concept": (
                "En la ecuación de segundo grado 3x² - 12x + 9 = 0, los coeficientes son a = 3, b = -12 y c = 9. "
                "El discriminante Δ = b² - 4ac vale 36, mayor que cero, por lo que tiene dos raíces reales distintas: 1 y 3."
            ),
            "hint": "Imagina una parábola que cruza el eje horizontal en dos puntos donde el polinomio vale cero.",
            "takeaway": "Al sustituir x₁ = 1 y x₂ = 3 en 3x² - 12x + 9 = 0, ambos valores reducen la igualdad a cero.",
        }
        copy, _, summary = validate_teaching_copy(natural, context, verification=verification)
        self.assertEqual(summary["stages_passed"], ["structural", "mathematical", "editorial"])
        self.assertIn("segundo grado", copy["concept"])
        self.assertIn("36", copy["concept"])

        # Structured placeholders resolved by Python
        with_placeholders = {
            "hook": "¿Cómo encontramos las raíces de esta ecuación de segundo grado?",
            "concept": (
                "Esta ecuación de segundo grado tiene discriminante {{discriminant}}, mayor que cero, "
                "lo que confirma dos raíces reales: {{root_1}} y {{root_2}}."
            ),
            "hint": "Revisa el signo de b antes de aplicar la fórmula general y comprueba que el resultado dé cero.",
            "takeaway": "Las dos soluciones verificadas son {{root_1}} y {{root_2}}.",
        }
        resolved, _, summary2 = validate_teaching_copy(with_placeholders, context, verification=verification)
        self.assertIn("discriminante 36", resolved["concept"])
        self.assertIn("1 y 3", resolved["concept"])
        self.assertEqual(set(summary2["placeholders_resolved"]), {"discriminant", "root_1", "root_2"})

    # 2. Free fall
    def test_02_free_fall_accepts_natural_physics_and_rejects_wrong_time_or_fallacy(self):
        prompt = "Un objeto se deja caer desde 120 m. Calcula el tiempo de caída."
        spec, solution, _ = _solve_local(prompt, subject="physics")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid = {
            "hook": "¿Cuánto tarda un objeto en caer desde 120 metros?",
            "concept": (
                "En caída libre desde el reposo con h = 120 m y g = 9.8 m/s², la relación t = √(2h/g) "
                "da un tiempo de caída de 4.95 segundos."
            ),
            "hint": "Todos los cuerpos sin resistencia del aire caen con la misma aceleración cada segundo.",
            "takeaway": "El tiempo de caída es {{impact_time}} y no depende de la masa del objeto.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("4.95", copy["concept"])
        self.assertIn("4.9487", copy["takeaway"])

        wrong_time = valid | {"concept": "El tiempo de caída es de 8 segundos desde 120 m."}
        with self.assertRaises(PedagogicalValidationError) as ctx_err:
            validate_teaching_copy(wrong_time, context, verification=verification)
        self.assertEqual((ctx_err.exception.stage, ctx_err.exception.field), ("mathematical", "concept"))

        mass_fallacy = valid | {"hint": "Un objeto más pesado cae más rápido porque tiene mayor masa."}
        with self.assertRaises(PedagogicalValidationError) as ctx_err2:
            validate_teaching_copy(mass_fallacy, context, verification=verification)
        self.assertEqual((ctx_err2.exception.stage, ctx_err2.exception.rule), ("mathematical", "contradiction"))

    # 3. Ohm's Law
    def test_03_ohm_law_accepts_units_and_rejects_wrong_value_or_unit(self):
        prompt = "Una fuente de 12 V alimenta una resistencia de 6 Ω. Calcula la corriente."
        spec, solution, _ = _solve_local(prompt, subject="physics")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid = {
            "hook": "¿Qué corriente circula por esta resistencia de 6 Ω?",
            "concept": "Por la ley de Ohm I = V / R, al aplicar 12 V sobre 6 Ω obtenemos una corriente de 2 A.",
            "hint": "A mayor resistencia con el mismo voltaje, menor será la intensidad en amperios.",
            "takeaway": "La corriente verificada es {{current}} usando voltios y ohmios.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("2 A", copy["takeaway"])

        wrong_unit = valid | {"concept": "Por la ley de Ohm, la corriente es de 2 V."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(wrong_unit, context, verification=verification)
        self.assertEqual((err.exception.stage, err.exception.rule), ("mathematical", "unit_mismatch"))

        wrong_val = valid | {"concept": "Por la ley de Ohm, la corriente es de 5 A."}
        with self.assertRaises(PedagogicalValidationError) as err2:
            validate_teaching_copy(wrong_val, context, verification=verification)
        self.assertEqual((err2.exception.stage, err2.exception.rule), ("mathematical", "quantity_mismatch"))

    # 4. Integrals (definite and indefinite)
    def test_04_integrals_accept_calculus_notation_and_reject_wrong_answer(self):
        prompt = "Integra x² de 0 a 3."
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid = {
            "hook": "¿Qué área acumula x² entre cero y tres?",
            "concept": (
                "La primitiva de x² es x³/3. Al aplicar el teorema fundamental del cálculo de 0 a 3 "
                "obtenemos la integral definida igual a 9."
            ),
            "hint": "Evalúa siempre primero el extremo superior y resta el extremo inferior.",
            "takeaway": "El valor exacto de la integral definida es {{answer}}.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("9", copy["takeaway"])

        wrong = valid | {"concept": "Al integrar x² de 0 a 3, la integral definida vale 18."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(wrong, context, verification=verification)
        self.assertEqual(err.exception.stage, "mathematical")

    # 5. Derivatives
    def test_05_derivatives_accept_rules_and_reject_wrong_symbolic_expression(self):
        prompt = "Deriva 3x^3 - 4x + 7."
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid = {
            "hook": "¿Cómo cambia la pendiente de 3x³ - 4x + 7?",
            "concept": (
                "Aplicando la regla de la potencia d(xⁿ)/dx = n·xⁿ⁻¹ a cada término, "
                "la derivada es 9x² - 4 porque la constante 7 tiene derivada cero."
            ),
            "hint": "Recuerda que una constante no cambia con x y su derivada se anula.",
            "takeaway": "La derivada verificada de este polinomio de tercer grado es {{answer}}.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("9x^2 - 4", copy["takeaway"])

        wrong_sym = valid | {"concept": "Aplicando la regla de la potencia, la derivada es 6x^2 - 4."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(wrong_sym, context, verification=verification)
        self.assertEqual((err.exception.stage, err.exception.rule), ("mathematical", "symbolic_mismatch"))

    # 6. Net force
    def test_06_net_force_accepts_second_law_and_rejects_wrong_force(self):
        prompt = "Calcula la fuerza neta de una masa de 18 kg a 1.5 m/s²."
        spec, solution, _ = _solve_local(prompt, subject="physics")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid = {
            "hook": "¿Qué fuerza neta acelera 18 kg a 1.5 m/s²?",
            "concept": "Según la segunda ley de Newton, F = m · a: multiplicar 18 kg por 1.5 m/s² da una fuerza neta de 27 N.",
            "hint": "Comprueba que la masa esté en kilogramos y la aceleración en metros por segundo al cuadrado.",
            "takeaway": "La fuerza neta verificada es {{force}}.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("27 N", copy["takeaway"])

        wrong = valid | {"concept": "Según la segunda ley de Newton, la fuerza neta es de 45 N."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(wrong, context, verification=verification)
        self.assertEqual((err.exception.stage, err.exception.rule), ("mathematical", "quantity_mismatch"))

    # 7. Written Spanish numbers (valid vs invalid)
    def test_07_spanish_written_numbers_verified_accurately(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        valid_words = {
            "hook": "¿Por qué esta ecuación tiene dos raíces reales?",
            "concept": "El discriminante es treinta y seis, mayor que cero, así que las raíces son uno y tres.",
            "hint": "Una ecuación de segundo grado puede tener cero, una o dos soluciones reales según el discriminante.",
            "takeaway": "Sustituir uno y tres en el polinomio produce cero en ambos casos.",
        }
        validate_teaching_copy(valid_words, context, verification=verification)

        # Invalid written number for discriminant
        bad_disc = valid_words | {"concept": "El discriminante es cuarenta y ocho y las raíces son uno y tres."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(bad_disc, context, verification=verification)
        self.assertEqual((err.exception.stage, err.exception.rule), ("mathematical", "quantity_mismatch"))

        # Invalid written number for roots
        bad_roots = valid_words | {"concept": "El discriminante es treinta y seis y las raíces son dos y cinco."}
        with self.assertRaises(PedagogicalValidationError) as err2:
            validate_teaching_copy(bad_roots, context, verification=verification)
        self.assertEqual(err2.exception.stage, "mathematical")

    # 8. Mathematical symbols and physical units
    def test_08_symbols_and_units_allowed_when_consistent_and_blocked_when_wrong(self):
        with patch.dict(os.environ, EXPLICAME_INTERPRETER="local"):
            spec = interpret("Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance.")
        sol, _ = calculate(spec)
        context = {
            "problem": "Una pelota sale del suelo a 20 m/s con un ángulo de 40°. Calcula el tiempo de vuelo, la altura máxima y el alcance.",
            "topic": "Tiro parabólico", "level": "students", "assumptions": spec.assumptions,
            "verified_results": {k: sol["results"][k] for k in spec.unknowns},
        }
        verification = {"tool": "solve_projectile", "solution": sol}

        valid = {
            "hook": "¿Cómo se combinan los dos ejes del movimiento?",
            "concept": (
                "Con v₀ = 20 m/s y θ = 40°, las componentes son vx = 15.32 m/s y vy₀ = 12.86 m/s; "
                "el vuelo dura 2.62 s y el alcance es de 40.20 m."
            ),
            "hint": "En el punto más alto la velocidad vertical llega a cero, pero vx permanece constante.",
            "takeaway": "El alcance verificado de {{range}} resulta de multiplicar vx por {{t_flight}}.",
        }
        copy, _, _ = validate_teaching_copy(valid, context, verification=verification)
        self.assertIn("40.20 m", copy["takeaway"])

        wrong_unit = valid | {"concept": "El alcance horizontal es de 40.20 s."}
        with self.assertRaises(PedagogicalValidationError) as err:
            validate_teaching_copy(wrong_unit, context, verification=verification)
        self.assertEqual((err.exception.stage, err.exception.rule), ("mathematical", "unit_mismatch"))

    # 9. Incorrect mathematical results (including swapped inputs & unknown placeholders & contradictions)
    def test_09_incorrect_math_results_and_contradictions_rejected(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)
        base = {
            "hook": "¿Qué valores resuelven 3x² - 12x + 9 = 0?",
            "concept": "El discriminante es 36 y las raíces reales son 1 y 3.",
            "hint": "Comprueba siempre cada raíz sustituyéndola en la igualdad.",
            "takeaway": "Las soluciones verificadas son 1 y 3.",
        }
        bad_cases = [
            ("concept", "Las raíces reales son 1 y 9.", "quantity_mismatch"),  # 9 is input c, NOT a root!
            ("concept", "El discriminante es negativo, así que no tiene raíces reales.", "contradiction"),
            ("concept", "Tiene una raíz real única igual a 2.", "contradiction"),
            ("concept", "El discriminante vale {{discriminant_inventado}}.", "unknown_placeholder"),
            ("takeaway", "El valor final obtenido es 777.", "unverified_number"),
        ]
        for field_name, bad_text, expected_rule in bad_cases:
            with self.subTest(rule=expected_rule, text=bad_text):
                with self.assertRaises(PedagogicalValidationError) as err:
                    validate_teaching_copy(base | {field_name: bad_text}, context, verification=verification)
                self.assertEqual(err.exception.stage, "mathematical")
                self.assertEqual(err.exception.field, field_name)
                self.assertEqual(err.exception.rule, expected_rule)

    # 10. Incomplete / truncated JSON
    def test_10_incomplete_and_truncated_json_rejected_at_structural_stage(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        for raw, finish, expected_rule in [
            ('{"hook": "¿Qué valores', "stop", "invalid_json"),
            ("", "stop", "empty_response"),
            ('{"hook":"¿Qué?","concept":"Texto largo suficiente.","hint":"Pista suficiente.","takeaway":"Cierre suficiente."}', "length", "truncated_response"),
        ]:
            with self.subTest(expected_rule=expected_rule):
                with self.assertRaises(PedagogicalValidationError) as err:
                    validate_teaching_copy(raw, context, verification=verification, finish_reason=finish)
                self.assertEqual(err.exception.stage, "structural")
                self.assertEqual(err.exception.rule, expected_rule)

    # 11. Missing required fields, extra fields, wrong types, HTML injection
    def test_11_missing_fields_extra_fields_and_bad_types_rejected(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)
        base = {
            "hook": "¿Qué valores resuelven esta ecuación?",
            "concept": "El discriminante es 36 y las raíces son 1 y 3.",
            "hint": "Comprueba cada raíz en el polinomio.",
            "takeaway": "Las soluciones verificadas son 1 y 3.",
        }
        cases = [
            ({k: v for k, v in base.items() if k != "takeaway"}, "takeaway", "missing_field"),
            (base | {"answers": "1; 3"}, "answers", "extra_field"),
            (base | {"concept": 36}, "concept", "wrong_type"),
            (base | {"hint": "Corto"}, "hint", "length_bounds"),
            (base | {"concept": "<b>El discriminante es 36</b> y las raíces son 1 y 3."}, "concept", "invalid_characters"),
        ]
        for payload, exp_field, exp_rule in cases:
            with self.subTest(exp_rule=exp_rule):
                with self.assertRaises(PedagogicalValidationError) as err:
                    validate_teaching_copy(payload, context, verification=verification)
                self.assertEqual(err.exception.stage, "structural")
                self.assertEqual(err.exception.field, exp_field)
                self.assertEqual(err.exception.rule, exp_rule)

    # 12. Legitimate academic terminology + editorial separation
    def test_12_academic_terminology_and_editorial_checks(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        # Humanizer removes filler ("Claro,") while keeping academic terms ("segundo", "grado", "dos", "cero")
        rich = {
            "hook": "¿Cómo resolvemos esta ecuación de segundo grado?",
            "concept": (
                "Claro, una ecuación de segundo grado tiene dos miembros: al llevar todos los términos al primer miembro "
                "y dejar cero en el segundo miembro, el discriminante Δ = 36 confirma dos raíces reales."
            ),
            "hint": "En segundo lugar, comprueba siempre sustituyendo 1 y 3 para verificar que el polinomio da cero.",
            "takeaway": "En resumen, las dos raíces reales de esta ecuación de segundo grado son 1 y 3.",
        }
        copy, normalized, _ = validate_teaching_copy(rich, context, verification=verification)
        self.assertIn("concept", normalized)
        self.assertIn("takeaway", normalized)
        self.assertFalse(copy["concept"].startswith("Claro"))
        self.assertIn("segundo grado", copy["concept"])

        # Editorial error: duplicate fields, bad hook, truncated ellipsis, meta refusal
        for field_name, bad_val, exp_rule in [
            ("hook", "Sin signos de pregunta", "hook_format"),
            ("takeaway", copy["hint"], "duplicate_content"),
            ("concept", "El discriminante es 36 y las raíces son...", "incomplete_sentence"),
            ("hint", "Como modelo de lenguaje te recomiendo comprobar las raíces 1 y 3.", "editorial_meta"),
        ]:
            with self.subTest(exp_rule=exp_rule):
                with self.assertRaises(PedagogicalValidationError) as err:
                    validate_teaching_copy(rich | {field_name: bad_val}, context, verification=verification)
                self.assertEqual(err.exception.stage, "editorial")
                self.assertEqual(err.exception.rule, exp_rule)

    # 13. Diagnostics logging, secret scrubbing, and local recovery WITHOUT OpenRouter call
    def test_13_diagnostics_secret_free_storage_and_local_recovery(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        spec, solution, _ = _solve_local(prompt, subject="math")
        context, verification = _context_for_plan(prompt, spec, solution)

        with tempfile.TemporaryDirectory() as tmp:
            recovery_dir = Path(tmp)
            secret_key = "sk-or-v1-" + "dummytestkey9876543210"
            bad_qwen = {
                "hook": "¿Qué valores resuelven esta ecuación de segundo grado?",
                "concept": "El discriminante es 48 y las raíces son 2 y 5.",
                "hint": "Revisa el signo de cada coeficiente.",
                "takeaway": "Comprueba tus respuestas sustituyendo en la ecuación.",
            }
            attempts = []
            with patch("backend.services.openrouter.http.client.HTTPSConnection") as mock_http, \
                 patch.dict(os.environ, {
                     "EXPLICAME_EDUCATOR": "openrouter",
                     "OPENROUTER_API_KEY": secret_key,
                     "OPENROUTER_MODEL": openrouter.QWEN,
                     "OPENROUTER_RETRY": "0",
                 }):
                resp = mock_http.return_value.getresponse.return_value
                resp.status = 200
                resp.read.return_value = _mock_openrouter_response(
                    bad_qwen, model=openrouter.QWEN, prompt_tokens=410, completion_tokens=195, cost=0.00021,
                )
                with self.assertRaises(PedagogicalValidationError):
                    redact(
                        context, "learning_lesson", lambda c, adj: (c, adj), attempts,
                        verification=verification, recovery_dir=recovery_dir,
                    )

            # Check complete structured diagnostic fields
            self.assertEqual(len(attempts), 1)
            diag = attempts[0]
            self.assertFalse(diag["ok"])
            self.assertEqual(diag["stage"], "mathematical")
            self.assertEqual(diag["field"], "concept")
            self.assertEqual(diag["rule"], "quantity_mismatch")
            self.assertEqual(diag["model"], openrouter.QWEN)
            self.assertEqual(diag["http_status"], 200)
            self.assertEqual(diag["prompt_tokens"], 410)
            self.assertEqual(diag["completion_tokens"], 195)
            self.assertAlmostEqual(diag["cost"], 0.00021)
            self.assertEqual(diag["finish_reason"], "stop")
            self.assertEqual(diag["recovery_file"], "rejected-teaching.json")

            # Check saved rejection file has ZERO secrets
            saved = load_rejected_response(recovery_dir)
            self.assertIsNotNone(saved)
            self.assertTrue(saved["recoverable_locally"])
            raw_file_text = (recovery_dir / "rejected-teaching.json").read_text("utf-8")
            self.assertNotIn(secret_key, raw_file_text)

            # Now simulate recovering a previously rejected legitimate Qwen4 response (e.g. from the old strict validator)
            # locally with ZERO OpenRouter calls!
            previously_rejected_valid_qwen = {
                "hook": "¿Qué valores de x resuelven 3x² - 12x + 9 = 0?",
                "concept": (
                    "Esta ecuación de segundo grado tiene discriminante Δ = 36 > 0, por lo que posee "
                    "dos raíces reales distintas: x₁ = 1 y x₂ = 3."
                ),
                "hint": "Divide por 3 para simplificar a x² - 4x + 3 = 0 y factoriza buscando dos números.",
                "takeaway": "Al sustituir 1 y 3 en 3x² - 12x + 9 = 0, la igualdad se reduce a cero.",
            }
            save_rejected_response(
                recovery_dir,
                {"ok": False, "stage": "structural", "field": "concept", "rule": "legacy_qualitative",
                 "model": openrouter.QWEN, "http_status": 200, "finish_reason": "stop"},
                json.dumps(previously_rejected_valid_qwen, ensure_ascii=False),
                context_summary=context,
            )

            recovery_attempts = []
            with patch("backend.services.openrouter.http.client.HTTPSConnection") as mock_http_zero:
                (recovered_copy, _), recovered_model = recover_teaching_response(
                    recovery_dir, context, lambda c, adj: (c, adj),
                    verification=verification, attempts=recovery_attempts,
                )
                mock_http_zero.assert_not_called()

            self.assertEqual(recovered_model, openrouter.QWEN)
            self.assertIn("segundo grado", recovered_copy["concept"])
            self.assertTrue(recovery_attempts[0]["recovered_locally"])
            self.assertTrue(recovery_attempts[0]["ok"])


class QuadraticEndToEndIntegrationTests(unittest.TestCase):
    """Full FastAPI + SQLite + simulated Qwen4 integration test for 3x² - 12x + 9 = 0."""

    def test_confirmed_quadratic_builds_full_educational_package_with_simulated_qwen4(self):
        prompt = "Resuelve 3x² - 12x + 9 = 0"
        qwen_plan = {
            "tool": "symbolic_equation",
            "topic": "Ecuación cuadrática",
            "method": "Cálculo del discriminante y fórmula general de segundo grado",
            "target": "",
            "data": [{"field": "expression", "quote": "3x² - 12x + 9 = 0"}],
        }
        qwen_lesson = {
            "hook": "¿Qué valores de x resuelven esta ecuación de segundo grado?",
            "concept": (
                "En la ecuación de segundo grado 3x² - 12x + 9 = 0, el discriminante vale {{discriminant}}, "
                "mayor que cero, por lo que existen dos raíces reales: {{root_1}} y {{root_2}}."
            ),
            "hint": "Comprueba siempre cada raíz sustituyéndola en el polinomio hasta obtener cero.",
            "takeaway": "Las soluciones verificadas de 3x² - 12x + 9 = 0 son {{root_1}} y {{root_2}}.",
        }

        with tempfile.TemporaryDirectory() as tmp, \
             patch("backend.services.openrouter.http.client.HTTPSConnection") as mock_http, \
             patch.dict(os.environ, {
                 "EXPLICAME_INTERPRETER": "openrouter",
                 "EXPLICAME_EDUCATOR": "openrouter",
                 "EXPLICAME_PLANNER": "general",
                 "EXPLICAME_STRICT_REMOTE": "1",
                 "OPENROUTER_API_KEY": "offline-key-test",
                 "OPENROUTER_MODEL": openrouter.QWEN,
                 "OPENROUTER_RETRY": "0",
             }):
            resp = mock_http.return_value.getresponse.return_value
            resp.status = 200
            resp.read.side_effect = [
                _mock_openrouter_response(qwen_plan, prompt_tokens=280, completion_tokens=95, cost=0.00009),
                _mock_openrouter_response(qwen_lesson, prompt_tokens=310, completion_tokens=140, cost=0.00013),
            ]
            with TestClient(create_app(Path(tmp))) as client:
                created = client.post("/api/projects", json={"prompt": prompt, "subject": "math", "level": "high"})
                self.assertEqual(created.status_code, 201, created.text)
                url = "/api/projects/" + created.json()["id"]
                self.assertEqual(client.post(url + "/generate").status_code, 202)
                project = client.get(url).json()

                self.assertEqual(project["phase"], "script", project["error"])
                self.assertEqual(project["explanation"]["verification"]["status"], "verified")
                self.assertEqual(project["explanation"]["results"]["answer"], "1; 3")

                pack = project["educational_package"]
                self.assertEqual(pack["provider"], "openrouter")
                self.assertEqual(pack["educator_model"], openrouter.QWEN)
                self.assertIn("segundo grado", pack["theory"]["overview"])
                self.assertIn("discriminante vale 36", pack["theory"]["overview"])
                self.assertIn("1 y 3", pack["theory"]["overview"])
                self.assertIn("1 y 3", pack["summary"])
                self.assertEqual(len(pack["exercises"]), 5)
                self.assertEqual(len(pack["quiz"]), 5)
                self.assertEqual(len(pack["flashcards"]), 5)

                # Every quiz key matches its Python-verified exercise solution
                for q in pack["quiz"]:
                    ex_steps = {s["id"]: s["display"] for s in pack["exercises"][q["exercise"]]["solution"]["steps"]}
                    self.assertEqual(q["options"][q["correct_index"]], ex_steps[q["quantity"]])

                # Verify engine files for Videos Explicativos Claude were built cleanly
                job = Path(tmp) / project["id"] / "engine"
                self.assertTrue((job / "voz.txt").is_file())
                self.assertTrue((job / "escena.html").is_file())
                self.assertNotIn("offline-key-test", json.dumps(project))

            # Verify persistence across restart
            with TestClient(create_app(Path(tmp))) as reopened:
                self.assertEqual(reopened.get(url).json()["educational_package"], pack)


if __name__ == "__main__":
    unittest.main()
