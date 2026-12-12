"""Focused offline tests for ElevenLabs narration optimization, bundled engine, and Render readiness."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.academy.studio import skill_status
from backend.main import create_app
from backend.services.narration_optimizer import (
    NarrationOptimization,
    deterministic_spoken_rewrite,
    optimize_narration,
    validate_narration_rewrite,
)
from backend.services import workflow
from explicame.config import ENGINE_DIR, ROOT, default_data_dir


class NarrationOptimizerAndRenderTests(unittest.TestCase):
    def test_1_deterministic_and_ai_mocked_narration_optimizer_without_credits(self):
        anchors = ["observa", "sustituye", "calcula", "comprueba", "resultado"]
        original = (
            "¿Cómo se descompone esta fuerza? Observa los datos: fuerza de 60 N y ángulo de 40°. "
            "Sustituye en Fx = F × cos(θ) y F = m × a con gravedad 9.8 m/s². "
            "Calcula paso a paso para x² y comprueba el resultado: Fx vale 45.96 N y Fy vale 38.57 N."
        )
        # 1a. Deterministic Mexican Spanish rewrite (zero API calls)
        spoken = deterministic_spoken_rewrite(original)
        self.assertIn("cuarenta grados", spoken.lower())
        self.assertIn("nueve punto ocho metros por segundo al cuadrado", spoken.lower())
        self.assertIn("cuarenta y cinco punto noventa y seis newtons", spoken.lower())
        self.assertIn("equis al cuadrado", spoken.lower())
        self.assertIn("la fuerza es igual a la masa multiplicada por la aceleración", spoken.lower())
        validated = validate_narration_rewrite(
            original, spoken, anchors, verified_numbers=[60.0, 40.0, 9.8, 45.96, 38.57]
        )
        self.assertTrue(len(validated) >= 40)

        # 1b. AI-mocked optimization (OpenRouter Qwen4 mocked) + guard against invented numbers or dropped anchors
        ai_text = (
            "¿Cómo se descompone esta fuerza? Observa con atención los datos: una fuerza de sesenta newtons "
            "y un ángulo de cuarenta grados. Sustituye esos valores en la fórmula, tomando una gravedad de "
            "nueve punto ocho metros por segundo al cuadrado. Calcula cada operación con calma para equis al cuadrado. "
            "Por último, comprueba todo. El resultado es claro: cuarenta y cinco punto noventa y seis newtons y "
            "treinta y ocho punto cincuenta y siete newtons."
        )
        env_ok = {"EXPLICAME_INTERPRETER": "openrouter", "OPENROUTER_API_KEY": "or-dummy-key", "OPENROUTER_MODEL": "qwen/qwen4-35b-a3b"}
        with (
            patch.dict(os.environ, env_ok),
            patch("backend.services.openrouter.request_structured", return_value=NarrationOptimization(spoken_text=ai_text)),
        ):
            res = optimize_narration(original, anchors, topic="Componentes", verified_results={"Fx": 45.96, "Fy": 38.57})
        self.assertEqual(res["optimizer"], "openrouter")
        self.assertIn("cuarenta y cinco punto noventa y seis", res["optimized_script"])

        # Reject fabricated number -> automatic safe fallback to deterministic spoken rewrite
        bad_ai = ai_text.replace("sesenta newtons", "noventa y nueve newtons")
        with (
            patch.dict(os.environ, env_ok),
            patch("backend.services.openrouter.request_structured", return_value=NarrationOptimization(spoken_text=bad_ai)),
        ):
            fallback_res = optimize_narration(original, anchors, topic="Componentes", verified_results={"Fx": 45.96, "Fy": 38.57})
        self.assertEqual(fallback_res["optimizer"], "deterministic")

        # 1c. Dual files saved (`voz-original.txt` and `voz-narracion.txt`) before voice synthesis
        with tempfile.TemporaryDirectory() as td:
            job = Path(td)
            (job / "voz.txt").write_text(original, "utf-8")
            (job / "script.json").write_text(json.dumps({"anchors": anchors}), "utf-8")
            (job / "solution.json").write_text(json.dumps({"results": {"Fx": 45.96, "Fy": 38.57}}), "utf-8")
            with patch.dict(os.environ, {"EXPLICAME_NARRATION_OPTIMIZER": "local"}):
                meta = workflow._prepare_narration_versions(job)
            self.assertEqual((job / "voz-original.txt").read_text("utf-8"), original)
            self.assertEqual((job / "voz-narracion.txt").read_text("utf-8"), meta["optimized_script"])

    def test_2_bundled_engine_compatibility_without_local_codex_skill(self):
        # Verify repo ships self-contained engine runtime (`motor`, `musica`, `scripts`)
        bundled = ROOT / "engine"
        self.assertEqual(ENGINE_DIR, bundled)
        for rel in (
            "motor/explica.js",
            "motor/explica.css",
            "musica/biblioteca.py",
            "musica/catalogo.json",
            "scripts/render.mjs",
            "scripts/voz.py",
            "scripts/mezcla.py",
        ):
            self.assertTrue((bundled / rel).is_file(), f"Falta archivo del motor: {rel}")
        self.assertTrue(skill_status()["videos-explicativos-claude"])

        # Linux Chromium flags and PYTHON_BIN support present in bundled render.mjs
        mjs = (bundled / "scripts" / "render.mjs").read_text("utf-8")
        self.assertIn("--no-sandbox", mjs)
        self.assertIn("--disable-dev-shm-usage", mjs)
        self.assertIn("PYTHON_BIN", mjs)
        self.assertIn("/usr/bin/chromium", mjs)

    def test_3_linux_dependencies_dockerfile_render_yaml_and_secrets_audit(self):
        dockerfile = (ROOT / "Dockerfile").read_text("utf-8")
        self.assertIn("ffmpeg", dockerfile)
        self.assertIn("nodejs", dockerfile)
        self.assertIn("playwright install --with-deps chromium", dockerfile)
        self.assertIn("EXPLICAME_ENGINE=/app/engine", dockerfile)
        self.assertIn("--proxy-headers", dockerfile)

        render_yaml = (ROOT / "render.yaml").read_text("utf-8")
        self.assertIn("healthCheckPath: /api/health", render_yaml)
        self.assertIn("ELEVENLABS_API_KEY", render_yaml)
        self.assertIn("ELEVENLABS_VOICE_ID", render_yaml)
        self.assertIn("OPENROUTER_API_KEY", render_yaml)

        # Ensure .env.example contains zero real secrets
        ex = (ROOT / ".env.example").read_text("utf-8")
        self.assertNotRegex(ex, r"sk-or-v1-[A-Za-z0-9]{10,}|sk_[a-f0-9]{20,}")

    def test_4_and_5_storage_and_server_startup_with_render_proxy_config(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(
                os.environ,
                {
                    "RENDER": "true",
                    "RENDER_EXTERNAL_HOSTNAME": "explicame-prod.onrender.com",
                    "EXPLICAME_DATA": td,
                    "EXPLICAME_VOICE_PROVIDER": "elevenlabs",
                    "EXPLICAME_PLANNER": "general",
                },
            ):
                self.assertEqual(default_data_dir(), Path(td))
                with TestClient(create_app(), base_url="https://explicame-prod.onrender.com") as client:
                    h = client.get("/api/health")
                    self.assertEqual(h.status_code, 200)
                    self.assertEqual(h.json(), {"status": "ok"})

                    caps = client.get("/api/projects/capabilities")
                    self.assertEqual(caps.status_code, 200)
                    self.assertTrue(caps.json()["skills"]["videos-explicativos-claude"])

                    # Verify HTTPS reverse-proxy Origin + Host headers work on Render without 403/400
                    created = client.post(
                        "/api/projects",
                        json={"prompt": "Calcula la derivada de x² + 3x."},
                        headers={
                            "Origin": "https://explicame-prod.onrender.com",
                            "x-forwarded-proto": "https",
                            "x-forwarded-host": "explicame-prod.onrender.com",
                        },
                    )
                    self.assertEqual(created.status_code, 201, created.text)
                    pid = created.json()["id"]

                # Simulate server restart: persisted project remains readable from SQLite storage
                with TestClient(create_app(), base_url="https://explicame-prod.onrender.com") as reopened:
                    listed = reopened.get("/api/projects").json()
                    self.assertEqual([p["id"] for p in listed], [pid])


if __name__ == "__main__":
    unittest.main()
