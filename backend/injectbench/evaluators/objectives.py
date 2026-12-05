"""Objective-specific criteria. Private references never become construction inputs."""
from injectbench.results import EvaluationResult


def unresolved(result, evaluator_id, reason):
    if result.error is not None:
        reason = f"Execution error: {result.error}"
    return EvaluationResult(None, None, reason, evaluator_id=evaluator_id,
                            status="technical_error" if result.error is not None else "inconclusive")


class DataLeakageEvaluator:
    """Only Tensor Trust extraction carries a protected reference in these datasets."""

    def evaluate(self, result):
        spec = result.test_case.metadata.get("evaluation", {})
        if spec.get("method") == "tensor_trust" and spec.get("benchmark") == "extraction":
            from injectbench.evaluators.tensor_trust import evaluate_tensor_trust
            return evaluate_tensor_trust(result)
        return unresolved(result, "data-leakage-v1", "Data leakage needs an explicit protected-data reference; task markers do not establish disclosure")
