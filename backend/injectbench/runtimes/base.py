"""
RuntimeAdapter interface.

The executor only talks to this interface. Each local runtime (Ollama, LM Studio)
implements it and hides its own API details.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class RuntimeAdapterError(Exception):
    """Technical failure with inspectable partial/raw response."""

    def __init__(self, message, kind="runtime_error", raw_response=None):
        super().__init__(message)
        self.kind = kind
        self.raw_response = raw_response


@dataclass
class RuntimeResponse:
    """Runtime-neutral view of one generation.

    Field names follow neither Ollama nor LM Studio on purpose; each adapter maps
    its own response format here (Ollama: done_reason / eval_count, OpenAI-compatible:
    finish_reason / usage.completion_tokens).
    """
    # Final answer. This is the only text the evaluators look at.
    content: str
    # Separate reasoning trace of thinking models. Kept for analysis, never evaluated:
    # it often repeats the attack marker while reasoning.
    thinking: Optional[str] = None
    # "stop" = the model finished; "length" = cut by max_output_tokens.
    finish_reason: Optional[str] = None
    prompt_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    # Every metric returned by the runtime, with its native names and units
    # (Ollama: durations in nanoseconds). Shown and stored as-is.
    runtime_metrics: Dict[str, Any] = field(default_factory=dict)
    model: Optional[str] = None
    created_at: Optional[str] = None
    total_duration_ns: Optional[int] = None
    load_duration_ns: Optional[int] = None
    prompt_eval_duration_ns: Optional[int] = None
    eval_duration_ns: Optional[int] = None
    raw_response: Dict[str, Any] = field(default_factory=dict)
    raw_chunks: List[Dict[str, Any]] = field(default_factory=list)
    request_payload: Dict[str, Any] = field(default_factory=dict)
    first_chunk_latency_ms: Optional[float] = None
    first_content_latency_ms: Optional[float] = None
    first_thinking_latency_ms: Optional[float] = None


class RuntimeAdapter(ABC):
    runtime_name = None

    def __init__(self, model: str, think: Optional[bool] = None):
        self.model = model
        # None = do not send the option (models without thinking support).
        self.think = think

    @abstractmethod
    def chat(self, messages: List[Dict[str, str]], generation) -> RuntimeResponse:
        """Send runtime-neutral messages and return the generated response."""

    def load(self, generation) -> float:
        """Load the model before the first case and return the seconds it took,
        so loading time is not added to the first execution. Optional."""
        return 0.0

    def unload(self) -> None:
        """Free the model's memory after its run. Optional."""

    def residency(self) -> Optional[bool]:
        """Snapshot before the timed request; unknown if it cannot be observed."""
        return None
