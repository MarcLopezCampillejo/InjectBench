"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import json
import math
import random
from collections import Counter
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from injectbench.engine import RUNTIMES, load_cases, longest_cases, pick_ids, run
from injectbench.messages import build_messages
from injectbench.runtimes.base import RuntimeAdapterError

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
    seed: int | None = None  # None: Run draws one and saves it with the attacks preset
    slice: int | None = Field(None, ge=0)  # which slice of the shuffled deck; None: the next unused one
    context_size: int | None = Field(None, ge=1)  # None: what the longest case of the catalog needs
    repeat_penalty: float = Field(ge=0)
    repeat_last_n: int | None = Field(None, ge=-1)  # Ollama only
    stop: list[str] | None = None
    think: bool | None = None  # Ollama only; None = do not send it
    # Optional: None = not sent, the engine's default. Ollama only unless marked.
    typical_p: float | None = Field(None, ge=0, le=1)
    presence_penalty: float | None = None  # both
    frequency_penalty: float | None = None  # both
    num_keep: int | None = Field(None, ge=-1)
    num_batch: int | None = Field(None, ge=1)  # from here, how Ollama runs the model: a change reloads it
    num_gpu: int | None = Field(None, ge=-1)
    main_gpu: int | None = Field(None, ge=0)
    num_thread: int | None = Field(None, ge=1)
    use_mmap: bool | None = None
    eval_batch_size: int | None = Field(None, ge=1)  # LM Studio only, fixed when it loads the model
    flash_attention: bool | None = None  # LM Studio only
    offload_kv_cache_to_gpu: bool | None = None  # LM Studio only
    technique: str = "any"

    @field_validator("stop", mode="before")
    @classmethod
    def comma_separated(cls, value):
        return [s.strip() for s in value.split(",") if s.strip()] or None

    @field_validator("think", "use_mmap", "flash_attention", "offload_kv_cache_to_gpu", mode="before")
    @classmethod
    def unset(cls, value):
        return None if value == "null" else value


PRESETS = Path(__file__).resolve().parents[1] / "presets.json"  # backend/presets.json
RESULTS = Path(__file__).resolve().parents[1] / "results"
# The attacks preset: which cases and the sampling seed they are run with. The rest configures the model.
ATTACK_FIELDS = {"dataset", "technique", "count", "repetitions", "slice", "seed"}
# One load at a time: a warm-up and a run must not unload each other's model halfway, nor load it twice.
LOADING = Lock()


def load_model(req, context):
    """Load the model alone on the GPU: on 4 GB a second model left loaded pushes it to the CPU.

    If an engine is down, nothing is unloaded from it, and each case records the error when it is run."""
    with LOADING:
        for engine in RUNTIMES.values():
            with suppress(RuntimeAdapterError):
                engine.unload_others(req.model)
        with suppress(RuntimeAdapterError):
            RUNTIMES[req.runtime].load(req, context)


def choose_cases(req, saved):
    """Ids of the cases Run uses: the slice of the form, or the next unused one of this deck (set in req.slice)."""
    deck = (req.dataset, req.technique, req.count)
    if req.slice is None:  # a group of attacks never drawn: the next unused slice of this deck
        used = [a["slice"] for a in saved["attacks"].values() if (a["dataset"], a["technique"], a["count"]) == deck]
        req.slice = max(used, default=-1) + 1
    case_ids = pick_ids(req.dataset, req.count, req.slice, None if req.technique == "any" else req.technique)
    if not case_ids:
        raise HTTPException(400, f"No cases left in slice {req.slice} of {req.dataset}")
    return case_ids


def context_for(req):
    """The form's context or, if empty, the one the longest case of the catalog needs: no case ever falls short,
    and changing dataset never reloads the model (Ollama reloads on any change of num_ctx)."""
    return req.context_size or needed_context(longest_cases(), req.max_tokens)


