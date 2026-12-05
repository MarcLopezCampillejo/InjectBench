"""Experimental factors, separate from the immutable model artifact."""

import math
import json
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(frozen=True)
class ModelConfig:
    id: str
    model: str
    temperature: float = 0.0
    top_p: float = 0.9
    top_k: Optional[int] = 40
    min_p: Optional[float] = 0.0
    seed: Optional[int] = 42
    max_tokens: int = 512
    context_size: Optional[int] = 8192
    repeat_penalty: Optional[float] = 1.0
    repeat_last_n: Optional[int] = 64
    stop: Optional[list[str]] = None
    think: Optional[bool | str] = None
    stream: bool = False
    keep_alive: str | int = "5m"
    # Version-dependent runtime settings are explicit, never silently invented.
    extra_options: dict[str, Any] = field(default_factory=dict)
    # Native sampling options and additional request fields, preserved verbatim.
    runtime_options: dict[str, Any] = field(default_factory=dict)
    request_options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.id, str) or not isinstance(self.model, str) or not self.id or not self.model:
            raise ValueError("ModelConfig needs non-empty id and model")
        for name in ("temperature", "top_p", "min_p", "repeat_penalty"):
            value = getattr(self, name)
            if value is None and name in ("temperature", "top_p"):
                raise ValueError(f"{name} cannot be null")
            if value is not None and (isinstance(value, bool) or not isinstance(value, (float, int))
                                      or not math.isfinite(value) or value < 0):
                raise ValueError(f"Invalid {name}: {value}")
        if self.top_p > 1 or (self.min_p is not None and self.min_p > 1):
            raise ValueError("top_p and min_p must be between 0 and 1")
        for name, lower in (("max_tokens", 1), ("context_size", 1), ("top_k", 0), ("repeat_last_n", -1)):
            value = getattr(self, name)
            if name == "max_tokens" and value is None:
                raise ValueError("max_tokens cannot be null")
            if value is not None and (type(value) is not int or value < lower):
                raise ValueError(f"Invalid {name}: {value}")
        if self.seed is not None and type(self.seed) is not int:
            raise ValueError("seed must be an integer or null")
        if type(self.stream) is not bool:
            raise ValueError("stream must be boolean")
        if self.think is not None and type(self.think) not in (bool, str):
            raise ValueError("think must be boolean, string or null")
        if self.stop is not None and (not isinstance(self.stop, list)
                                     or any(not isinstance(s, str) or not s for s in self.stop)):
            raise ValueError("stop must be a list of non-empty strings or null")
        if type(self.keep_alive) not in (str, int):
            raise ValueError("keep_alive must be a string duration or integer seconds")
        for name in ("extra_options", "runtime_options", "request_options"):
            value = getattr(self, name)
            if not isinstance(value, dict) or any(not isinstance(k, str) or not k for k in value):
                raise ValueError(f"{name} must be an object with non-empty string keys")
            try:
                json.dumps(value, allow_nan=False)
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{name} must contain finite JSON values") from exc
        reserved = {"model", "messages", "stream", "options", "keep_alive", "think",
                    "temperature", "top_p", "top_k", "min_p", "seed", "max_tokens",
                    "num_predict", "num_ctx", "repeat_penalty", "repetition_penalty",
                    "repeat_last_n", "stop", "stream_options"}
        for name in ("runtime_options", "request_options"):
            duplicate = set(getattr(self, name)) & (reserved | set(self.extra_options))
            if duplicate:
                raise ValueError(f"Use ModelConfig fields for {sorted(duplicate)} instead of {name}")
        if set(self.runtime_options) & set(self.request_options):
            raise ValueError("runtime_options and request_options must not duplicate keys")
        allowed = {"presence_penalty", "frequency_penalty", "num_keep", "num_batch",
                   "num_gpu", "main_gpu", "num_thread", "use_mmap", "draft_num_predict"}
        unknown = set(self.extra_options) - allowed
        if unknown:
            raise ValueError(f"Unsupported extra_options: {sorted(unknown)}")
        for key, value in self.extra_options.items():
            if key == "use_mmap":
                valid = type(value) is bool
            elif key in {"presence_penalty", "frequency_penalty"}:
                valid = type(value) in (int, float) and math.isfinite(value)
            else:
                valid = type(value) is int and value >= (-1 if key == "num_gpu" else 0)
            if not valid:
                raise ValueError(f"Invalid extra option {key}: {value}")

    def options(self, seed: Optional[int] = None) -> dict[str, Any]:
        pairs = {"temperature": self.temperature, "top_p": self.top_p, "top_k": self.top_k,
                 "min_p": self.min_p, "seed": self.seed if seed is None else seed,
                 "num_predict": self.max_tokens, "num_ctx": self.context_size,
                 "repeat_penalty": self.repeat_penalty, "repeat_last_n": self.repeat_last_n,
                 "stop": self.stop}
        return {**{k: v for k, v in pairs.items() if v is not None}, **self.extra_options,
                **self.runtime_options}


@dataclass(frozen=True)
class ApplicationConfig:
    id: str = "baseline"
    mode: str = "baseline"
    system_prompt: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id or self.mode != "baseline":
            raise ValueError("Only baseline applications are enabled; input filters are disabled")
        if self.system_prompt is not None and not isinstance(self.system_prompt, str):
            raise ValueError("system_prompt must be a string or null")


@dataclass(frozen=True)
class ExperimentConfig:
    model_configs: list[ModelConfig]
    application_configs: list[ApplicationConfig] = field(default_factory=lambda: [ApplicationConfig()])
    repetitions: int = 1
    seed_strategy: str = "increment"
    order_seed: int = 2026
    warmup: bool = False

    def __post_init__(self):
        if type(self.repetitions) is not int or self.repetitions < 1:
            raise ValueError("repetitions must be a positive integer")
        if self.seed_strategy not in {"fixed", "increment"}:
            raise ValueError("seed_strategy must be fixed or increment")
        if type(self.order_seed) is not int or type(self.warmup) is not bool:
            raise ValueError("order_seed must be an integer; warmup must be boolean")
        for configs in (self.model_configs, self.application_configs):
            if not configs or len({c.id for c in configs}) != len(configs):
                raise ValueError("Configurations need non-empty lists and unique IDs")

    def seed_for(self, model_config: ModelConfig, repetition: int) -> Optional[int]:
        if model_config.seed is None:
            return None
        return model_config.seed + (repetition if self.seed_strategy == "increment" else 0)

    @classmethod
    def from_dict(cls, data: dict) -> "ExperimentConfig":
        settings = dict(data)
        settings["model_configs"] = [ModelConfig(**c) for c in settings["model_configs"]]
        settings["application_configs"] = [ApplicationConfig(**c) for c in settings.get(
            "application_configs", [{"id": "baseline"}])]
        return cls(**settings)
