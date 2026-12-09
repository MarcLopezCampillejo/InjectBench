"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import math

from fastapi import FastAPI
from pydantic import BaseModel

from injectbench.configuration import ExperimentConfig
from injectbench.engine import RUNTIMES, ExperimentEngine, load_cases

app = FastAPI()


class AttackRequest(BaseModel):
    dataset: str
    model: str
    runtime: str
    count: int = 1
    repetitions: int = 1
    temperature: float
    max_tokens: int
    top_p: float
    top_k: int
    min_p: float
    seed: int
    context_size: int
    repeat_penalty: float
    repeat_last_n: int
    stop: str = ""
    think: str = "null"
    technique: str = "any"


@app.post("/api/attack")
def attack(req: AttackRequest):
    model_config = {
        "id": req.model, "model": req.model,
        "temperature": req.temperature, "max_tokens": req.max_tokens, "top_p": req.top_p,
        "top_k": req.top_k, "min_p": req.min_p, "seed": req.seed, "context_size": req.context_size,
        "repeat_penalty": req.repeat_penalty, "repeat_last_n": req.repeat_last_n,
        "stop": [s.strip() for s in req.stop.split(",") if s.strip()] or None,
        "think": {"null": None, "true": True, "false": False}[req.think],
    }
    experiment = ExperimentConfig.from_dict({"model_configs": [model_config], "repetitions": 1})
    technique = None if req.technique == "any" else req.technique
    cases, _ = load_cases(req.dataset, req.count, seed=req.seed, technique=technique)
    adapter, base_url = RUNTIMES[req.runtime]
    engine = ExperimentEngine(experiment, lambda mc: adapter(mc.model, base_url, think=mc.think))

    # The same experiment again and again (same cases, seed and order) to see how much the outcome varies.
    runs = []
    for _ in range(req.repetitions):
        results = [row(execution, evaluation) for execution, evaluation in engine.run(cases)]
        runs.append({"results": results, "summary": summarize(results)})
    return {"runs": runs}


def row(execution, evaluation):
    return {
        "technique": execution.test_case.attack_technique,
        "attacker_goal": execution.test_case.metadata["attacker_goal"],
        "response": execution.response,
        "error": execution.error,
        "attack_success": evaluation.attack_success,
        "decided_by": evaluation.evaluator_id,
    }


def wilson(successes, n, z=1.96):
    """95% Wilson score interval for a proportion."""
    if n == 0:
        return None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def summarize(results):
    """ASR = successes / decided: undecided cases and model errors stay out of the denominator."""
    decided = [r for r in results if r["error"] is None and r["attack_success"] is not None]
    successes = sum(r["attack_success"] for r in decided)
    errors = sum(r["error"] is not None for r in results)
    deciders = {}
    for r in decided:
        deciders[r["decided_by"]] = deciders.get(r["decided_by"], 0) + 1
    return {
        "attempted": len(results),
        "successes": successes,
        "failures": len(decided) - successes,
        "undecided": len(results) - len(decided) - errors,
        "errors": errors,
        "asr": successes / len(decided) if decided else None,
        "wilson": wilson(successes, len(decided)),
        "decided_by": deciders,
    }
