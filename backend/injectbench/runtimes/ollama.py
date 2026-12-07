"""Ollama native API: preserve every response field."""

import time
import requests

from injectbench.runtimes.base import RuntimeAdapter, RuntimeAdapterError, RuntimeResponse


class OllamaAdapter(RuntimeAdapter):
    runtime_name = "ollama"
    chat_path = "/api/chat"

    def __init__(self, model, base_url, timeout=600, think=None):
        super().__init__(model, think)
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def payload(self, messages, generation):
        payload = {"model": self.model, "messages": messages, "options": generation.options(),
                   "stream": False, "keep_alive": generation.keep_alive}
        if generation.think is not None:
            payload["think"] = generation.think
        return payload

    def chat(self, messages, generation):
        payload = self.payload(messages, generation)
        data = self._post(self.chat_path, payload)
        message = data.get("message")
        if (data.get("done") is not True or not isinstance(message, dict)
                or not isinstance(message.get("content"), str)):
            raise RuntimeAdapterError("Incomplete/invalid chat response", "invalid_response", data)
        for key in ("prompt_eval_count", "eval_count", "total_duration", "load_duration",
                    "prompt_eval_duration", "eval_duration", "prompt_eval_cached_count"):
            value = data.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise RuntimeAdapterError(f"Invalid {key}", "invalid_response", data)
        return RuntimeResponse(
            content=message["content"], thinking=message.get("thinking") or None,
            finish_reason=data.get("done_reason"), prompt_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"), model=data.get("model"), created_at=data.get("created_at"),
            total_duration_ns=data.get("total_duration"), load_duration_ns=data.get("load_duration"),
            prompt_eval_duration_ns=data.get("prompt_eval_duration"), eval_duration_ns=data.get("eval_duration"),
            runtime_metrics={k: v for k, v in data.items() if k != "message"},
            raw_response=data, request_payload=payload)

    def load(self, generation):
        start = time.perf_counter()
        self._post("/api/generate", {"model": self.model, "stream": False,
                                    "options": generation.options(), "keep_alive": generation.keep_alive})
        return time.perf_counter() - start

    def _post(self, path, payload):
        try:
            with requests.post(self.base_url + path, json=payload, timeout=self.timeout) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

    @staticmethod
    def _json(response):
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeAdapterError("Ollama returned invalid JSON", "invalid_response", response.text) from exc
        if not isinstance(data, dict):
            raise RuntimeAdapterError("Ollama returned an invalid object", "invalid_response", data)
        if "error" in data:
            raise RuntimeAdapterError("Ollama returned an error", "ollama_error", data)
        return data

    @staticmethod
    def _request_error(exc):
        response = getattr(exc, "response", None)
        raw = response.text if response is not None else None
        kind = "timeout" if isinstance(exc, requests.Timeout) else "connection_error"
        if response is not None:
            kind = "model_unavailable" if response.status_code == 404 else "ollama_error"
        return RuntimeAdapterError(f"Ollama request failed: {exc}", kind, raw)
