"""First-run checkpoints and guided Ollama verification."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from jarvis_cli.setup.capabilities import update_capability
from jarvis_cli.setup.model import TEST_TOOLS, _verify_local_model, configure_model
from jarvis_cli.setup.progress import setup_progress


class TestInitialSetup(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "config.json"
        self.marker = root / ".setup-complete"
        python = root / "python"
        python.touch()
        self.enterContext(patch("config.CONFIG_PATH", self.path))
        self.enterContext(patch("config.ensure_dirs"))
        self.enterContext(patch("jarvis_cli.setup.progress.setup_marker_path", return_value=self.marker))
        self.enterContext(patch("jarvis_cli.setup.progress.venv_python", return_value=python))

    def test_resume_and_finish_keep_chat_and_the_verified_model(self):
        self.assertFalse(setup_progress("voice+chat")["core_ready"])
        self.marker.touch()
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stderr.isatty", return_value=True),
            patch("builtins.input", side_effect=["1", "local-model"]),
            patch("jarvis_cli.setup.model._verify_local_model") as verify,
        ):
            self.assertEqual(configure_model(), 0)
        verify.assert_called_once_with("local-model", offer_download=True)
        update_capability("chat", installed=True, enabled=True)
        self.assertEqual(setup_progress(), {
            "mode": "voice+chat",
            "core_ready": True,
            "model_verified": True,
            "chat_enabled": True,
            "voice_enabled": False,
        })
        self.assertTrue(setup_progress("chat")["model_verified"])
        self.assertEqual(setup_progress("complete")["mode"], "")
        saved = json.loads(self.path.read_text())
        self.assertNotIn("initial_setup", saved)
        self.assertEqual(saved["models"]["coordinator"]["model"], "local-model")
        self.assertTrue(setup_progress()["chat_enabled"])

    def test_failed_model_check_does_not_mark_the_step_complete(self):
        setup_progress("chat")
        previous = self.path.read_bytes()
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stderr.isatty", return_value=True),
            patch("builtins.input", side_effect=["1", "missing-model"]),
            patch("jarvis_cli.setup.model._verify_local_model", side_effect=RuntimeError("Model unavailable")),
        ):
            self.assertEqual(configure_model(), 1)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertFalse(setup_progress()["model_verified"])


class TestOllamaSetup(TestCase):
    def setUp(self):
        class ResponseError(Exception):
            status_code = 404

        self.client = Mock()
        self.client.show.side_effect = ResponseError
        self.client.chat.return_value = SimpleNamespace(message=SimpleNamespace(content="OK"))
        self.enterContext(patch.dict(sys.modules, {
            "ollama": SimpleNamespace(Client=Mock(return_value=self.client), ResponseError=ResponseError),
            "httpx": SimpleNamespace(RequestError=OSError),
        }))
        self.enterContext(patch("jarvis_cli.setup.model.shutil.which", return_value="/usr/bin/ollama"))
        self.download = self.enterContext(patch("jarvis_cli.setup.model.subprocess.run"))

    def test_download_requires_consent_and_runs_before_tool_probe(self):
        with patch("builtins.input", return_value="n"):
            with self.assertRaisesRegex(RuntimeError, "ollama pull"):
                _verify_local_model("local-model", offer_download=True)
        self.download.assert_not_called()
        self.client.chat.assert_not_called()

        with patch("builtins.input", return_value="y"):
            _verify_local_model("local-model", offer_download=True)
        self.download.assert_called_once_with(["ollama", "pull", "local-model"], check=True)
        self.assertEqual(self.client.chat.call_args.kwargs["tools"], TEST_TOOLS)