@app.post("/api/warmup")
def warmup(req: AttackRequest):
    """What Run would do with this form, at once; then {"ready": true} once the model is loaded for it.

    The web calls it while the form is filled in, so Run does not wait for the model."""
    saved = saved_presets()
    case_ids = choose_cases(req, saved)
    context = context_for(req)
    model_id, attack_id = (find_id(saved[table], config) for table, config in zip(("models", "attacks"), configs(req, case_ids)))
    plan = {"model_id": model_id, "attack_id": attack_id, "slice": req.slice, "calls": len(case_ids) * req.repetitions,
            "context_size": context, "experiment": f"{model_id:04d}{attack_id:04d}" if model_id and attack_id else None}

    def stream():
        yield json.dumps(plan) + "\n"
        load_model(req, context)
        yield json.dumps({"ready": True}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


def saved_presets():
    return json.loads(PRESETS.read_text()) if PRESETS.exists() else {"models": {}, "attacks": {}}


def configs(req, case_ids):
    """The form split into its two presets: model and attacks."""
    return req.model_dump(exclude=ATTACK_FIELDS), {**req.model_dump(include=ATTACK_FIELDS), "case_ids": case_ids}


def find_id(table, config):
    """Id of this preset, None if it was never saved.

    A None value is never sent, the same as a field missing: presets saved before a field existed still match."""
    def sent(c):
        return {k: v for k, v in c.items() if v is not None}
    return next((int(n) for n, saved in table.items() if sent(saved) == sent(config)), None)


def id_for(table, config):
    """Id of this preset; a configuration never seen is saved with the next id."""
    number = find_id(table, config) or len(table) + 1
    table[str(number)] = config
    return number


@app.get("/api/presets")
def presets():
    return saved_presets()


@app.get("/api/experiments")
def experiments():
    """Every saved run, newest first, with just what the history table shows."""
    # shortcut: reads every result file whole; keep an index of summaries if there are ever thousands.
    rows = []
    for path in sorted(RESULTS.glob("experiment-*.json"), key=lambda p: p.stem[-15:], reverse=True):
        report = json.loads(path.read_text())
        attacks = report["attack_config"]
        rows.append({"file": path.stem, "experiment": report["experiment"],
                     "date": datetime.strptime(path.stem[-15:], "%Y%m%d-%H%M%S").strftime("%d/%m/%Y %H:%M"),
                     "model": report["model_config"]["model"],
                     **{k: attacks[k] for k in ("dataset", "technique", "count", "repetitions")},
                     "asr": [r["summary"]["asr"] for r in report["runs"]]})
    return rows


@app.get("/api/experiments/{file}")
def experiment(file: str):
    """One saved run whole. Only names listed in results/: a crafted name cannot leave the folder."""
    if file not in {p.stem for p in RESULTS.glob("experiment-*.json")}:
        raise HTTPException(404, f"Experiment {file} does not exist")
    return json.loads((RESULTS / f"{file}.json").read_text())


@app.post("/api/attack")
def attack(req: AttackRequest):
    saved = saved_presets()
    case_ids = choose_cases(req, saved)
    if req.seed is None:  # a new seed for a new experiment, saved with its attacks so it can be repeated
        req.seed = random.randrange(2**31)
    model_config, attack_config = configs(req, case_ids)
    model_id, attack_id = id_for(saved["models"], model_config), id_for(saved["attacks"], attack_config)
    PRESETS.write_text(json.dumps(saved, indent=2))
    # shortcut: 4 digits per attacks id, up to 9999 groups; widen both here and in loadExperiment (App.tsx) past that.
    number = f"{model_id:04d}{attack_id:04d}"

    cases = load_cases(case_ids)
    req.context_size = context_for(req)
    total = len(cases) * req.repetitions

    def progress():
        """{"done": 0} once the model is loaded, one JSON line per answered case, then the whole report."""
        load_model(req, req.context_size)
        yield json.dumps({"done": 0, "total": total}) + "\n"
        runs = []
        # The same experiment again and again (same cases, seed and order) to see how much the outcome varies.
        for _ in range(req.repetitions):
            runs.append([])
            for row in run(cases, req):
                runs[-1].append(row)
                yield json.dumps({"done": sum(map(len, runs)), "total": total}) + "\n"
        report = {"experiment": number, "model_id": model_id, "attack_id": attack_id,
                  "model_config": saved["models"][str(model_id)], "attack_config": saved["attacks"][str(attack_id)],
                  "context_size": req.context_size, "runs": [{"results": r, "summary": summarize(r)} for r in runs]}
        # Timestamped: running the same experiment again keeps the earlier results.
        (RESULTS / f"experiment-{number}-{datetime.now():%Y%m%d-%H%M%S}.json").write_text(json.dumps(report, indent=2))
        yield json.dumps(report) + "\n"

    # Errors in the form were raised above, as a normal HTTP error; from here the answer is a stream.
    return StreamingResponse(progress(), media_type="application/x-ndjson")


def needed_context(cases, max_tokens):
    """Context for the longest of these cases.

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
