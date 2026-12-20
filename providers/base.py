"""Vendor-neutral contract every LLM adapter must follow.

Normalised message format (what the rest of the module speaks):
    {"role": "system" | "user" | "assistant" | "tool",
     "content": "text",
     "tool_calls": [{"id": "...", "name": "...", "arguments": {...}}],  # assistant only
     "tool_call_id": "..."}                                             # tool only

Normalised tool spec:
    {"name": "create_partner", "description": "...", "parameters": <JSON schema>}
"""
from dataclasses import dataclass, field
from typing import Any

import requests


class LLMError(Exception):
    """Any failure talking to an LLM backend (network, auth, bad response)."""


@dataclass
class LLMResponse:
    content: str = ''
    tool_calls: list = field(default_factory=list)   # [{"id", "name", "arguments"}]
    usage: dict = field(default_factory=dict)         # {"prompt_tokens", "completion_tokens"}
    finish_reason: str = ''
    raw: Any = None


class BaseLLMAdapter:
    code = None                 # unique key, stored in ai.provider.provider_type
    label = None                # shown in the provider type dropdown
    default_base_url = ''
    requires_api_key = True

    def __init__(self, base_url, api_key=None, timeout=60):
        self.base_url = (base_url or self.default_base_url).rstrip('/')
        self.api_key = api_key
        self.timeout = timeout

    # ---- to implement -------------------------------------------------
    def chat(self, messages, model, tools=None, temperature=None, max_tokens=None, **kwargs):
        """Return an LLMResponse."""
        raise NotImplementedError

    def list_models(self):
        """Return a list of model id strings available on the backend."""
        raise NotImplementedError

    # ---- shared ---------------------------------------------------------
    def test_connection(self):
        return self.list_models()

    def _headers(self):
        return {'Content-Type': 'application/json'}

    def _request(self, method, path, payload=None):
        url = f'{self.base_url}{path}'
        try:
            resp = requests.request(
                method, url, json=payload, headers=self._headers(), timeout=self.timeout)
        except requests.RequestException as e:
            raise LLMError(f'Cannot reach {url}: {e}') from e
        if resp.status_code >= 400:
            raise LLMError(f'{self.label} error {resp.status_code}: {resp.text[:500]}')
        try:
            return resp.json()
        except ValueError as e:
            raise LLMError(f'Invalid JSON from {url}') from e
