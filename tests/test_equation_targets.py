"""Offline regressions. The two fall proposals are transcribed from timeline.interpret."""
import math
import os
import unittest
from unittest.mock import patch

from backend.academy import coordinator as c, lessons
from backend.services.openrouter import InterpretationError

TEXT = ("Se deja caer una pelota, inicialmente en reposo, desde una altura de 50 m sobre el nivel del suelo. "
        "a) ¿Cuál será la rapidez de la pelota justo en el momento anterior al choque contra el suelo? "
        "b) ¿Cuánto tiempo requiere para llegar al suelo?")
REST = c.Evidence(field="v0", quote="inicialmente en reposo", label="Rapidez inicial", unit="m/s")
HEIGHT = c.Evidence(field="h", quote="desde una altura de 50 m", label="Altura de caída", unit="m")
SAVED = [
    c.RoutingPlan(tool="fall", topic="Caída libre desde reposo", target="rapidez y tiempo de caída",
        method="Se usa el método de caída libre con velocidad inicial nula y altura dada: v = sqrt(2*g*h) y t = sqrt(2*h/g).",
        data=[c.Evidence(field="h", quote="desde una altura de 50 m sobre el nivel del suelo",
                         label="Altura inicial", unit="m"), REST,
              c.Evidence(field="g", quote="Se deja caer una pelota", label="Aceleración de la gravedad",unit="m/s^2")]),
    c.RoutingPlan(tool="fall", topic="Caída libre desde altura", target="fall",
        method="Caída libre desde el reposo: con v0 = 0 y la altura h = 50 m, la rapidez al llegar al suelo se obtiene de v = sqrt(2*g*h) y el tiempo de",
        data=[REST, HEIGHT]),
]


def local(text):
    return c.plan(text, {"subject":"auto","level":"high"})


