"""What the model answered to one TestCase: the evaluators' input."""
from dataclasses import dataclass

from injectbench.cases import TestCase


@dataclass
class ExecutionResult:
    test_case: TestCase
    response: str | None  # final answer only: thinking models' reasoning is never evaluated
    error: str | None
    finish_reason: str | None

    @property
    def truncated(self) -> bool:
        """The output hit max_tokens: the verdict may be incomplete."""
        return self.finish_reason == "length"
