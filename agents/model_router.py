"""Resolve per-role model bindings from profile config."""

from __future__ import annotations

import os
from functools import partial
from pathlib import Path
from typing import Any

from agents.llm_client import (
    FakeLLMClient,
    LLMClient,
    ModelCredentialsError,
    ModelRef,
    OllamaClient,
    default_client_for_provider,
)
from config import MODEL

SPECIALIST_ROLES = frozenset({"code", "research", "write"})


def _parse_secrets_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            out[key] = val
    return out


def secret(name: str) -> str | None:
    """Env wins; else profile secrets.env."""
    from config import SECRETS_PATH

    env = os.environ.get(name)
    if env and env.strip():
        return env.strip()
    try:
        return _parse_secrets_file(SECRETS_PATH).get(name) or None
    except Exception:
        return None


def _load_api_key(ref: ModelRef, base: str) -> str:
    if ref.api_key_keyring:
        from agents.llm_keyring import load_key

        try:
            return load_key(base)
        except RuntimeError:
            raise ModelCredentialsError() from None
    if ref.api_key_env and (key := secret(ref.api_key_env)):
        return key
    raise ModelCredentialsError()


def specialist_model_ref(
    cfg: dict | None,
    role: str,
    *,
    fallback: str = MODEL,
) -> ModelRef:
    role_norm = (role or "").strip().lower()
    models = (cfg or {}).get("models") or {}
    specialists = models.get("specialists") or {}
    data = specialists.get(role_norm) if isinstance(specialists, dict) else None
    return ModelRef.from_mapping(
        data if isinstance(data, dict) else None,
        fallback_model=fallback,
    )


class ModelRouter:
    """Map specialist role → provider/model + LLMClient."""

    def __init__(
        self,
        cfg: dict | None = None,
        *,
        fallback_model: str = MODEL,
        fake_clients: dict[str, FakeLLMClient] | None = None,
    ) -> None:
        self.cfg = cfg or {}
        self.fallback_model = fallback_model
        self._fakes = dict(fake_clients or {})

    def resolve(self, role: str) -> ModelRef:
        return specialist_model_ref(
            self.cfg, role, fallback=self.fallback_model
        )

    def client_for(
        self,
        ref: ModelRef,
        *,
        role: str | None = None,
    ) -> tuple[LLMClient, str | None]:
        """Return (client, fallback_note). Note set when degraded to Ollama."""
        provider = (ref.provider or "ollama").strip().lower()

        if provider == "fake":
            key = (role or "").strip().lower() or "_default"
            fake = self._fakes.get(key) or self._fakes.get("_default")
            if fake is None:
                fake = FakeLLMClient()
                self._fakes[key] = fake
            return fake, None

        if provider == "http_chat":
            base = (ref.base_url or "").strip()
            if not base:
                return (
                    OllamaClient(),
                    "http_chat missing base_url; fell back to ollama",
                )
            from agents.http_chat import HttpChatClient

            loader = None
            if ref.api_key_keyring or ref.api_key_env:
                loader = partial(_load_api_key, ref, base)
            return HttpChatClient(base_url=base, api_key_loader=loader), None

        client = default_client_for_provider(provider)
        return client, None

    def resolve_client(
        self,
        role: str,
    ) -> tuple[ModelRef, LLMClient, str | None]:
        ref = self.resolve(role)
        client, note = self.client_for(ref, role=role)
        if note and "ollama" in note:
            ref = ModelRef(
                provider="ollama",
                model=ref.model or self.fallback_model,
            )
        return ref, client, note
