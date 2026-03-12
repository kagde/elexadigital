"""
Elexa Digital — LLM Engine
============================
Abstraction layer for LLM providers using requests.
Demo: Groq (free) | Production: OpenAI GPT-4 / Claude
"""

import json
import re
import requests
from typing import List, Dict, Optional, Any
from config import settings


class LLMEngine:
    """Unified LLM interface — swap providers via config."""

    def __init__(self):
        self.provider = settings.LLM_PROVIDER
        self.api_key = settings.active_api_key
        self.base_url = settings.active_base_url
        self.model = settings.LLM_MODEL

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        """Send chat completion request to active LLM provider."""
        if self.provider in ("groq", "openai"):
            return self._openai_compatible(messages, temperature, max_tokens, json_mode)
        elif self.provider == "anthropic":
            return self._anthropic(messages, temperature, max_tokens)
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")

    def _openai_compatible(
        self,
        messages: List[Dict],
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        resp = requests.post(url, headers=headers, json=body, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    def _anthropic(
        self, messages: List[Dict], temperature: float, max_tokens: int
    ) -> str:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        system_msg = ""
        chat_msgs = []
        for m in messages:
            if m["role"] == "system":
                system_msg = m["content"]
            else:
                chat_msgs.append(m)
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": chat_msgs,
        }
        if system_msg:
            body["system"] = system_msg
        resp = requests.post(url, headers=headers, json=body, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return data["content"][0]["text"]


llm = LLMEngine()
