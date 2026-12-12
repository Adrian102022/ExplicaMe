"""Local end-to-end regression. Real provider measurements are separate evidence."""
import io
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.main import create_app
from backend.academy.coordinator import REGISTRY, equation_notation
from backend.academy.methods import cited_quantity
from backend.services.openrouter import InterpretationError
from backend.services.voice import timestamps, VoiceError


class EvidenceChecks(unittest.TestCase):
    def test_source_measurements_and_context(self):
        for key, phrase, number, expected, unit in [
            ("height", "a 120 metros", "120", 120, "m"),
            ("resistance", "de 6 Ω", "6", 6, "Ω"),
            ("voltage", "de 12 mV", "12", .012, "V"),
            ("gravity", "g = 9.8 m/s^2", "9.8", 9.8, "m/s²"),
        ]:
            for quote in (number, phrase):
                d = cited_quantity(key, "Medida " + phrase + ".", quote)
                self.assertEqual((d.value, d.unit), (expected, unit))

    def test_ambiguous_changed_or_incomplete_citations(self):
        for source, quote in [
            ("120 m", "20 m"), ("120 m", "20"), ("120 m/s", "120 m"),
            ("120 m y 120 kg", "120"), ("120 kg", "120"), ("120.1 m", "120"),
            ("120 m y 30 m", "120 m"), ("120 km", "120 m"), ("-120 m", "120 m"),
        ]:
            with self.subTest(source=source, quote=quote), self.assertRaises(InterpretationError):
                cited_quantity("height", source, quote)

    def test_equation_keeps_signs_coefficients_and_exponents(self):
        reference = equation_notation("x² − 5x + 6 = 0")
        self.assertEqual(reference, equation_notation("x^2-5x+6=0"))
        for other in ("x² + 5x + 6 = 0", "x³ - 5x + 6 = 0", "x² - 5x + 6 = 1"):
            self.assertNotEqual(reference, equation_notation(other))

    def test_equivalent_and_natural_equation_and_integral_citations(self):
        from backend.academy.coordinator import (
            Evidence, RoutingPlan, _definite_integral_citation_matches,
            _symbolic_equation_citation_matches, remote_plan,
        )

        # Equivalent symbolic_equation citations accepted
        for data in (
            {"expression": "3x^2 - 12x + 9 = 0"},
            {"equation": "3*x² − 12·x + 9 = 0"},
            {"ecuacion": "Resuelve 3x² - 12x + 9 = 0."},
            {"expression": "0 = 3x^2 - 12x + 9"},
        ):
            self.assertTrue(_symbolic_equation_citation_matches("3x² - 12x + 9 = 0", data), data)
        # Incomplete or altered equations still rejected
        for bad in (
            {"expression": "3x² - 12x + 9"},
            {"expression": "3x² + 12x + 9 = 0"},
            {"expression": "3x² - 12x + 9 = 1"},
        ):
            self.assertFalse(_symbolic_equation_citation_matches("3x² - 12x + 9 = 0", bad), bad)

        # Equivalent definite_integral citations accepted (natural, ASCII, Unicode bounds, interval, split fields)
        prompt = "Calcula la integral definida de x² de 0 a 3."
        expected = REGISTRY["definite_integral"].read(REGISTRY["definite_integral"], prompt)["expression"].evidence
        for data in (
            {"expression": "x² de 0 a 3"},
            {"integral": "x^2 dx de 0 a 3"},
            {"expression": "∫_0^3 x^2 dx"},
            {"expression": "x² en [0, 3]"},
            {"integrand": "x²", "lower": "0", "upper": "3"},
            {"expression": "x^2", "upper": "3", "lower": "0"},
        ):
            self.assertTrue(_definite_integral_citation_matches(expected, data, prompt), data)
        # Missing or wrong bounds still rejected
        for bad in (
            {"expression": "x²"},
            {"expression": "x² de 0 a 5"},
            {"integrand": "x²", "lower": "3", "upper": "0"},
            {"integrand": "x³", "lower": "0", "upper": "3"},
        ):
            self.assertFalse(_definite_integral_citation_matches(expected, bad, prompt), bad)

        # Full remote_plan integration with mocked OpenRouter (zero network)
        fake_plan = RoutingPlan(
            tool="definite_integral", topic="Integral definida", method="Regla de Barrow",
            target="answer",
            data=[Evidence(field="integral", quote="x^2 dx de 0 a 3")],
        )
        with patch("backend.services.openrouter.request_structured",
                   side_effect=lambda *a, metadata=None, **kw: (metadata.update({"model": "qwen/qwen4-35b-a3b"}) if metadata is not None else None) or fake_plan):
            plan = remote_plan(prompt, "auto", "high", ("fake", "qwen/qwen4-35b-a3b", None))
        self.assertEqual(plan.tool, "definite_integral")
        self.assertEqual(plan.inputs["expression"].evidence, expected)

    def test_fall_substitution_and_identity(self):
        tool = REGISTRY["fall"]
        values = tool.read(tool, "Una esfera de 3 kg se deja caer desde 120 metros. Calcula el tiempo de caída.")
        solution = tool.solve(tool, values)
        self.assertEqual(solution.steps[0].substitution, "2 × 120 m / (9.8 m/s²)")
        self.assertAlmostEqual(solution.steps[0].value, solution.answers["answer"]**2)
        self.assertAlmostEqual(4.9 * solution.answers["answer"]**2, 120)


class GeneralistTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, EXPLICAME_INTERPRETER="local", EXPLICAME_EDUCATOR="local"))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client=self.enterContext(TestClient(create_app(self.root)))

    def run_problem(self, statement="", *, attachment=None):
        if attachment:
            created=self.client.post("/api/projects",files=[("prompt",(None,statement)),("materials",attachment)])
        else:
            created=self.client.post("/api/projects",json={"prompt":statement})
        self.assertEqual(created.status_code,201,created.text)
        url="/api/projects/"+created.json()["id"]
        self.assertEqual(self.client.post(url+"/generate").status_code,202)
        return url,self.client.get(url).json()

    def test_distinct_problem_domains(self):
        tasks=(
            ("Una caja de 6 kg se deja caer desde 120 m. Calcula el tiempo de caída.",
                "fall",math.sqrt(240/9.8)),
            ("Resuelve x² − 5x + 6 = 0.","symbolic_equation","2; 3"),
            ("Integra x² de 0 a 3.","definite_integral","9"),
            ("Calcula la fuerza neta de una masa de 18 kg a 1.5 m/s².","force",27.0),
            ("Una fuente de 12 V alimenta una resistencia de 6 Ω. Calcula la corriente.","ohm_relation",2.0),
            ("Calcula la probabilidad con 3 casos favorables de 8 resultados equiprobables.","laplace","3/8"),
        )
        for prompt,key,expected in tasks:
            with self.subTest(method=key):
                url,saved=self.run_problem(prompt)
                self.assertEqual(saved["phase"],"script",saved["error"])
                self.assertEqual(saved["explanation"]["problem_spec"]["tool"],key)
                self.assertEqual(saved["explanation"]["verification"]["status"],"verified")
                pack=saved["educational_package"]
                result=list(pack["solution"]["answers"].values())[0]
                if isinstance(expected,str):
                    self.assertEqual(result,expected)
                else:
                    self.assertAlmostEqual(result,expected)
                self.assertEqual(pack["provider"],"local")
                for item in pack["quiz"]:
                    steps={s["id"]:s["display"] for s in pack["exercises"][item["exercise"]]["solution"]["steps"]}
                    self.assertEqual(item["options"][item["correct_index"]],steps[item["quantity"]])
                self.assertEqual(self.client.get(url).json()["educational_package"],pack)

    def test_ohm_inverse_and_only_missing_quantity(self):
        _,project=self.run_problem("Ley de Ohm. Calcula la resistencia si el voltaje es 12 V y la corriente es 2 A.")
        self.assertEqual(project["explanation"]["results"]["answer"],6)
        url,project=self.run_problem("Ley de Ohm. Calcula la corriente en una resistencia de 6 Ω.")
        self.assertEqual(project["clarification"]["field"],"voltage")
        self.assertEqual(self.client.post(url+"/clarification",json={"field":"voltage","answer":"12 V"}).status_code,202)
        self.assertEqual(self.client.get(url).json()["explanation"]["results"]["answer"],2)

    @unittest.skipUnless(sys.platform=="win32", "El OCR de esta ruta usa Windows")
    def test_image_only_runs_real_windows_ocr(self):
        image=Image.new("RGB",(1600,320),"white")
        ImageDraw.Draw(image).multiline_text((40,50),
            "Un objeto se deja caer desde 120 metros.\nCalcula el tiempo hasta tocar el suelo.",
            fill="black",font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",55),spacing=25)
        data=io.BytesIO()
        image.save(data,"JPEG")
        _,project=self.run_problem(attachment=("ejercicio.jpg",data.getvalue(),"image/jpeg"))
        self.assertEqual(project["phase"],"script",project["error"])
        self.assertEqual(project["explanation"]["input_sources"][0]["kind"],"windows_ocr")
        self.assertIn("120 metros",project["explanation"]["source_text"])
        self.assertAlmostEqual(project["explanation"]["results"]["answer"],math.sqrt(240/9.8))

    def test_pdf_without_typed_statement(self):
        writer=PdfWriter()
        page=writer.add_blank_page(width=640,height=400)
        page[NameObject("/Resources")]=DictionaryObject({
            NameObject("/Font"):DictionaryObject({
                NameObject("/F1"):DictionaryObject({
                    NameObject("/Type"):NameObject("/Font"),
                    NameObject("/Subtype"):NameObject("/Type1"),
                    NameObject("/BaseFont"):NameObject("/Helvetica"),
                })
            })
        })
        content=DecodedStreamObject()
        content.set_data(b"BT /F1 18 Tf 20 300 Td (Calcula 3/4 + 2/5.) Tj ET")
        page[NameObject("/Contents")]=content
        PDF=io.BytesIO()
        writer.write(PDF)
        _,p=self.run_problem(attachment=("problema.pdf",PDF.getvalue(),"application/pdf"))
        self.assertEqual(p["phase"],"script",p["error"])
        self.assertEqual(p["explanation"]["results"]["answer"],"23/20")
        self.assertEqual(p["explanation"]["input_sources"][0]["kind"],"pdf_text")

    def test_no_claim_for_unsupported_math(self):
        _,p=self.run_problem("Calcula la magnetización de este material con un campo oscilante y sin datos adicionales.")
        self.assertEqual(p["status"],"failed")
        self.assertIsNone(p["educational_package"])

    def test_quadratic_without_real_roots(self):
        _,p=self.run_problem("Resuelve x² + 1 = 0.")
        self.assertEqual(p["explanation"]["results"]["answer"], "Sin raíces reales")

    def test_alignment_validation_without_api(self):
        raw={"characters":list("Hola mundo"),"character_start_times_seconds":[i/10 for i in range(10)],
             "character_end_times_seconds":[(i+1)/10 for i in range(10)]}
        self.assertEqual(timestamps({"alignment":raw},"Hola mundo"),raw)
        with self.assertRaises(VoiceError):
            timestamps({"alignment":raw},"Hola alumno")

