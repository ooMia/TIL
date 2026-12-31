"""Swappable OpenAI-compatible LLM vendor adapters (Python 3.12 stdlib only).

Preserves clean separation from core.py so swapping NIM / private free-tier router /
OpenRouter never touches automation logic.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any
import urllib.error
import urllib.request

from PIL import Image

from core import TokenBucket, encode_jpeg_data_url

NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
NIM_DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

# Private free-tier router: set LLM_BASE_URL at run time (no private host is stored here).
ROUTER_BASE_URL = ""
ROUTER_DEFAULT_MODEL = "gemini-3.5-flash-lite"

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Default used during the 2027-01-01 benchmark. For the measured best free fallback pass
# LLM_MODEL=particle-ai/particle-1:free (gemma-4-26b hit shared 429s).
OPENROUTER_DEFAULT_MODEL = "google/gemma-4-26b-a4b-it:free"


class OpenAICompatVLMClient:
    """OpenAI Chat Completions VLM client with TokenBucket + 429/503 backoff."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        rpm: float = 38.0,
        capacity: float = 4.0,
        max_retries: int = 3,
        supports_thinking_toggle: bool = False,
        jpeg_quality: int = 85,
        timeout: float = 45.0,
    ) -> None:
        if not api_key:
            raise RuntimeError("API key is empty for LLM client")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.limiter = TokenBucket(rpm=rpm, capacity=capacity)
        self.max_retries = max_retries
        self.supports_thinking_toggle = supports_thinking_toggle
        self.jpeg_quality = jpeg_quality
        self.timeout = timeout

    def _post_json(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        for attempt in range(self.max_retries + 1):
            self.limiter.acquire()
            req = urllib.request.Request(url=url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    provider = resp.headers.get("X-LLM-Router-Provider")
                    fallback = resp.headers.get("X-LLM-Router-Fallback")
                    if provider is not None or fallback is not None:
                        print(f"[llm] HTTP {resp.status} provider={provider or '?'} fallback={fallback or '?'}")
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")[:300]
                if exc.code in (429, 503) and attempt < self.max_retries:
                    retry_after = exc.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after else 2.0 * (2**attempt)
                    print(f"[llm] HTTP {exc.code} retry {attempt + 1}/{self.max_retries} in {delay:.1f}s")
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"LLM HTTP {exc.code}: {body}") from exc
        raise RuntimeError("unreachable retry loop exit")

    def ask_click(
        self,
        goal: str,
        crop_img: Image.Image,
        offset: tuple[int, int],
        windows: list[dict[str, Any]],
        enable_thinking: bool = False,
    ) -> dict[str, Any]:
        cw, ch = crop_img.size
        prompt = (
            f"Goal: {goal}\n"
            f"This image is the cropped target window ({cw}x{ch}).\n"
            'Return ONLY JSON: {"xy": [x, y], "normalized": true} '
            "with x, y in 0..1000 relative to this cropped window image "
            "(0,0 = top-left of this image, 1000,1000 = bottom-right of this image)."
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0.0,
            "max_tokens": 1024,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": encode_jpeg_data_url(crop_img, self.jpeg_quality)},
                        },
                    ],
                }
            ],
        }
        if self.supports_thinking_toggle:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}

        resp = self._post_json(payload)
        choice = resp["choices"][0]
        finish = choice.get("finish_reason", "?")
        usage = resp.get("usage") or {}
        comp_details = usage.get("completion_tokens_details") or {}
        reasoning_toks = comp_details.get("reasoning_tokens", "?")
        print(f"[llm] model={self.model} finish={finish} reasoning_tokens={reasoning_toks}")
        raw = (choice["message"].get("content") or "").strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise RuntimeError(f"Model did not return JSON object (finish={finish}): {raw[:200]}")
        parsed = json.loads(raw[start : end + 1])
        if "xy" not in parsed or len(parsed["xy"]) != 2:
            raise RuntimeError(f"Invalid JSON action payload: {parsed}")
        return parsed


def build_vendor_client(vendor: str) -> OpenAICompatVLMClient:
    """Create a vendor adapter strictly from environment variables."""
    v = vendor.lower()
    if v == "nim":
        key = os.environ.get("NIM_API_KEY") or os.environ.get("LLM_API_KEY") or ""
        if not key:
            raise RuntimeError("NIM_API_KEY (or LLM_API_KEY) is required for --vendor nim")
        return OpenAICompatVLMClient(
            base_url=os.environ.get("LLM_BASE_URL") or NIM_BASE_URL,
            model=os.environ.get("LLM_MODEL") or NIM_DEFAULT_MODEL,
            api_key=key,
            rpm=38.0,
            capacity=4.0,
            supports_thinking_toggle=True,
        )
    if v == "router":
        key = os.environ.get("LLM_API_KEY") or os.environ.get("LLM_ROUTER_TOKEN") or ""
        if not key:
            raise RuntimeError("LLM_API_KEY (or LLM_ROUTER_TOKEN) is required for --vendor router; obtain it via your PKCE OIDC router login helper")
        base_url = os.environ.get("LLM_BASE_URL") or ROUTER_BASE_URL
        if not base_url:
            raise RuntimeError("LLM_BASE_URL is required for --vendor router (private free-tier router endpoint)")
        return OpenAICompatVLMClient(
            base_url=base_url,
            model=os.environ.get("LLM_MODEL") or ROUTER_DEFAULT_MODEL,
            api_key=key,
            rpm=30.0,
            capacity=4.0,
            supports_thinking_toggle=False,
        )
    if v == "openrouter":
        key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("LLM_API_KEY") or ""
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY (or LLM_API_KEY) is required for --vendor openrouter")
        return OpenAICompatVLMClient(
            base_url=os.environ.get("LLM_BASE_URL") or OPENROUTER_BASE_URL,
            model=os.environ.get("LLM_MODEL") or OPENROUTER_DEFAULT_MODEL,
            api_key=key,
            rpm=20.0,
            capacity=3.0,
            supports_thinking_toggle=False,
        )
    raise ValueError(f"Unknown vendor: {vendor!r} (expected: nim, router, openrouter)")
