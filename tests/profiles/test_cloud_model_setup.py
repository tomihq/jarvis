"""Cloud opt-in, connection checks, and credential recovery."""

import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from agents.llm_client import ModelCredentialsError, ModelRef
from agents.model_router import ModelRouter
from jarvis_cli.setup.model import API_KEY_ENV, TEST_MESSAGE, TEST_TOOLS, configure_model


ENDPOINT = "https://provider.invalid/v1"
CHAT_RESPONSE = b'{"choices":[{"message":{"content":"OK"}}]}'


class TestCloudModelSetup(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "config.json"
        self.path.write_text('{"user_name":"private test context"}', encoding="utf-8")
        self.enterContext(patch("config.CONFIG_PATH", self.path))
        self.enterContext(patch("config.ensure_dirs"))
        self.enterContext(patch.dict(os.environ, {API_KEY_ENV: ""}))
        self.enterContext(patch("sys.stdin", SimpleNamespace(isatty=lambda: True)))
        self.stdout = self.enterContext(patch("sys.stdout", io.StringIO()))
        self.stderr = self.enterContext(patch("sys.stderr", io.StringIO()))
        self.stderr.isatty = lambda: True
        self.password = self.enterContext(
            patch("getpass.getpass", return_value="test-key")
        )
        self.store_key = self.enterContext(patch("jarvis_cli.setup.model.store_key"))
        self.enterContext(patch("jarvis_cli.setup.model.shutil.which", return_value="/usr/bin/secret-tool"))
        self.urlopen = self.enterContext(
            patch("agents.http_chat.urllib.request.urlopen")
        )
        self.urlopen.return_value = io.BytesIO(CHAT_RESPONSE)

    def configure_cloud(self):
        with patch("builtins.input", side_effect=["2", "y", ENDPOINT, "cloud-model"]):
            return configure_model()

    def test_cloud_connection_uses_only_a_synthetic_message_before_saving(self):
        def verify_request(request, *, timeout):
            self.store_key.assert_not_called()
            self.assertNotIn("models", self.path.read_text(encoding="utf-8"))
            self.assertEqual(timeout, 60.0)
            self.assertEqual(request.full_url, ENDPOINT + "/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
            self.assertEqual(
                json.loads(request.data),
                {"model": "cloud-model", "messages": TEST_MESSAGE, "tools": TEST_TOOLS},
            )
            return io.BytesIO(CHAT_RESPONSE)

        self.urlopen.side_effect = verify_request
        self.assertEqual(self.configure_cloud(), 0)
        self.assertIn("memory context", self.stdout.getvalue())
        self.store_key.assert_called_once_with(ENDPOINT, "test-key")
        saved = self.path.read_text(encoding="utf-8")
        self.assertNotIn("test-key", saved)
        coordinator = json.loads(saved)["models"]["coordinator"]
        self.assertTrue(coordinator["api_key_keyring"])
        self.assertEqual(coordinator["model"], "cloud-model")

    def test_rejected_credentials_preserve_the_previous_configuration(self):
        previous = self.path.read_bytes()
        self.urlopen.side_effect = HTTPError(
            ENDPOINT, 401, "Unauthorized", None, io.BytesIO(b"test-key")
        )
        self.assertEqual(self.configure_cloud(), 1)
        self.assertEqual(self.path.read_bytes(), previous)
        self.store_key.assert_not_called()
        self.assertIn("rejected the API key", self.stderr.getvalue())
        self.assertNotIn("test-key", self.stderr.getvalue())

    def test_unavailable_model_preserves_the_previous_configuration(self):
        previous = self.path.read_bytes()
        self.urlopen.side_effect = HTTPError(
            ENDPOINT, 404, "Not Found", None, io.BytesIO(b"unknown model")
        )
        self.assertEqual(self.configure_cloud(), 1)
        self.assertEqual(self.path.read_bytes(), previous)
        self.store_key.assert_not_called()
        self.assertIn("Check the provider URL, model ID", self.stderr.getvalue())

    def test_rate_limit_or_billing_failure_suggests_project_checks(self):
        self.urlopen.side_effect = HTTPError(
            ENDPOINT, 429, "Too Many Requests", None, io.BytesIO(b"test-key")
        )
        self.assertEqual(self.configure_cloud(), 1)
        self.assertIn("HTTP 429", self.stderr.getvalue())
        self.assertIn("billing", self.stderr.getvalue())
        self.assertNotIn("test-key", self.stderr.getvalue())
        self.store_key.assert_not_called()

    def test_timeout_explains_the_connection_failure(self):
        self.urlopen.side_effect = TimeoutError
        self.assertEqual(self.configure_cloud(), 1)
        self.assertIn("timed out", self.stderr.getvalue())
        self.store_key.assert_not_called()

    def test_cloud_requires_consent_before_asking_for_credentials(self):
        previous = self.path.read_bytes()
        with patch("builtins.input", side_effect=["2", ""]):
            self.assertEqual(configure_model(), 1)
        self.assertEqual(self.path.read_bytes(), previous)
        self.password.assert_not_called()
        self.store_key.assert_not_called()
        self.urlopen.assert_not_called()

    def test_environment_key_is_verified_without_using_the_keyring(self):
        with patch.dict(os.environ, {API_KEY_ENV: "env-test-key"}):
            self.password.return_value = ""
            self.assertEqual(self.configure_cloud(), 0)
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer env-test-key")
        self.store_key.assert_not_called()
        config = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(config["models"]["coordinator"]["api_key_env"], API_KEY_ENV)

    def test_cloud_preset_requires_only_model_and_key_after_consent(self):
        with patch("builtins.input", side_effect=["4", "y", "cloud-model"]):
            self.assertEqual(configure_model(), 0)
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.groq.com/openai/v1/chat/completions")


class TestCloudCredentials(TestCase):
    def test_keyring_failure_is_recoverable_on_the_same_client(self):
        ref = ModelRef("http_chat", "cloud-model", ENDPOINT, api_key_keyring=True)
        with (
            patch(
                "agents.llm_keyring.load_key",
                side_effect=[RuntimeError("locked keyring"), "test-key"],
            ) as load_key,
            patch("agents.http_chat.urllib.request.urlopen") as urlopen,
        ):
            client, _ = ModelRouter().client_for(ref)
            load_key.assert_not_called()
            messages = [{"role": "user", "content": "A test message"}]
            with self.assertRaisesRegex(ModelCredentialsError, "unlock the Linux keyring"):
                client.chat(messages, model=ref.model)
            urlopen.assert_not_called()
            urlopen.return_value = io.BytesIO(CHAT_RESPONSE)
            response = client.chat(messages, model=ref.model)
            self.assertEqual(response.message.content, "OK")
