"""Offline transport checks. No successful model completion is fabricated."""
import os
import json
from unittest.mock import Mock
import unittest
from unittest.mock import patch

from backend.schemas.intelligence import ProblemSpec
from backend.services import openrouter
from backend.services.intelligence import calculate, interpret


class OpenRouterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "EXPLICAME_INTERPRETER": "openrouter", "OPENROUTER_MODEL": "fixture/model",
            "OPENROUTER_API_KEY": "offline-only",
        }))
        self.transport = self.enterContext(patch("backend.services.openrouter.http.client.HTTPSConnection"))
        self.connection = self.transport.return_value
        self.response = self.connection.getresponse.return_value
        self.sleep = self.enterContext(patch("backend.services.openrouter.time.sleep"))

    def reject(self, message):
        with self.assertRaisesRegex(openrouter.InterpretationError, message) as caught:
            interpret("Una pelota sale del suelo a 20 m/s con 40°.")
        self.assertNotIn("offline-only", str(caught.exception))

    def test_local_check_and_invalid_config_never_use_network(self):
        self.assertEqual(openrouter.configuration()[1], "fixture/model")
        for field, value in [("OPENROUTER_API_KEY", ""), ("OPENROUTER_MODEL", ""),
                             ("OPENROUTER_MODEL", "bad model"), ("OPENROUTER_API_KEY", "bad\nheader")]:
            with patch.dict(os.environ, {field: value}):
                self.reject(field)
        del os.environ["EXPLICAME_INTERPRETER"]
        self.assertIsNone(openrouter.configuration())
        self.transport.assert_not_called()

    def test_short_retry_once_on_transient_http_errors(self):
        for status in [429, 502, 503]:
            with self.subTest(status=status):
                self.transport.reset_mock()
                self.sleep.reset_mock()
                self.response.status = status
                self.response.getheader.return_value = "2"
                self.reject("OpenRouter")
                self.assertEqual(self.connection.request.call_count, 2)
                self.assertEqual(self.connection.close.call_count, 2)
                self.sleep.assert_called_once_with(2)

    def test_no_repeat_on_long_wait_timeout_and_permanent_errors(self):
        for status in [400, 401, 402, 403, 404, 408, 429, 503]:
            self.transport.reset_mock()
            self.response.status = status
            self.response.getheader.return_value = "60"
            self.reject("OpenRouter")
            self.assertEqual(self.connection.request.call_count, 1)
            self.response.read.assert_called_once_with(8193)
        self.transport.reset_mock()
        self.connection.getresponse.side_effect = TimeoutError("offline-only")
        self.reject("tardó")
        self.connection.request.assert_called_once()
        self.sleep.assert_not_called()

    def test_bad_body_and_credential_echo_are_rejected(self):
        self.response.status = 200
        for body in [b"not-json", b'{"error":{"message":"offline-only"}}', b'{"choices":[]}',
                     b'{"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"offline-only"}}]}',
                     b"x" * (openrouter.MAX_RESPONSE_BYTES + 1)]:
            self.response.read.return_value = body
            self.reject("inválida")
        self.sleep.assert_not_called()

    def test_diagnostics_do_not_echo_private_fields(self):
        self.response.status = 502
        self.response.getheader.return_value = "60"
        self.response.read.return_value = json.dumps({"error": {
            "code": 429, "message": "Bearer offline-only", "metadata": {
                "raw": "private prompt", "error_type": "provider_unavailable",
                "provider_code": "offline-only"}}}).encode()
        with self.assertLogs(openrouter.logger) as logs:
            self.reject("HTTP 502 .*API 429 .*provider_unavailable")
        output = str(logs.output)
        self.assertIn("HTTP 502", output)
        for secret in ["offline-only", "private prompt", "Bearer"]:
            self.assertNotIn(secret, output)

    def test_unknown_status_and_embedded_errors(self):
        self.response.status = 529
        for raw in [b"<html>offline-only", b"x"*8193, b'{"error":{"metadata":{"error_type":"offline-only"}}}']:
            self.response.read.return_value = raw
            self.reject("HTTP 529")
        self.response.status = 200
        self.response.read.return_value = b'{"error":{"code":503,"message":"offline-only"}}'
        self.reject("HTTP 200 .*API 503")

    def test_media_cannot_inherit_openrouter_variables(self):
        env = openrouter.media_environment()
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertNotIn("OPENROUTER_MODEL", env)
        self.assertEqual(os.getenv("OPENROUTER_API_KEY"), "offline-only")

    def test_qwen_default_json_selection(self):
        from backend.services.intelligence import extract_local
        os.environ.pop("OPENROUTER_QWEN_EXTRACTION", None)
        os.environ["OPENROUTER_MODEL"] = openrouter.QWEN
        prompt = "Una pelota sale del suelo a 20 m/s con 40°."
        self.response.status = 200
        self.response.read.return_value = json.dumps({"model": openrouter.QWEN, "choices": [{
            "finish_reason": "stop", "message": {"role": "assistant",
            "content": extract_local(prompt).model_dump_json()}}]}).encode()
        spec = interpret(prompt)
        self.connection.request.assert_called_once()
        request = json.loads(self.connection.request.call_args.args[2])
        self.assertFalse({"tools", "tool_choice", "reasoning"}.intersection(request))
        self.assertEqual(request["response_format"]["type"], "json_schema")
        fmt = request["response_format"]["json_schema"]
        self.assertTrue(fmt["strict"])
        self.assertFalse(fmt["schema"]["additionalProperties"])
        self.assertEqual(fmt["schema"]["properties"]["tool"]["enum"], ["solve_projectile", "none"])
        self.assertEqual(spec.interpreter_model, openrouter.QWEN)
        self.assertAlmostEqual(calculate(spec)[0]["results"]["range"], 40.1962348, places=5)

    def test_qwen_json_rejects_invalid_selection_and_injected_results(self):
        from backend.services.intelligence import extract_local
        args = extract_local("Una pelota sale del suelo a 20 m/s con 40°.").model_dump()
        self.response.status = 200
        with patch.dict(os.environ, OPENROUTER_MODEL=openrouter.QWEN, OPENROUTER_QWEN_EXTRACTION="json_schema"):
            for change in [{"tool": "untrusted"}, {"tool": "none"}, {"range": 999}]:
                with self.subTest(change=change):
                    self.response.read.return_value = json.dumps({"model": openrouter.QWEN, "choices": [{
                        "finish_reason": "stop", "message": {"role": "assistant",
                        "content": json.dumps(dict(args, **change))}}]}).encode()
                    self.reject("inválida")

    def test_qwen_tool_arguments_are_validated_before_solver(self):
        from backend.services.intelligence import extract_local
        prompt = "Una pelota sale del suelo a 20 m/s con 40°."
        args = extract_local(prompt).model_dump()
        self.response.status = 200
        for tool in ["solve_projectile", "untrusted"]:
            call = {"type": "function", "function": {"name": "select_solver",
                    "arguments": json.dumps(dict(args, tool=tool))}}
            self.response.read.return_value = json.dumps({"model": openrouter.QWEN, "choices": [{
                "finish_reason": "tool_calls", "message": {"role": "assistant", "tool_calls": [call]}}]}).encode()
            with patch.dict(os.environ, OPENROUTER_MODEL=openrouter.QWEN, OPENROUTER_QWEN_EXTRACTION="tools"):
                if tool == "untrusted":
                    self.reject("inválida")
                else:
                    spec = interpret(prompt)
                    self.assertEqual(spec.interpreter_model, openrouter.QWEN)
                    self.assertAlmostEqual(calculate(spec)[0]["results"]["range"], 40.1962348, places=5)
        request = json.loads(self.connection.request.call_args.args[2])
        self.assertEqual(request["tool_choice"]["function"]["name"], "select_solver")
        self.assertNotIn("response_format", request)

    def test_reasoning_downgrade_then_backup_records_returned_model(self):
        from backend.services.pedagogy import write_lesson
        from tests.test_education import EducationTests
        with patch.dict(os.environ, EXPLICAME_INTERPRETER="local"):
            spec = interpret("Una pelota sale del suelo a 20 m/s con 40°.")
        lesson = EducationTests.teaching_fixture()
        rejected, unavailable, backup = Mock(status=400), Mock(status=503), Mock(status=200)
        unavailable.getheader.return_value = "0"
        actual = "openai/gpt-4.1-mini-2025-04-14"
        backup.read.return_value = json.dumps({"model": actual, "choices": [{"finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps(lesson)}}]}).encode()
        self.connection.getresponse.side_effect = [rejected, unavailable, backup]
        with patch.dict(os.environ, EXPLICAME_EDUCATOR="openrouter", OPENROUTER_MODEL=openrouter.QWEN,
                        OPENROUTER_FALLBACK_MODEL="openai/gpt-4.1-mini", OPENROUTER_PEDAGOGY_REASONING="none", OPENROUTER_RETRY="1"):
            _, provider, model, _ = write_lesson(spec, "students", calculate(spec)[0])
        self.assertEqual((provider, model), ("openrouter", actual))
        a, b, c = [json.loads(call.args[2]) for call in self.connection.request.call_args_list]
        self.assertEqual(a["reasoning"]["effort"], "none")
        self.assertEqual([r["max_completion_tokens"] for r in (a, b, c)], [2048] * 3)
        self.assertEqual(b["model"], openrouter.QWEN)
        self.assertEqual(c["model"], "openai/gpt-4.1-mini")
        self.assertEqual(b["reasoning"]["effort"], "low")
        self.assertNotIn("reasoning", c)
        for request in [a, b, c]:
            self.assertEqual(request["response_format"]["type"], "json_schema")

    def test_truncated_educator_tries_backup_once_and_keeps_usage(self):
        from backend.services.pedagogy import write_lesson

        with patch.dict(os.environ, EXPLICAME_INTERPRETER="local"):
            spec = interpret("Una pelota sale del suelo a 20 m/s con 40°.")
        truncated, invalid = Mock(status=200), Mock(status=200)
        truncated.read.return_value = json.dumps({
            "model": openrouter.QWEN, "choices": [{"finish_reason": "length", "message": {}}],
            "usage": {"completion_tokens": 2048, "cost": .00018,
                      "completion_tokens_details": {"reasoning_tokens": 2000}},
        }).encode()
        invalid.read.return_value = b'{"choices":[]}'
        self.connection.getresponse.side_effect = [truncated, invalid]
        attempts = []
        with patch.dict(os.environ, EXPLICAME_EDUCATOR="openrouter", OPENROUTER_MODEL=openrouter.QWEN,
                        OPENROUTER_FALLBACK_MODEL=openrouter.BACKUP, OPENROUTER_RETRY="1"):
            _, provider, model, script = write_lesson(spec, "students", calculate(spec)[0], attempts=attempts)
        self.assertEqual(self.connection.request.call_count, 2)
        self.assertEqual([a["sent_model"] for a in attempts], [openrouter.QWEN, openrouter.BACKUP])
        self.assertEqual(attempts[0]["finish_reason"], "length")
        self.assertEqual(attempts[0]["visible_tokens"], 48)
        self.assertEqual(attempts[0]["cost"], .00018)
        self.assertEqual((provider, model), ("local_fallback", None))
        self.assertIn("alcance", script["text"])

    def test_single_attempt_mode_blocks_model_and_reasoning_retries(self):
        from backend.services.pedagogy import write_lesson
        self.response.status = 503
        self.response.getheader.return_value = "0"
        with patch.dict(os.environ, EXPLICAME_INTERPRETER="local"):
            spec = interpret("Una pelota sale del suelo a 20 m/s con 40°.")
        with patch.dict(os.environ, OPENROUTER_RETRY="0", OPENROUTER_MODEL=openrouter.QWEN,
                        EXPLICAME_EDUCATOR="openrouter", OPENROUTER_REASONING="low",
                        OPENROUTER_FALLBACK_MODEL="openai/gpt-4.1-mini"):
            with self.assertRaises(openrouter.InterpretationError):
                interpret("Una pelota sale del suelo a 20 m/s con 40°.")
            self.connection.request.assert_called_once()
            self.response.status = 422
            _, provider, model, _ = write_lesson(spec, "students", calculate(spec)[0])
            self.assertEqual((provider, model), ("local_fallback", None))
            self.assertEqual(self.connection.request.call_count, 2)

    def test_live_probe_never_retries_or_falls_back(self):
        from backend.check_openrouter import main
        self.response.status = 503
        self.response.getheader.return_value = "0"
        with patch.dict(os.environ, OPENROUTER_MODEL=openrouter.QWEN,
                        OPENROUTER_FALLBACK_MODEL="openai/gpt-4.1-mini"), patch("builtins.print"):
            with self.assertRaises(openrouter.InterpretationError):
                main()
        self.connection.request.assert_called_once()
        self.assertEqual(json.loads(self.connection.request.call_args.args[2])["model"], openrouter.QWEN)

    def test_old_projects_retain_the_original_solver(self):
        with patch.dict(os.environ, {"EXPLICAME_INTERPRETER": "local"}):
            original = interpret("Una pelota sale del suelo a 20 m/s con 40°.")
        spec = ProblemSpec.model_validate(original.model_dump(exclude={"tool"}))
        self.assertEqual(spec.tool, "solve_projectile")
        self.assertEqual(calculate(spec)[1]["status"], "verified")
        with self.assertRaises(ValueError):
            calculate(spec.model_copy(update={"tool": "other"}))
        self.transport.assert_not_called()
