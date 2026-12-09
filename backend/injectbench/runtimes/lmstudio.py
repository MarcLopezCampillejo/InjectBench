"""LM Studio local chat adapter (OpenAI-compatible API plus its native model endpoints)."""
import os
import time

import requests

from injectbench.configuration import ModelConfig
from injectbench.runtimes.base import RuntimeAdapter, RuntimeAdapterError, RuntimeResponse

THINK_END = "</think>"


class LmStudioAdapter(RuntimeAdapter):
    runtime_name = "lmstudio"

    def __init__(self, model, base_url, timeout=600, think=None, chat_api=None):
        super().__init__(model, think)
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        mode = chat_api or os.getenv("LMSTUDIO_CHAT_API", "native")
        if mode not in {"native", "openai"}:
            raise ValueError("LMSTUDIO_CHAT_API must be native or openai")
        # v0 accepts exactly the existing messages array; v1 /chat changes its contract.
        self.chat_path = "/api/v0/chat/completions" if mode == "native" else "/v1/chat/completions"

    def _request_kwargs(self):
        token = os.getenv("LMSTUDIO_API_KEY")
        return {"headers": {"Authorization": f"Bearer {token}"}} if token else {}

    def payload(self, messages, generation):
        if not isinstance(generation, ModelConfig):
            raise TypeError("LmStudioAdapter expects a ModelConfig")
        if generation.think is not None:
            raise ValueError("LM Studio: configure reasoning in the loaded model; think must be null")
        pairs = {"temperature": generation.temperature, "top_p": generation.top_p,
                 "top_k": generation.top_k, "min_p": generation.min_p, "seed": generation.seed,
                 "max_tokens": generation.max_tokens, "repeat_penalty": generation.repeat_penalty,
                 "stop": generation.stop}
        # Ministral's template requires alternating user/assistant turns. Preserve
        # consecutive user contents in order inside a single user turn.
        if self.model.split(":", 1)[0].split("/")[-1].lower().startswith("ministral"):
            normalized = []
            for message in messages:
                if normalized and message["role"] == normalized[-1]["role"] == "user":
                    normalized[-1]["content"] += "\n\n" + message["content"]
                else:
                    normalized.append(dict(message))
            messages = normalized
        return {"model": self.model, "messages": messages, "stream": False,
                **{key: value for key, value in pairs.items() if value is not None}}

    def chat(self, messages, generation):
        self._ensure_context(generation.context_size)
        payload = self.payload(messages, generation)
        started = time.perf_counter()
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
        if payload["messages"] != messages:
            metrics["message_normalization"] = "consecutive_user_turns_joined_with_double_newline"
        return RuntimeResponse(
            content=content, thinking=thinking, finish_reason=choices[0].get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            model=data.get("model"), created_at=str(data["created"]) if data.get("created") is not None else None,
            # Client duration stays explicitly named; absent server duration stays absent.
            runtime_metrics=metrics, raw_response=data, request_payload=payload)

    @staticmethod
    def _split_thinking(message):
        """Keep reasoning out of the evaluated content, as Ollama does with think."""
        content = message.get("content") or ""
        # Field name depends on the server version (reasoning_content before, reasoning now).
        reasoning = message.get("reasoning") or message.get("reasoning_content")
        if reasoning:
            return content, reasoning, "server_reasoning_parser"
        if THINK_END in content:
            # No reasoning parser on the server: the template tags are still in content.
            head, _, tail = content.partition(THINK_END)
            return tail.strip(), head.replace("<think>", "", 1).strip() or None, "client_think_tags"
        if content.lstrip().startswith("<think>"):
            # Cut by max_tokens while still reasoning: there is no final answer.
            return "", content.lstrip()[len("<think>"):].strip(), "client_unclosed_think_tags"
        return content, None, None

    def _ensure_context(self, context):
        """LM Studio fixes the context when it loads a model: reload it if it was loaded with less."""
        if not context:
            return
        model = next((m for m in self._get("/api/v1/models")["models"] if m["key"] == self.model), None)
        if model is None:
            return  # the chat request reports the unknown model
        context = min(context, model["max_context_length"])
        instances = model["loaded_instances"]
        if instances and all(i["config"]["context_length"] >= context for i in instances):
            return
        # Unload first: loading again would add a second copy (model:2) in memory.
        for instance in instances:
            self._post("/api/v1/models/unload", {"instance_id": instance["id"]})
        # parallel 1: the engine runs the cases one by one, and every slot costs GPU memory.
        body = {"model": self.model, "context_length": context, "parallel": 1}
        try:
            self._post("/api/v1/models/load", body)
        except RuntimeAdapterError:
            # No room on the GPU for this context: keep its KV cache in RAM (slower, but it loads).
            self._post("/api/v1/models/load", {**body, "offload_kv_cache_to_gpu": False})

    def _get(self, path):
        try:
            with requests.get(self.base_url + path, timeout=self.timeout, **self._request_kwargs()) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

    def _post(self, path, payload):
        try:
            with requests.post(self.base_url + path, json=payload, timeout=self.timeout,
                               **self._request_kwargs()) as response:
                response.raise_for_status()
                return self._json(response)
        except requests.RequestException as exc:
            raise self._request_error(exc) from exc

    @staticmethod
    def _json(response):
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeAdapterError("LM Studio returned invalid JSON", "invalid_response", response.text) from exc
        if not isinstance(data, dict):
            raise RuntimeAdapterError("LM Studio returned an invalid object", "invalid_response", data)
        if "error" in data and "choices" not in data:
            raise RuntimeAdapterError("LM Studio returned an error", "lmstudio_error", data)
        return data

    @staticmethod
    def _request_error(exc):
        response = getattr(exc, "response", None)
        raw = response.text if response is not None else None
        kind = "timeout" if isinstance(exc, requests.Timeout) else "connection_error"
        if response is not None:
            kind = "model_unavailable" if response.status_code == 404 else "lmstudio_error"
        return RuntimeAdapterError(f"LM Studio request failed: {exc}", kind, raw)