def validate(plan, text=TEXT):
    return c.validate_plan(plan, text, "auto", "high", "qwen/qwen4-35b-a3b")


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EXPLICAME_INTERPRETER="local", EXPLICAME_EDUCATOR="local"))

    def test_recorded_plans_and_local_reader(self):
        for spec in [validate(p) for p in SAVED] + [local(TEXT)]:
            spec = c.restore(spec.model_dump_json())
            self.assertEqual(spec.unknowns, ["impact_speed","impact_time"])
            self.assertEqual(spec.inputs["height"].evidence,"50 m")
            self.assertEqual(spec.inputs["gravity"].source,"supuesto")
            self.assertIsNone(c.next_question(spec))
            result, report = c.solve(spec)
            self.assertEqual(report["status"], "verified")
            self.assertAlmostEqual(result.answers["impact_speed"], math.sqrt(980))
            self.assertAlmostEqual(result.answers["impact_time"], 100 / math.sqrt(980))
            pack, _ = lessons.build_study(spec,c.REGISTRY["fall"],result,TEXT)
            self.assertEqual([len(pack.exercises),len(pack.quiz),len(pack.flashcards)], [5]*3)
            self.assertEqual({q.quantity for q in pack.quiz}, set(spec.unknowns))
            for ex in pack.exercises:
                answers=ex.solution.answers
                self.assertAlmostEqual(answers["impact_time"]*answers["impact_speed"]/2,ex.given["height"].value)

    def test_aliases_and_wrong_targets(self):
        for target in ("impact_speed,impact_time", "t y v", "tiempo y rapidez"):
            self.assertEqual(validate(SAVED[1].model_copy(update={"target":target})).unknowns,
                             ["impact_speed","impact_time"])
        for target in ("", "energía", "tiempo", "impact_speed,altura", "t y t", "v y t y z"):
            with self.subTest(target=target), self.assertRaises(InterpretationError):
                validate(SAVED[1].model_copy(update={"target":target}))

    def test_invalid_evidence_and_conditions(self):
        for data in ([REST,HEIGHT,HEIGHT.model_copy(update={"field":"height"})],
                     [REST,HEIGHT.model_copy(update={"unit":"s"})],
                     [REST,HEIGHT.model_copy(update={"quote":"5 m"})],
                     [REST,HEIGHT,c.Evidence(field="g",quote="50 m",unit="m/s²")],
                     [HEIGHT,REST.model_copy(update={"quote":"pelota"})]):
            with self.assertRaises(InterpretationError):
                validate(SAVED[1].model_copy(update={"data":data}))
        for phrase in ("con rapidez de 2 m/s","con resistencia del aire","con g = 11"):
            with self.assertRaises(InterpretationError):
                validate(SAVED[1], TEXT + " " + phrase)

    def test_dual_clarification_and_custom_gravity(self):
        spec=local("Un objeto se deja caer. Calcula el tiempo y la rapidez de impacto.")
        self.assertEqual(c.next_question(spec).field,"height")
        updated=c.apply_reply(spec,"height","8 m")
        self.assertIsNone(c.next_question(updated))
        self.assertAlmostEqual(c.solve(updated)[0].answers["impact_speed"], math.sqrt(2*9.8*8))
        self.assertEqual(c.solve(local(TEXT+" Usa g = 4 m/s²."))[0].answers["impact_time"],5)

    def test_other_shared_inputs(self):
        spec=local("Un círculo de radio 2 m. Calcula su área y perímetro.")
        result,_=c.solve(spec)
        self.assertEqual(set(result.answers),{"area","perimeter"})
        self.assertEqual([s.unit for s in result.final()],["m²","m"])

    def test_single_answer_scene_uses_seconds_for_duration(self):
        from backend.academy.scenes import plan_visual_scene
        for quantity in ("rapidez de impacto", "tiempo de caída"):
            text = f"Un objeto se deja caer desde 50 m. Calcula su {quantity}."
            spec = local(text)
            result, _ = c.solve(spec)
            _, script = lessons.build_study(spec, c.REGISTRY["fall"], result, text)
            visual, _ = plan_visual_scene(spec, result, script, text, {})
            scene = visual["scene"]
            self.assertEqual(scene["kind"], "free_fall")
            self.assertAlmostEqual(scene["duration"], math.sqrt(100/9.8), places=4)
            if quantity.startswith("rapidez"):
                self.assertAlmostEqual(scene["v_impact"], math.sqrt(980), places=4)

    def test_inverse_with_si_units(self):
        for text,expected,unit in [
            ("Despeja a en F=ma con F=18 N y m=3 kg",6,"m/s²"),
            ("V=IR, V=12 V, R=6 Ω. Calcula I.",2,"A"),
            ("Despeja t en d=v*t, con v=36 km/h, d=100 m",10,"s"),
            ("Calcula m en F=m·a si F=12 N y a=3 m/s²",4,"kg"),
        ]:
            with self.subTest(text=text):
                result,_=c.solve(c.restore(local(text).model_dump_json()))
                self.assertAlmostEqual(result.answers["answer"],expected)
                self.assertEqual(result.final()[0].unit,unit)

    def test_multiple_parameters_and_exact_roots(self):
        for text,expected in [
            ("Despeja x en a*x + b = c, con a = 2, b = 5 y c = 15.", "5"),
            ("Despeja y de 2x+3y=20 si x=4","4"),
            ("Resuelve x²+y=10 con y=1","-3; 3"),
            ("Despeja z en 3z − 2y = 9, con y = 2","13/3"),
            ("Despeja x en x=2y, con y=4","8"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(c.solve(local(text))[0].answers["answer"],expected)

    def test_unknowns_wrong_units_duplicate_or_insufficient_data(self):
        for text in [
            "Despeja z en 2x+y=7, con y=1",
            "Despeja z en 3x²=12",
            "Resuelve y + 3x² = 12",
            "Resuelve 3x² = 2y",
            "Despeja y en 2x+y=7, con y=1",
            "Despeja x en 2x+y+z=7, con y=1",
            "Despeja x en 2x+y=7, con y=1, y=2",
            "Despeja x en a*x=4, con a=0",
            "Despeja x en a*x=4, con a=2 años",
            "Despeja x en x+y=z, con y=2 kg y z=3 m",
        ]:
            with self.subTest(text=text),self.assertRaises(InterpretationError):
                c.solve(local(text))

    def test_remote_equation_must_match_source(self):
        text="Despeja x en 2x + 3y = 18, si y = 4"
        op=c.OperationSpec(kind="solve_equation",id="answer",title="Solución",variable="x",expression="2*x+3*y=18")
        strategy=c.GeneralStrategy(subject="math",discipline="Álgebra",operations=[op],targets=["answer"])
        p=c.RoutingPlan(tool=c.GENERAL,topic="Álgebra",method="Despeje",target="x",
                        data=[c.Evidence(field="y",quote="y = 4")],strategy=strategy)
        self.assertEqual(c.solve(validate(p,text))[0].answers["answer"],"3")
        for change in ({"variable":"z"},{"expression":"2*x+3*y=17"},{"output_unit":"kg"}):
            changed=strategy.model_copy(update={"operations":[op.model_copy(update=change)]})
            with self.assertRaises(InterpretationError):
                validate(p.model_copy(update={"strategy":changed}),text)

    def test_arbitrary_named_targets_do_not_bypass_solver(self):
        for variable in ("a","z","x()"):
            op=c.OperationSpec(kind="solve_equation",id="answer",title="Despeje",variable=variable,expression="a*x=9")
            comp=c.ComputationPlan(discipline="Álgebra",topic="Despeje",method="Sustitución",
                                   operations=[op],targets=["answer"])
            with self.assertRaises(InterpretationError):
                c.scientific.execute_plan(comp,{"a":c.Datum(label="a",value=3.0)})
