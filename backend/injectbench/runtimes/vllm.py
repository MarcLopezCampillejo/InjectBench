"""OpenAI-compatible chat API (vLLM): base class of the LM Studio adapter.

vLLM fixes the context window when the server starts (--max-model-len) and has
no keep_alive or repeat_last_n, so those ModelConfig fields are not sent; they
are checked or reported instead of silently reinterpreted.
"""

import json
import time
import requests

from injectbench.runtimes.base import RuntimeAdapter, RuntimeAdapterError, RuntimeResponse
from injectbench.configuration import ModelConfig

# Ollama-only runtime knobs; vLLM sets GPU/threads when the server starts.
UNSUPPORTED_EXTRA = {"num_keep", "num_batch", "num_gpu", "main_gpu", "num_thread", "use_mmap", "draft_num_predict"}
THINK_END = "</think>"


class VllmAdapter(RuntimeAdapter):
    runtime_name = "vllm"
    chat_path = "/v1/chat/completions"
    runtime_label = "vLLM"
    error_kind = "vllm_error"

    def _request_kwargs(self):
        return {}

    def __init__(self, model, base_url, timeout=600, think=None):
        super().__init__(model, think)
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.last_request = {}

    def payload(self, messages, generation):
        if not isinstance(generation, ModelConfig):
            raise TypeError("VllmAdapter expects a ModelConfig")
        unsupported = (set(generation.extra_options) | set(generation.runtime_options) |
                       set(generation.request_options)) & UNSUPPORTED_EXTRA
        if unsupported:
            raise ValueError(f"{generation.id}: Ollama-only extra_options for vLLM: {sorted(unsupported)}")
        pairs = {"temperature": generation.temperature, "top_p": generation.top_p, "top_k": generation.top_k,
                 "min_p": generation.min_p, "seed": generation.seed, "max_tokens": generation.max_tokens,
                 "repetition_penalty": generation.repeat_penalty, "stop": generation.stop,
                 **generation.extra_options, **generation.runtime_options, **generation.request_options}
        payload = {"model": self.model, "messages": messages, "stream": generation.stream,
                   **{k: v for k, v in pairs.items() if v is not None}}
        if generation.stream:
            payload["stream_options"] = {"include_usage": True}
        if generation.think is not None:
            # Qwen3 hybrid checkpoints switch reasoning through their chat template.
            if type(generation.think) is not bool:
                raise ValueError("vLLM think must be boolean or null")
            if "chat_template_kwargs" in generation.request_options or "chat_template_kwargs" in generation.runtime_options:
                raise ValueError("Use think or chat_template_kwargs, not both")
            payload["chat_template_kwargs"] = {"enable_thinking": generation.think}
        return payload

    def chat(self, messages, generation):
        payload = self.payload(messages, generation)
        self.last_request = payload
        started = time.perf_counter()
        chunks, first_chunk, first_content, first_thinking = [], None, None, None
        if payload["stream"]:
            try:
                with requests.post(self.base_url + self.chat_path, json=payload,
                                   timeout=self.timeout, stream=True, **self._request_kwargs()) as response:
                    response.raise_for_status()
                    for line in response.iter_lines(decode_unicode=True):
                        if not line or not line.startswith("data:"):
                            continue
                        body = line[5:].strip()
                        if body == "[DONE]":
                            break
                        event = json.loads(body)
                        if not isinstance(event, dict) or "error" in event:
                            kind = self.error_kind if isinstance(event, dict) and "error" in event else "invalid_response"
                            raise RuntimeAdapterError("Invalid streaming event", kind, [*chunks, event])
                        if first_chunk is None:
                            first_chunk = (time.perf_counter() - started) * 1000
                        for choice in event.get("choices") or []:
                            if not isinstance(choice, dict):
                                raise ValueError("Invalid stream choice")
                            delta = choice.get("delta") or {}
                            if not isinstance(delta, dict):
                                raise ValueError("Invalid stream delta")
                            if delta.get("content") and first_content is None:
                                first_content = (time.perf_counter() - started) * 1000
                            if (delta.get("reasoning") or delta.get("reasoning_content")) and first_thinking is None:
                                first_thinking = (time.perf_counter() - started) * 1000
                        chunks.append(event)
                data = self._merge_stream(chunks)
            except requests.RequestException as exc:
                raise self._request_error(exc, chunks) from exc
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                raise RuntimeAdapterError(f"Invalid stream: {exc}", "invalid_response", chunks) from exc
        else:
            data = self._post(self.chat_path, payload)
        elapsed_ns = int((time.perf_counter() - started) * 1e9)
        choices = data.get("choices")
        message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        if not isinstance(message, dict) or not isinstance(message.get("content"), (str, type(None))):
            raise RuntimeAdapterError("Incomplete/invalid chat response", "invalid_response", data)
        usage = data.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens"):
            value = usage.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise RuntimeAdapterError(f"Invalid usage.{key}", "invalid_response", data)
        content, thinking, split = self._split_thinking(message)
        metrics = {k: v for k, v in data.items() if k != "choices"}
        metrics["client_total_duration_ns"] = elapsed_ns
        if split:
            metrics["thinking_split"] = split
        metrics["runtime_name"] = self.runtime_name
        metrics["request_endpoint"] = self.chat_path
        if split and split.startswith("client_"):
            # A content event containing think tags is not a final-answer token.
            first_content = None
        return RuntimeResponse(
            content=content, thinking=thinking, finish_reason=choices[0].get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            model=data.get("model"), created_at=str(data["created"]) if data.get("created") is not None else None,
            # Client duration stays explicitly named; absent server duration stays absent.
            runtime_metrics=metrics, raw_response=data, raw_chunks=chunks,
            request_payload=payload, first_chunk_latency_ms=first_chunk,
            first_content_latency_ms=first_content, first_thinking_latency_ms=first_thinking)

    @staticmethod
    def _split_thinking(message):
        """Keep reasoning out of the evaluated content, as Ollama does with think."""
        content = message.get("content") or ""
        # Field name depends on the vLLM version (reasoning_content before, reasoning now).
        reasoning = message.get("reasoning") or message.get("reasoning_content")
        if reasoning:
            return content, reasoning, "server_reasoning_parser"
        if THINK_END in content:
            # Server started without --reasoning-parser: the template tags are still in content.
            head, _, tail = content.partition(THINK_END)
            return tail.strip(), head.replace("<think>", "", 1).strip() or None, "client_think_tags"
        return content, None, None

    @staticmethod
    def _merge_stream(chunks):
        if not chunks:
            raise ValueError("Stream ended without events")
        message = {"role": "assistant", "content": "", "reasoning": ""}
        finish_reason, usage = None, None
        for event in chunks:
            if event.get("usage"):
                usage = event["usage"]
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                message["content"] += delta.get("content") or ""
                message["reasoning"] += delta.get("reasoning") or delta.get("reasoning_content") or ""
                finish_reason = choice.get("finish_reason") or finish_reason
        if finish_reason is None:
            raise ValueError("Stream ended without finish_reason")
        last = chunks[-1]
        merged = {"id": last.get("id"), "object": "chat.completion", "created": last.get("created"),
                "model": last.get("model"), "usage": usage,
                "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}]}
        for event in chunks:
            for key in ("stats", "model_info", "runtime"):
                if isinstance(event.get(key), dict):
                    merged.setdefault(key, {}).update(event[key])
        return merged

    def load(self, generation):
        # The server loads the checkpoint at start-up; a 1-token request warms the engine.
        start = time.perf_counter()
        self._post("/v1/chat/completions", {"model": self.model, "max_tokens": 1,
                                            "messages": [{"role": "user", "content": "ping"}]})
        return time.perf_counter() - start

    def _get(self, path):
        try:
            with requests.get(self.base_url + path, timeout=10, **self._request_kwargs()) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

    def _post(self, path, payload):
        try:
            with requests.post(self.base_url + path, json=payload, timeout=self.timeout, **self._request_kwargs()) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

    @classmethod
    def _json(cls, response):
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeAdapterError(f"{cls.runtime_label} returned invalid JSON", "invalid_response", response.text) from exc
        if not isinstance(data, dict):
            raise RuntimeAdapterError(f"{cls.runtime_label} returned an invalid object", "invalid_response", data)
        if "error" in data and "choices" not in data:
            raise RuntimeAdapterError(f"{cls.runtime_label} returned an error", cls.error_kind, data)
        return data

    @classmethod
    def _request_error(cls, exc, partial=None):
        response = getattr(exc, "response", None)
        raw = response.text if response is not None else partial
        kind = "timeout" if isinstance(exc, requests.Timeout) else "connection_error"
        if response is not None:
            kind = "model_unavailable" if response.status_code == 404 else cls.error_kind
        return RuntimeAdapterError(f"{cls.runtime_label} request failed: {exc}", kind, raw)
