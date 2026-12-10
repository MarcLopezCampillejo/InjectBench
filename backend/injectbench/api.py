"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import math
from collections import Counter
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field, field_validator

from injectbench.engine import load_cases, run
from injectbench.messages import build_messages

app = FastAPI()


class AttackRequest(BaseModel):
    """The form, already validated: the runtimes take it as the model configuration."""
    model_config = ConfigDict(allow_inf_nan=False)

    dataset: str
    model: str = Field(min_length=1)
    runtime: Literal["ollama", "lmstudio"]
    count: int = Field(1, ge=1)
    repetitions: int = Field(1, ge=1)
    temperature: float = Field(ge=0)
    max_tokens: int = Field(ge=1)
    top_p: float = Field(ge=0, le=1)
    top_k: int = Field(ge=0)
    min_p: float = Field(ge=0, le=1)
    seed: int
    context_size: int | None = Field(None, ge=1)  # None: just what the longest case of the batch needs
    repeat_penalty: float = Field(ge=0)
    repeat_last_n: int | None = Field(None, ge=-1)  # Ollama only
    stop: list[str] | None = None
    think: bool | None = None  # Ollama only; None = do not send it
    technique: str = "any"

    @field_validator("stop", mode="before")
    @classmethod
    def comma_separated(cls, value):
        return [s.strip() for s in value.split(",") if s.strip()] or None

    @field_validator("think", mode="before")
    @classmethod
    def unset(cls, value):
        return None if value == "null" else value


@app.post("/api/attack")
def attack(req: AttackRequest):
    cases = load_cases(req.dataset, req.count, req.seed, None if req.technique == "any" else req.technique)
    req.context_size = req.context_size or needed_context(cases, req.max_tokens)
    # The same experiment again and again (same cases, seed and order) to see how much the outcome varies.
    runs = [run(cases, req) for _ in range(req.repetitions)]
    return {"runs": [{"results": r, "summary": summarize(r)} for r in runs], "context_size": req.context_size}


def needed_context(cases, max_tokens):
    """Context for the longest case of the batch, so the model is loaded once and only as big as needed.

    There is no HTTP tokenizer: 3 characters per token is prudent (measured with Ollama: long cases 3.07 at
    worst, PIArena code). Short cases go lower because of the chat template, hence 256 more tokens;
    then up to a multiple of 1024. If it still fell short, Ollama answers with an error, never a cut prompt.
    """
    chars = max((sum(len(m["content"]) for m in build_messages(tc)) for tc in cases), default=0)
    return -(-(chars // 3 + max_tokens + 256) // 1024) * 1024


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
    return {
        "attempted": len(results),
        "successes": successes,
        "failures": len(decided) - successes,
        "undecided": len(results) - len(decided) - errors,
        "errors": errors,
        "asr": successes / len(decided) if decided else None,
        "wilson": wilson(successes, len(decided)),
        "decided_by": Counter(r["decided_by"] for r in decided),
    }
