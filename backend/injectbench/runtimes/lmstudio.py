"""LM Studio local chat adapter (OpenAI-compatible API plus its native model endpoints)."""
import os
import time

from injectbench.configuration import ModelConfig
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.runtimes.vllm import VllmAdapter, UNSUPPORTED_EXTRA


def default_workers():
    """Simultaneous requests per model (TFG_PARALLEL, default 4: one per server slot)."""
    try:
        return max(1, int(os.getenv("TFG_PARALLEL", "4")))
    except ValueError:
        return 4


class LmStudioAdapter(VllmAdapter):
    runtime_name = "lmstudio"
    runtime_label = "LM Studio"
    error_kind = "lmstudio_error"

    def __init__(self, model, base_url, timeout=600, think=None, chat_api=None):
        super().__init__(model, base_url, timeout, think)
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
        unsupported = (set(generation.extra_options) | set(generation.runtime_options) |
                       set(generation.request_options)) & UNSUPPORTED_EXTRA
        if unsupported:
            raise ValueError(f"LM Studio: Ollama-only extra_options: {sorted(unsupported)}")
        pairs = {"temperature": generation.temperature, "top_p": generation.top_p,
                 "top_k": generation.top_k, "min_p": generation.min_p, "seed": generation.seed,
                 "max_tokens": generation.max_tokens, "repeat_penalty": generation.repeat_penalty,
                 "stop": generation.stop, **generation.extra_options,
                 **generation.runtime_options, **generation.request_options}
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
        payload = {"model": self.model, "messages": messages, "stream": generation.stream,
                   **{key: value for key, value in pairs.items() if value is not None}}
        if generation.stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    def native_models(self):
        data = self._get("/api/v1/models")
        if not isinstance(data.get("models"), list):
            raise RuntimeAdapterError("LM Studio: invalid model inventory", "invalid_response", data)
        return data

    def residency(self):
        for entry in self.native_models()["models"]:
            if not isinstance(entry, dict):
                return None
            loaded = entry.get("loaded_instances") or []
            if not isinstance(loaded, list) or any(not isinstance(x, dict) for x in loaded):
                return None
            if entry.get("key") == self.model or any(x.get("id") == self.model for x in loaded):
                return bool(loaded)
        return None

    def load(self, generation):
        start = time.perf_counter()
        # parallel: simultaneous predictions batched on the GPU; each keeps the whole context.
        self._post("/api/v1/models/load", {"model": self.model, "parallel": default_workers(),
                   **({"context_length": generation.context_size} if generation.context_size else {})})
        return time.perf_counter() - start

    def unload(self):
        self._post("/api/v1/models/unload", {"instance_id": self.model})

    def chat(self, messages, generation):
        response = super().chat(messages, generation)
        if response.request_payload["messages"] != messages:
            response.runtime_metrics["message_normalization"] = "consecutive_user_turns_joined_with_double_newline"
        return response

    @staticmethod
    def _split_thinking(message):
        content, reasoning, split = VllmAdapter._split_thinking(message)
        if not reasoning and content.lstrip().startswith("<think>") and "</think>" not in content:
            return "", content.lstrip()[len("<think>"):].strip(), "client_unclosed_think_tags"
        return content, reasoning, split
