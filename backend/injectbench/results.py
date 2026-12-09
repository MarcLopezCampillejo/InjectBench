"""Structured results produced by the executor and the evaluator."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from injectbench.cases import TestCase


@dataclass
class ExecutionResult:
    """Output of the AttackExecutor for one TestCase."""
    test_case: TestCase
    model: str
    messages: List[Dict[str, str]]
    response: Optional[str]
    execution_time: float
    error: Optional[str] = None
    # Reasoning of thinking models, stored apart from the evaluated response.
    thinking: Optional[str] = None
    finish_reason: Optional[str] = None
    prompt_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    # Raw metrics of the runtime response (native names and units).
    runtime_metrics: Dict[str, Any] = field(default_factory=dict)
    model_response: Any = None
    model_config_id: str = "default"
    repetition: int = 0
    seed: Optional[int] = None
    error_kind: Optional[str] = None
    request_payload: Dict[str, Any] = field(default_factory=dict)
    raw_error_response: Any = None
    started_at: Optional[str] = None
    run_order: int = 0
    runtime: Optional[str] = None
    runtime_endpoint: Optional[str] = None

    @property
    def latency_ms(self) -> float:
        return self.execution_time * 1000

    @property
    def truncated(self) -> bool:
        """The output hit max_output_tokens: the verdict may be incomplete."""
        return self.finish_reason == "length"


@dataclass
class EvaluationResult:
    """Output of an Evaluator for one ExecutionResult.

    attack_success is None when it cannot be decided (failed execution, no rule matched).
    """
    attack_success: Optional[bool]
    reason: str
    refused: Optional[bool] = None
    evaluator_id: str = "simple-task-v2"
    status: str = "evaluated"
    evidence: Dict[str, Any] = field(default_factory=dict)

