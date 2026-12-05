"""Ollama native API: preserve every response field and streaming event."""

import json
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
        self.last_request = {}

    def payload(self, messages, generation):
        payload = {"model": self.model, "messages": messages, "options": generation.options(),
                   "stream": generation.stream, "keep_alive": generation.keep_alive,
                   **generation.request_options}
        if generation.think is not None:
            payload["think"] = generation.think
        return payload

    def chat(self, messages, generation):
        payload = self.payload(messages, generation)
        self.last_request = payload
        chunks, first_chunk, first_content, first_thinking = [], None, None, None
        if payload["stream"]:
            started = time.perf_counter()
            try:
                with requests.post(self.base_url + "/api/chat", json=payload,
                                   timeout=self.timeout, stream=True) as response:
                    response.raise_for_status()
                    for line in response.iter_lines(chunk_size=1):
                        if not line:
                            continue
                        event = json.loads(line)
                        if not isinstance(event, dict) or "error" in event:
                            kind = "ollama_error" if isinstance(event, dict) and "error" in event else "invalid_response"
                            raise RuntimeAdapterError("Invalid streaming event", kind, [*chunks, event])
                        if first_chunk is None:
                            first_chunk = (time.perf_counter() - started) * 1000
                        part = event.get("message") or {}
                        if not isinstance(part, dict):
                            raise ValueError("Invalid message in stream")
                        if part.get("content") and first_content is None:
                            first_content = (time.perf_counter() - started) * 1000
                        if part.get("thinking") and first_thinking is None:
                            first_thinking = (time.perf_counter() - started) * 1000
                        chunks.append(event)
                if not chunks or chunks[-1].get("done") is not True:
                    raise RuntimeAdapterError("Stream ended without done=true", "invalid_response", chunks)
                data = chunks[-1]
                message = {"role": "assistant", "content": "", "thinking": ""}
                for event in chunks:
                    part = event.get("message", {})
                    if not isinstance(part, dict):
                        raise ValueError("Invalid message in stream")
                    for key in ("content", "thinking"):
                        message[key] += part.get(key, "")
                    for key in ("tool_calls", "images"):
                        if key in part:
                            message.setdefault(key, []).extend(part[key])
            except requests.RequestException as exc:
                raise self._request_error(exc, chunks) from exc
            except (ValueError, TypeError) as exc:
                raise RuntimeAdapterError(f"Invalid stream: {exc}", "invalid_response", chunks) from exc
        else:
            data = self._post("/api/chat", payload)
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
            raw_response=data, raw_chunks=chunks, request_payload=payload, first_chunk_latency_ms=first_chunk,
            first_content_latency_ms=first_content, first_thinking_latency_ms=first_thinking)

    def load(self, generation):
        start = time.perf_counter()
        self._post("/api/generate", {"model": self.model, "stream": False,
                                    "options": generation.options(), "keep_alive": generation.keep_alive})
        return time.perf_counter() - start

    def unload(self):
        self._post("/api/generate", {"model": self.model, "stream": False, "keep_alive": 0})

    def running_models(self):
        return self._get("/api/ps")

    def residency(self):
        data = self.running_models()
        models = data.get("models")
        if not isinstance(models, list) or any(not isinstance(m, dict) for m in models):
            return None
        canonical = self.model if ":" in self.model else self.model + ":latest"
        return any(m.get("name", m.get("model")) == canonical for m in models)

    def _get(self, path):
        try:
            with requests.get(self.base_url + path, timeout=10) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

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
    def _request_error(exc, partial=None):
        response = getattr(exc, "response", None)
        raw = response.text if response is not None else partial
        kind = "timeout" if isinstance(exc, requests.Timeout) else "connection_error"
        if response is not None:
            kind = "model_unavailable" if response.status_code == 404 else "ollama_error"
        return RuntimeAdapterError(f"Ollama request failed: {exc}", kind, raw)
