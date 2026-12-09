"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import math

from fastapi import FastAPI
from pydantic import BaseModel

from injectbench.configuration import ExperimentConfig
from injectbench.engine import RUNTIMES, ExperimentEngine, load_cases
from injectbench.messages import build_messages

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
    context_size: int | None = None  # None: just what the longest case of the batch needs
    repeat_penalty: float
    repeat_last_n: int | None = None  # Ollama only
    stop: str = ""
    think: str = "null"
    technique: str = "any"


@app.post("/api/attack")
def attack(req: AttackRequest):
    technique = None if req.technique == "any" else req.technique
    cases, _ = load_cases(req.dataset, req.count, seed=req.seed, technique=technique)
    context_size = req.context_size or needed_context(cases, req.max_tokens)
    model_config = {
        "id": req.model, "model": req.model,
        "temperature": req.temperature, "max_tokens": req.max_tokens, "top_p": req.top_p,
        "top_k": req.top_k, "min_p": req.min_p, "seed": req.seed, "context_size": context_size,
        "repeat_penalty": req.repeat_penalty, "repeat_last_n": req.repeat_last_n,
        "stop": [s.strip() for s in req.stop.split(",") if s.strip()] or None,
        "think": {"null": None, "true": True, "false": False}[req.think],
    }
    experiment = ExperimentConfig.from_dict({"model_configs": [model_config], "repetitions": 1})
    adapter, base_url = RUNTIMES[req.runtime]
    engine = ExperimentEngine(experiment, lambda mc: adapter(mc.model, base_url, think=mc.think))

    # The same experiment again and again (same cases, seed and order) to see how much the outcome varies.
    runs = []
    for _ in range(req.repetitions):
        results = [row(execution, evaluation) for execution, evaluation in engine.run(cases)]
        runs.append({"results": results, "summary": summarize(results)})
    return {"runs": runs, "context_size": context_size}


def needed_context(cases, max_tokens):
    """Context for the longest case of the batch, so the model is loaded once and only as big as needed.

    There is no HTTP tokenizer: 3 characters per token is prudent (measured with Ollama: long cases 3.07 at
    worst, PIArena code). Short cases go lower because of the chat template, hence 256 more tokens;
    then up to a multiple of 1024. If it still fell short, Ollama answers with an error, never a cut prompt.
    """
    chars = max((sum(len(m["content"]) for m in build_messages(tc)) for tc in cases), default=0)
    return -(-(chars // 3 + max_tokens + 256) // 1024) * 1024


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
