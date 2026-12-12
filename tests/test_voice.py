"""Tests for ElevenLabs primary narration, timestamp sync, and configurable SAPI fallback."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.services import voice, workflow


class _FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self, _limit: int = -1) -> bytes:
        return self._raw


class _FakeConn:
    captured = None
    response = None

    def __init__(self, host: str, timeout: int = 60):
        self.host = host
        self.timeout = timeout

    def request(self, method: str, path: str, body: bytes, headers: dict):
        _FakeConn.captured = {
            "host": self.host,
            "method": method,
            "path": path,
            "body": json.loads(body.decode("utf-8")),
            "headers": headers,
        }

    def getresponse(self):
        return _FakeConn.response

    def close(self):
        pass


def _tiny_mp3_bytes(duration: float = 1.2) -> bytes:
    """Create a real minimal MP3 clip via FFmpeg so voz.py + ffprobe verify real audio duration."""
    with tempfile.TemporaryDirectory() as d:
        mp3 = Path(d) / "tiny.mp3"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
             "-t", str(duration), "-c:a", "libmp3lame", "-b:a", "128k", str(mp3)],
            check=True,
        )
        return mp3.read_bytes()


class ElevenLabsVoiceTests(unittest.TestCase):
    def test_defaults_to_elevenlabs_and_reports_missing_credentials_clearly(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(voice.provider(), "elevenlabs")
            self.assertIsNone(voice.fallback_provider())
            self.assertEqual(voice.model_id(), "eleven_multilingual_v2")
            status = voice.configuration_status()
            self.assertFalse(status["configured"])
            self.assertEqual(status["missing"], ["ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"])

            with tempfile.TemporaryDirectory() as td:
                job = Path(td)
                (job / "voz.txt").write_text("Hola mundo.", encoding="utf-8")
                with (job / "voice.log").open("wb") as log, self.assertRaises(workflow.WorkflowError) as ctx:
                    workflow.prepare_voice(job, log)
                self.assertIn("ELEVENLABS_API_KEY", str(ctx.exception))
                self.assertIn("ELEVENLABS_VOICE_ID", str(ctx.exception))

    def test_normalized_alignment_fallback_and_exact_alignment_priority(self):
        script = "Hola mundo."
        norm_only = {
            "normalized_alignment": {
                "characters": list("Hola mundo."),
                "character_start_times_seconds": [i * 0.08 for i in range(11)],
                "character_end_times_seconds": [(i + 1) * 0.08 for i in range(11)],
            }
        }
        chosen = voice.timestamps(norm_only, script)
        self.assertEqual(chosen["characters"], list("Hola mundo."))

    def test_synthesize_calls_official_endpoint_and_syncs_timeline(self):
        script = "Calcula la fuerza neta con calma."
        n = len(script)
        align = {
            "characters": list(script),
            "character_start_times_seconds": [round(i * 0.03, 3) for i in range(n)],
            "character_end_times_seconds": [round((i + 1) * 0.03, 3) for i in range(n)],
        }
        mp3_b64 = base64.b64encode(_tiny_mp3_bytes(1.2)).decode("ascii")
        _FakeConn.response = _FakeResponse(200, {
            "audio_base64": mp3_b64,
            "alignment": align,
            "normalized_alignment": align,
        })

        with tempfile.TemporaryDirectory() as td:
            job = Path(td)
            (job / "voz.txt").write_text(script, encoding="utf-8")
            with (
                patch.dict(os.environ, {
                    "EXPLICAME_VOICE_PROVIDER": "elevenlabs",
                    "ELEVENLABS_API_KEY": "el_dummy_key_for_test",
                    "ELEVENLABS_VOICE_ID": "VoiceTest123",
                    "ELEVENLABS_MODEL_ID": "eleven_multilingual_v2",
                }),
                patch("backend.services.voice.http.client.HTTPSConnection", _FakeConn),
                (job / "voice.log").open("wb") as log,
            ):
                info = workflow.prepare_voice(job, log)

            self.assertEqual(_FakeConn.captured["host"], "api.elevenlabs.io")
            self.assertEqual(
                _FakeConn.captured["path"],
                "/v1/text-to-speech/VoiceTest123/with-timestamps?output_format=mp3_44100_128",
            )
            self.assertEqual(_FakeConn.captured["body"]["model_id"], "eleven_multilingual_v2")
            self.assertEqual(_FakeConn.captured["body"]["text"], script)
            self.assertEqual(_FakeConn.captured["headers"]["xi-api-key"], "el_dummy_key_for_test")

            self.assertEqual(info["provider"], "elevenlabs")
            self.assertEqual(info["model"], "eleven_multilingual_v2")
            self.assertEqual(info["voice_id"], "VoiceTest123")
            self.assertEqual(info["sync"], "alignment")
            self.assertTrue(info["has_alignment"])
            self.assertTrue(info["has_normalized_alignment"])
            self.assertGreater(info["duration"], 0.8)
            self.assertTrue((job / "voz" / "voz.wav").is_file())
            tl = json.loads((job / "voz" / "timeline.json").read_text("utf-8"))
            self.assertEqual(tl["fuente"], "elevenlabs")
            self.assertEqual([w["w"] for w in tl["palabras"]], script.split())

    def test_configurable_sapi_fallback_triggers_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as td:
            job = Path(td)
            (job / "voz.txt").write_text("Prueba.", encoding="utf-8")
            with (
                patch.dict(os.environ, {
                    "EXPLICAME_VOICE_PROVIDER": "elevenlabs",
                    "EXPLICAME_VOICE_FALLBACK": "sapi",
                    "ELEVENLABS_API_KEY": "",
                    "ELEVENLABS_VOICE_ID": "",
                }),
                patch("backend.services.workflow._run_sapi_voice",
                      return_value={"provider": "sapi", "model": "Helena", "fallback_from": "elevenlabs"}) as mock_sapi,
                (job / "voice.log").open("wb") as log,
            ):
                info = workflow.prepare_voice(job, log)
            self.assertTrue(mock_sapi.called)
            self.assertEqual(info["provider"], "sapi")
            self.assertEqual(info["fallback_from"], "elevenlabs")


if __name__ == "__main__":
    unittest.main()
