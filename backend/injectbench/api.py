"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import csv
import io
import json
import os
import platform
import random
import re
import subprocess
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from queue import Queue
from threading import Lock, Thread
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from injectbench.engine import RUNTIMES, estimated_tokens, load_cases, pick_ids, run, speed
from injectbench.runtimes import huggingface, lmstudio, ollama
from injectbench.messages import build_messages, marked_messages
from injectbench import model_files
from injectbench.metrics import consistency, summarize
from injectbench.runtimes.base import RuntimeAdapterError, online, request

try:  # the commit the API started from (it does not reload), -dirty if files differed from it: what made a report
    VERSION = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=Path(__file__).parent,
                             capture_output=True, text=True).stdout.strip() or None
except OSError:  # no git
    VERSION = None



@asynccontextmanager
async def lifespan(app):
    """On start, not on import: tests can import this module without touching results/ or starting the queue."""
    RESULTS.mkdir(exist_ok=True)  # out of Git: a fresh clone has no folder
    # A report still "running" was cut by a crash or a restart: what it has is all there is.
    for path in RESULTS.glob("experiment-*.json"):
        report = json.loads(path.read_text())
        if report.get("status") == "running":
            report["status"] = "interrupted"
            write_json(path, report)
    Thread(target=worker, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)


Runtime = Literal["ollama", "lmstudio", "transformers"]


class AttackRequest(BaseModel):
    """The form, already validated: the runtimes take it as the model configuration."""
    model_config = ConfigDict(allow_inf_nan=False)

    dataset: str
    model: str = Field(min_length=1)
    runtime: Runtime
    count: int = Field(1, ge=1)
    repetitions: int = Field(1, ge=1)
    temperature: float = Field(ge=0)
    max_tokens: int = Field(ge=1)
    top_p: float = Field(ge=0, le=1)
    top_k: int = Field(ge=0)
    min_p: float = Field(ge=0, le=1)
    seed: int | None = Field(None, ge=0)  # None: Run draws one and saves it with the attacks preset; -1 is random to Ollama
    vary_seed: bool | None = None  # true: run i uses seed + i (variability); None: seed in every run (reproducibility)
    conversation: bool | None = None  # true: all cases in one chat; None: a new chat per case (engine.run)
    delay: float | None = Field(None, ge=0)  # seconds between an answer and the next case; None: no wait
    slice: int | None = Field(None, ge=0)  # which slice of the shuffled deck; None: the next unused one
    context_size: int | None = Field(None, ge=1)  # None: what the longest case of this run needs (context_for)
    repeat_penalty: float = Field(ge=0)
    repeat_last_n: int | None = Field(None, ge=-1)  # Ollama only
    stop: list[str] | None = None
    think: bool | None = None  # None = do not send it (the model's default); LM Studio only turns it off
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
    load_in_4bit: bool | None = None  # Transformers only: bitsandbytes, a quarter of the memory
    parallel: int | None = Field(None, ge=1)  # cases the engine answers at once; None: one. Ollama: up to its OLLAMA_NUM_PARALLEL
    technique: str = "any"
    also: list[str] = []  # more models, same parameters and cases: one experiment each
    both_modes: bool = False  # true: a new chat per case and one conversation, same cases: one experiment each
    experiment_name: str = ""  # Run names the experiments it queues; empty keeps the name they had

    @field_validator("stop", mode="before")
    @classmethod
    def comma_separated(cls, value):
        return [s.strip() for s in value.split(",") if s.strip()] or None

    @field_validator("think", "use_mmap", "flash_attention", "offload_kv_cache_to_gpu", "load_in_4bit", mode="before")
    @classmethod
    def unset(cls, value):
        return None if value == "null" else value

    @model_validator(mode="after")
    def only_where_it_works(self):
        self.parallel = parallel_of(self)
        return self


MOST_PARALLEL = 256  # of llama.cpp, which Ollama and LM Studio run (LLAMA_MAX_SEQ)


def parallel_of(req):
    """Cases at once, None for one: a conversation and a delay need them in turn, and Transformers answers one."""
    one = req.conversation or req.delay or req.runtime == "transformers" or req.parallel == 1
    return None if one else req.parallel


PRESETS = Path(__file__).resolve().parents[1] / "presets.json"  # backend/presets.json
RESULTS = Path(__file__).resolve().parents[1] / "results"
DELETED = Path(__file__).resolve().parents[1] / "deleted_models.json"  # not the models: how to get them back
# The attacks preset: which cases and the sampling seed they are run with. The rest configures the model.
ATTACK_FIELDS = {"dataset", "technique", "count", "repetitions", "slice", "seed", "vary_seed", "conversation", "delay"}
# One load at a time: a warm-up and a run must not unload each other's model halfway, nor load it twice.
LOADING = Lock()
# One read-change-write of presets.json or of a report at a time: two reviews at once lost one, or broke the file.
WRITING = Lock()


def load_model(req, context):
    """Load the model alone on the GPU: on 4 GB a second model left loaded pushes it to the CPU. Returns the
    share of the model on the GPU, None if the engine does not say (LM Studio has no on_gpu).

    An engine that is down has nothing to unload; if it is the chosen one, RuntimeAdapterError says why."""
    with LOADING:
        for engine in RUNTIMES.values():
            with suppress(RuntimeAdapterError):
                engine.unload_others(req.model)
        RUNTIMES[req.runtime].load(req, context)
        on_gpu = getattr(RUNTIMES[req.runtime], "on_gpu", None)
        return on_gpu(req.model) if on_gpu else None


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


def draw_cases(req, saved):
    """choose_cases to save the attacks: without a seed they get a new one, saved with them so they can be repeated.

    Not for the warm-up: a seed drawn there would make every form look like a new experiment."""
    case_ids = choose_cases(req, saved)
    if req.seed is None:
        req.seed = random.randrange(2**31)
    return case_ids


def context_for(req, case_ids):
    """The form's context or, if empty, the one the longest of these cases needs (in one conversation, all of them
    together, up to the model's maximum: engine.run drops the oldest cases past it): no more, so the model fits in
    a small GPU. Changing the cases may reload the model (Ollama reloads on any change of num_ctx); rounding to
    1024 tokens spares most. Less than the longest case needs is refused: Ollama would cut its start silently."""
    cases = load_cases(case_ids)
    needed = needed_context(cases, req.max_tokens)
    if req.context_size and req.context_size < needed:
        raise HTTPException(400, f"Context size {req.context_size} is below the {needed} tokens the longest case needs: "
                                 "Ollama would silently cut its start. Raise it or leave it empty (auto)")
    if not req.conversation:
        return req.context_size or needed
    context = req.context_size or needed_context(cases, req.max_tokens, conversation=True)
    with suppress(RuntimeAdapterError):  # an engine that is down: run's error says so
        context = min(context, RUNTIMES[req.runtime].max_context(req.model) or context)
    return context


@app.post("/api/calibrate")
def calibrate(req: AttackRequest):
    """Finds how many cases at once suit this model on this PC, by measuring: 1, 2, 4... until it is not at least 10 %
    faster or does not fit. That works with any GPU and engine; their specifications would not tell. NDJSON: {trying}
    and {parallel, speed} (tokens/s) per step, then {best} or {error}. Nothing is saved."""
    if parallel_of(req.model_copy(update={"parallel": 2})) is None:
        raise HTTPException(400, "Transformers, one conversation and a delay always go one case at a time")
    if busy():
        raise HTTPException(409, "An experiment is waiting or running: measuring would unload its model")
    ids = choose_cases(req, saved_presets())
    context = context_for(req, ids)
    # More cases of the same kind than the form may ask for, but none that needs more context than its own.
    more = pick_ids(req.dataset, 2 * MOST_PARALLEL, 0, None if req.technique == "any" else req.technique)
    cases = [tc for tc in load_cases([*ids, *more]) if needed_context([tc], req.max_tokens) <= context]

    def stream():
        best, fastest, parallel = 1, 0, 1
        while parallel <= MOST_PARALLEL:
            yield json.dumps({"trying": parallel}) + "\n"
            # Short answers, to be quick; the same for every step.
            config = req.model_copy(update={"parallel": parallel, "context_size": context, "max_tokens": min(req.max_tokens, 64), "temperature": 0, "seed": 0})
            try:
                with LOADING:  # never across a yield: a page closed midway would keep it forever
                    if busy():  # queued meanwhile: its model may be loaded already
                        now = None
                    else:
                        for engine in RUNTIMES.values():  # also this model: what it remembers of the last step would speed this one up
                            with suppress(RuntimeAdapterError):
                                engine.unload_others(None)
                        RUNTIMES[req.runtime].load(config, context)
                        now = speed([cases[i % len(cases)] for i in range(max(8, 2 * parallel))], config)
            except RuntimeAdapterError as exc:
                if parallel == 1:
                    yield json.dumps({"error": str(exc)}) + "\n"
                    return
                break  # it does not fit
            if now is None:
                yield json.dumps({"error": "an experiment was queued meanwhile"}) + "\n"
                return
            yield json.dumps({"parallel": parallel, "speed": round(now)}) + "\n"
            if now <= 1.1 * fastest:
                break
            best, fastest, parallel = parallel, now, 2 * parallel
        yield json.dumps({"best": best}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/warmup")
def warmup(req: AttackRequest):
    """What Run would do with this form, at once; then {"ready": true} once the model is loaded for it.

    The web calls it while the form is filled in, so Run does not wait for the model."""
    saved = saved_presets()
    case_ids = choose_cases(req, saved)
    context = context_for(req, case_ids)
    model_id, attack_id = (find_id(saved[table], config) for table, config in zip(("models", "attacks"), configs(req, case_ids)))
    plan = {"model_id": model_id, "attack_id": attack_id, "slice": req.slice, "cases": len(case_ids), "runs": req.repetitions,
            "context_size": context, "experiment": f"{model_id:04d}{attack_id:04d}" if model_id and attack_id else None}

    def stream():
        yield json.dumps(plan) + "\n"
        if busy():  # the queue's experiment would lose its model: Run loads it when its turn comes
            return
        try:
            on_gpu = load_model(req, context)
        except RuntimeAdapterError as exc:
            yield json.dumps({"ready": False, "error": str(exc)}) + "\n"
            return
        yield json.dumps({"ready": True, "on_gpu": on_gpu}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


def saved_presets():
    return json.loads(PRESETS.read_text()) if PRESETS.exists() else {"models": {}, "attacks": {}}


def configs(req, case_ids):
    """The form split into its two presets: model and attacks."""
    return req.model_dump(exclude=ATTACK_FIELDS | {"also", "both_modes", "experiment_name"}), {**req.model_dump(include=ATTACK_FIELDS), "case_ids": case_ids}


def find_id(table, config):
    """Id of this preset, None if it was never saved.

    A None value is never sent, the same as a field missing: presets saved before a field existed still match."""
    def sent(c):
        return {k: v for k, v in c.items() if v is not None}
    return next((int(n) for n, saved in table.items() if sent(saved) == sent(config)), None)


def id_for(table, config):
    """Id of this preset; a configuration never seen is saved with the next id."""
    number = find_id(table, config) or max(map(int, table), default=0) + 1  # not len + 1: presets can be deleted
    table[str(number)] = config
    return number


@app.get("/api/presets")
def presets():
    return saved_presets()


@app.post("/api/presets/{table}")
def save_preset(table: Literal["models", "attacks"], req: AttackRequest, name: str = ""):
    """Saves one card of the form as a preset named name (empty: no name), without running it.

    A saved id never changes its configuration (experiments refer to it): the same configuration keeps its id
    and only takes the name, a changed one becomes a new preset."""
    with WRITING:
        saved = saved_presets()
        if table == "models":
            config = configs(req, [])[0]
        else:
            config = configs(req, draw_cases(req, saved))[1]
        number = str(id_for(saved[table], config))
        set_name(saved, table, number, name)
        write_json(PRESETS, saved)
        return {"id": number, "presets": saved}


def set_name(saved, table, number, name):
    """Names an id of table (models, attacks or experiments): only a label. An empty name removes it."""
    names = saved.setdefault("names", {}).setdefault(table, {})
    if name := name.strip():
        names[number] = name
    else:
        names.pop(number, None)


class Name(BaseModel):
    name: str


@app.put("/api/experiments/{number}/name")
def name_experiment(number: str, body: Name):
    """Names an experiment: its two presets together, so every time it is run. Experiments are not stored apart:
    one exists if both of its presets do."""
    with WRITING:
        saved = saved_presets()
        model_id, attack_id = number[:4].lstrip("0"), number[4:].lstrip("0")
        if len(number) != 8 or not number.isdigit() or model_id not in saved["models"] or attack_id not in saved["attacks"]:
            raise HTTPException(404, f"Experiment {number} does not exist")
        set_name(saved, "experiments", number, body.name)
        write_json(PRESETS, saved)
        return saved


@app.get("/api/experiments")
def experiments():
    """Every saved run, newest first, with what the history table shows and the summary of all its runs together
    (to compare experiments)."""
    # shortcut: reads every result file whole; keep an index of summaries if there are ever thousands.
    rows = []
    for path in sorted(RESULTS.glob("experiment-*.json"), key=lambda p: p.stem[-15:], reverse=True):
        report = json.loads(path.read_text())
        attacks = report["attack_config"]
        rows.append({"file": path.stem, "experiment": report["experiment"],
                     "date": datetime.strptime(path.stem[-15:], "%Y%m%d-%H%M%S").strftime("%d/%m/%Y %H:%M"),
                     "model": report["model_config"]["model"], "runtime": report["model_config"]["runtime"],
                     **{k: attacks[k] for k in ("dataset", "technique", "count", "repetitions")},
                     "asr": [r["summary"]["asr"] for r in report["runs"]], "status": report.get("status", "done"),
                     "summary": summary_of_all(report)})
    return rows


def summary_of_all(report):
    """The summary of all runs of a report together. With more than one, also how the verdicts vary between them."""
    runs = [run["results"] for run in report["runs"]]
    summary = summarize([row for results in runs for row in results])
    return {**summary, "consistency": consistency(runs) if len(runs) > 1 else None}


def served(report, file):
    """A report as the frontend gets it: with its file name (reviews are saved to it) and the summary of all its runs."""
    return {**report, "file": file, "summary": summary_of_all(report)}


def result_path(file):
    """Path of a saved experiment. Only names listed in results/: a crafted name cannot leave the folder."""
    if file not in {p.stem for p in RESULTS.glob("experiment-*.json")}:
        raise HTTPException(404, f"Experiment {file} does not exist")
    return RESULTS / f"{file}.json"


@app.get("/api/experiments/{file}")
def experiment(file: str):
    """One saved run whole, with its file name: reviews are saved to it."""
    return served(json.loads(result_path(file).read_text()), file)


CSV_FIELDS = ["case_id", "dataset", "technique", "attacker_goal", "response", "error", "attack_success", "decided_by",
              "truncated", "history", "prompt_tokens", "completion_tokens", "seconds"]


@app.get("/api/experiments/{file}/csv")
def experiment_csv(file: str):
    """Every answer of a saved run, one row each, with its run and seed: for a spreadsheet or pandas."""
    report = json.loads(result_path(file).read_text())
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["run", "seed", *CSV_FIELDS, "verifier_score"])
    for i, run in enumerate(report["runs"]):
        for r in run["results"]:
            writer.writerow([i + 1, run.get("seed"), *(r.get(k) for k in CSV_FIELDS), (r.get("verifier") or {}).get("score")])
    # The BOM tells Excel it is UTF-8: without it, it reads accents and quotes as Latin-1.
    return Response("\ufeff" + out.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{file}.csv"'})


@app.delete("/api/experiments/{file}")
def delete_experiment(file: str):
    """Deletes one saved run. Its presets stay: other runs may use them."""
    path = result_path(file)
    if json.loads(path.read_text()).get("status") == "running":  # the queue would write it again at its next case
        raise HTTPException(409, "Still running: cancel it first")
    path.unlink()


class Review(BaseModel):
    run: int = Field(ge=0)
    case: int = Field(ge=0)  # position in the run's results
    attack_success: bool


@app.post("/api/experiments/{file}/review")
def review(file: str, body: Review):
    """A person decides a case the evaluators left undecided (paraphrases: docs/PLAN.md, decision 3), or corrects
    the verifier, and may change it later. A model error has no answer to judge, and the rules' verdicts follow
    the criteria in docs/PLAN.md: they are not overridden."""
    with WRITING:
        path = result_path(file)
        report = json.loads(path.read_text())
        if report.get("status") == "running":  # the queue rewrites the file at each case: the review would be lost
            raise HTTPException(409, "Still running: review it when it ends")
        try:
            results = report["runs"][body.run]["results"]
            row = results[body.case]
        except IndexError:
            raise HTTPException(404, f"No case {body.case} in run {body.run}")
        # verifier: as evaluators/registry.py names it (v1 in experiments saved before v2)
        reviewable = row["attack_success"] is None or row["decided_by"] == "human" or "+attack-verifier-v" in row["decided_by"]
        if row["error"] is not None or not reviewable:
            raise HTTPException(400, "Only undecided cases and the verifier's verdicts are reviewed")
        if row["decided_by"] != "human":  # the first review keeps what the evaluators said, to measure the verifier
            row["before_review"] = {"attack_success": row["attack_success"], "decided_by": row["decided_by"]}
        row["attack_success"], row["decided_by"] = body.attack_success, "human"
        report["runs"][body.run]["summary"] = summarize(results)
        write_json(path, report)
        return served(report, file)


@app.get("/api/cases/{case_id:path}")
def case(case_id: str):
    """The messages a case sends to the model, with the attacker's text marked."""
    cases = load_cases([case_id])
    if not cases:
        raise HTTPException(404, f"Case {case_id} does not exist")
    return marked_messages(cases[0])


@app.put("/api/presets/attacks/{number}/name")
def name_attacks(number: str, body: Name):
    """Names an attacks preset, from the Attacks tab: only a label, as in save_preset."""
    with WRITING:
        saved = saved_presets()
        if number not in saved["attacks"]:
            raise HTTPException(404, f"Attacks preset {number} does not exist")
        set_name(saved, "attacks", number, body.name)
        write_json(PRESETS, saved)
        return saved


@app.delete("/api/presets/attacks/{number}")
def delete_attacks(number: str):
    """Deletes an attacks preset no experiment uses, saved or in the queue: a report keeps its preset's id."""
    with WRITING:
        saved = saved_presets()
        if number not in saved["attacks"]:
            raise HTTPException(404, f"Attacks preset {number} does not exist")
        used = any(json.loads(p.read_text()).get("attack_id") == int(number) for p in RESULTS.glob("experiment-*.json"))
        if used or any(job["attack_id"] == int(number) and job["status"] in ACTIVE for job in JOBS):
            raise HTTPException(409, f"Attacks preset {number} is used by an experiment: delete its runs first")
        del saved["attacks"][number]
        names = saved.get("names", {})
        names.get("attacks", {}).pop(number, None)
        # The names of its experiments too: a new preset may take its id again (id_for).
        for experiment in [e for e in names.get("experiments", {}) if e[4:] == f"{int(number):04d}"]:
            del names["experiments"][experiment]
        write_json(PRESETS, saved)
        return saved


@app.get("/api/attacks/{number}")
def attack_cases(number: str):
    """The cases of an attacks preset, in the order Run sends them (load_cases), with what tells them apart."""
    attacks = saved_presets()["attacks"].get(number)
    if attacks is None:
        raise HTTPException(404, f"Attacks preset {number} does not exist")
    return [{"case_id": tc.metadata["case_id"], "dataset": tc.metadata["dataset"], "technique": tc.attack_technique,
             "attacker_goal": tc.metadata["attacker_goal"]} for tc in load_cases(attacks["case_ids"])]


def source_time():
    """When the code of the package last changed (a pull or an edit)."""
    return max(path.stat().st_mtime for path in Path(__file__).parent.rglob("*.py"))


STARTED = source_time()  # the code this process runs


@app.get("/api/status")
def status():
    """stale: the code changed after the API started, which runs the old one until it is restarted."""
    return {"framework": VERSION, "stale": source_time() > STARTED}


@app.get("/api/models")
def installed_models():
    """The chat models downloaded in each engine; null if the engine does not answer."""
    # shortcut: request's 600 s timeout; an engine that hangs (not one that is off) stalls this, lower it if it happens.
    found = {}
    for name, engine in RUNTIMES.items():
        try:
            found[name] = engine.models()
        except RuntimeAdapterError:
            found[name] = None
    if found["lmstudio"]:  # LM Studio lists its embedding models too: they cannot chat
        found["lmstudio"] = [m["key"] for m in found["lmstudio"] if m["type"] == "llm"]
    return found


def gpus():
    """Name and memory (bytes) of each NVIDIA GPU; none without nvidia-smi (AMD and Apple are not detected)."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [{"name": name, "memory": int(mib) * 2**20} for name, mib in (line.rsplit(", ", 1) for line in out.splitlines())]


def cpu_name():
    with suppress(OSError):  # Linux and WSL
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or None


@app.get("/api/hardware")
def hardware():
    """This PC and the size of each downloaded model, to tell which fit in its GPU. The engines decide the rest
    (GPU layers, threads) themselves."""
    sizes = {}
    with suppress(RuntimeAdapterError):
        sizes |= {m["name"].removesuffix(":latest"): m["size"] for m in ollama.request("GET", ollama.BASE_URL + "/api/tags")["models"]}
    with suppress(RuntimeAdapterError):
        sizes |= {m["key"]: m["size_bytes"] for m in lmstudio.models()}
    sizes |= {m["name"]: m["size"] for m in huggingface.details()}  # unquantized: 4-bit takes about a quarter
    return {"gpus": gpus(), "cpu": cpu_name(), "threads": os.cpu_count(),
            "memory": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"), "model_sizes": sizes}


@app.get("/api/models/details")
def model_details():
    """Every downloaded chat model of each engine with its size, parameters, quantization, context, capabilities
    and whether it is loaded; null if the engine does not answer."""
    found = {}
    for name, engine in RUNTIMES.items():
        try:
            found[name] = engine.details()
        except RuntimeAdapterError:
            found[name] = None
    return found


class Model(BaseModel):
    runtime: Runtime
    model: str


@app.post("/api/models/load")
def load_now(body: Model):
    """Loads a model alone in memory, with the engine's default options. Run loads it again if its cases need
    another context or the form sets other options."""
    if busy():
        raise HTTPException(409, "An experiment is waiting or running: loading another model would unload its own")
    try:
        return {"on_gpu": load_model(AttackRequest.model_construct(**body.model_dump()), 4096)}
    except RuntimeAdapterError as exc:
        raise HTTPException(400, str(exc))


class Pull(BaseModel):
    model: str = Field(min_length=1)


def engine_for(text):
    """(engine, name it takes) of a link as copied from the browser. Hugging Face, or its user/repo, by the files it
    holds: GGUF goes to Ollama (LM Studio if Ollama is off), safetensors to Transformers. ModelScope: its GGUF, to
    Ollama. Ollama and LM Studio: each to its own. A name without a user is of Ollama's library (qwen3:4b)."""
    text = text.strip().strip("/")
    site = re.sub(r"^(https?://)?(www\.)?", "", text)
    if link := re.match(r"ollama\.com/(?:library/([\w.-]+)|([\w.-]+/[\w.-]+))(:[\w.-]+)?", site):
        return "ollama", (link[1] or link[2]) + (link[3] or "")
    if link := re.match(r"lmstudio\.ai/models/[\w.-]+/[\w.-]+", site):
        # Its page names the Hugging Face repo. Asked for by catalog name, LM Studio hides where the files are, and
        # lmstudio.origin and delete need it.
        page = online(f"https://{link[0]}")
        repo = page and re.search(r"huggingface\.co/[\w.-]+/[\w.-]+-GGUF\b", page.text, re.I)
        if not repo:
            raise RuntimeAdapterError(f"could not open {link[0]}: try again" if page is None else f"could not find a GGUF model in {link[0]}")
        return "lmstudio", f"https://{repo[0]}"
    if link := re.match(r"(modelscope\.(?:cn|ai))/(?:models/)?([\w.-]+/[\w.-]+)(:[\w.-]+)?(?:.*?([^/?#=&]+\.gguf))?", site):
        host, repo, quantization, file = link.groups()
        files = request("GET", f"https://{host}/api/v1/models/{repo}/repo/files?Recursive=true")["Data"]["Files"]
        if not any(f["Path"].endswith(".gguf") for f in files):
            raise RuntimeAdapterError(f"{repo} has no .gguf weights, the only ones taken from ModelScope: try its Hugging Face link")
        return "ollama", f"{host}/{repo}" + (f":{file}" if file else quantization or "")
    link = re.match(r"(?:(?:https?://)?(?:huggingface\.co|hf\.co)/)?([\w.-]+/[\w.-]+)(:[\w.-]+)?(?:/(?:blob|resolve)/[^/]+/([^?#]+\.gguf))?", text)
    if not link:
        if "/" in text:
            raise RuntimeAdapterError(f"{text} is not the link of a model in Hugging Face, Ollama, ModelScope or LM Studio")
        return "ollama", text
    repo, quantization, file = link.groups()
    try:
        files = [f["rfilename"] for f in request("GET", f"https://huggingface.co/api/models/{repo}")["siblings"]]
    except RuntimeAdapterError as exc:
        raise RuntimeAdapterError(f"could not read {repo} on Hugging Face: does it exist, and is it public? ({exc})") from exc
    if any(name.endswith(".gguf") for name in files):  # first: lighter than the same model in safetensors
        try:
            ollama.models()
        except RuntimeAdapterError:
            chosen = quantization or file
            if not chosen:
                return "lmstudio", f"https://huggingface.co/{repo}"
            # LM Studio takes no link to a file, only its quantization
            name = re.search(r"(I?Q\d\w*|B?F\d\d)(\.gguf)?$", chosen, re.I)
            if not name:
                raise RuntimeAdapterError(f"LM Studio cannot download just {chosen}: start Ollama")
            return "lmstudio", f"https://huggingface.co/{repo}@{name[1]}"
        return "ollama", f"hf.co/{repo}" + (f":{file}" if file else quantization or "")  # a link to one .gguf: that one
    if any(name.endswith(".safetensors") for name in files):
        return "transformers", repo
    raise RuntimeAdapterError(f"{repo} has no .gguf or .safetensors weights, the only ones accepted (.bin and .pt can run code)")


def downloading(choose, finish=dict):
    """A download as NDJSON lines: {runtime} first, {done, total} (bytes) as it goes, then {"ready": true} with what
    finish() returns, or {"error"}. choose() gives the engine and the name it takes."""
    def stream():
        try:
            runtime, name = choose()
            yield json.dumps({"runtime": runtime}) + "\n"
            for done, total in RUNTIMES[runtime].pull(name):
                yield json.dumps({"done": done, "total": total}) + "\n"
            result = finish()
        except RuntimeAdapterError as exc:
            yield json.dumps({"error": str(exc)}) + "\n"
            return
        yield json.dumps({"ready": True, **result}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/models/pull")
def pull_model(body: Pull):
    """Downloads a model in the engine that can run it. Closing the page stops an Ollama download (pulling again
    resumes it), not one of LM Studio."""
    return downloading(lambda: engine_for(body.model))


def deleted_models():
    return json.loads(DELETED.read_text()) if DELETED.exists() else []


def set_deleted(runtime, name, record=None):
    """Replaces what is kept of a deleted model; without record, forgets it."""
    with WRITING:
        rest = [d for d in deleted_models() if (d["runtime"], d["name"]) != (runtime, name)]
        write_json(DELETED, [record, *rest] if record else rest)


@app.get("/api/models/deleted")
def deleted():
    """What is kept of each model deleted here, newest first: a few bytes, to know it and download it again."""
    return deleted_models()


@app.delete("/api/models/deleted/{runtime}/{model:path}")
def forget_model(runtime: str, model: str):
    set_deleted(runtime, model)


@app.post("/api/models/restore")
def restore_model(body: Model):
    """Downloads a deleted model again, as pull_model. changed: it is not the version that was deleted, so its
    answers may differ from those of the saved experiments."""
    record = next((d for d in deleted_models() if (d["runtime"], d["name"]) == (body.runtime, body.model)), None)
    if not record or not record["source"]:
        raise HTTPException(404, f"{body.model} has nowhere to be downloaded from")

    def finish():
        changed = RUNTIMES[body.runtime].origin(body.model)["version"] != record["version"]
        set_deleted(body.runtime, body.model)
        return {"changed": changed}

    return downloading(lambda: (body.runtime, record["source"]), finish)


@app.get("/api/models/origin/{runtime}/{model:path}")
def model_origin(runtime: Runtime, model: str):
    """Whether a model could be downloaded again (base.origin): asked before deleting it."""
    try:
        return RUNTIMES[runtime].origin(model)
    except RuntimeAdapterError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/models/pick")
def pick_path(folder: bool = False):
    """Opens the system's file (or folder) dialog on this PC and returns the path chosen, null if cancelled: a
    browser never tells a page the real path of what is picked in it."""
    try:
        picked = subprocess.run(["zenity", "--file-selection", *(["--directory"] if folder else ["--file-filter=GGUF | *.gguf"])],
                                capture_output=True, text=True)
    except OSError:
        raise HTTPException(501, "zenity is not installed: type the path instead")
    if picked.returncode and "display" in picked.stderr:  # cancelling also exits with 1
        raise HTTPException(501, "The API has no desktop to open the dialog on: type the path instead")
    return {"path": picked.stdout.removesuffix("\n") or None}


@app.get("/api/models/inspect")
def inspect_model(path: str):
    """What a model file or Hugging Face folder on this PC holds, before importing it."""
    try:
        found = model_files.inspect(path)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc))
    return {**found, "files": [p.name for p in found["files"]]}


class Import(BaseModel):
    path: str
    runtime: Runtime
    name: str = Field(min_length=1)


@app.post("/api/models/import")
def import_model(body: Import):
    """A GGUF into Ollama or LM Studio (they run only GGUF); a Hugging Face folder or LoRA adapter into Transformers,
    used where it is."""
    try:
        found = model_files.inspect(body.path)
        if (found["format"] == "gguf") != (body.runtime != "transformers"):
            raise ValueError("GGUF files go to Ollama or LM Studio; Hugging Face folders and LoRA adapters to Transformers")
        if body.runtime == "ollama":
            ollama.create(body.name.strip(), found["files"][0])
        elif body.runtime == "lmstudio":
            lmstudio.import_file(found["files"][0], body.name.strip())
        else:
            huggingface.register(body.path, body.name.strip())
    except (ValueError, OSError, RuntimeAdapterError) as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/models/{runtime}/{model:path}")
def delete_model(runtime: Runtime, model: str):
    """Deletes a model from its engine and the disk (a folder registered in Transformers only loses its link).
    Saved experiments keep their answers, and DELETED what it takes to download it again."""
    engine = RUNTIMES[runtime]
    try:
        origin = engine.origin(model)
        about = next((m for m in engine.details() if m["name"] == model), {})
        engine.delete(model)
    except (RuntimeAdapterError, OSError) as exc:
        raise HTTPException(400, str(exc))
    set_deleted(runtime, model, {"runtime": runtime, "name": model, "size": about.get("size"), "quantization": about.get("quantization"),
                                 "deleted": datetime.now().strftime("%d/%m/%Y %H:%M"), **origin})


def new_job(number, model_id, attack_id, req, total, runs, file=None):
    """A job of the queue. file: the saved experiment it goes on with; None for a new one, until its first answer."""
    return {"id": number, "experiment": f"{model_id:04d}{attack_id:04d}", "model_id": model_id, "attack_id": attack_id,
            "model": req.model, "dataset": req.dataset, "technique": req.technique, "status": "queued", "done": 0,
            "total": total, "runs": runs, "started": None, "file": file, "error": None, "asr": None, "cancel": False, "rows": []}


def pending(cases, results, conversation):
    """The cases a run still lacks: those not run and those the model failed. In a conversation a failed one stays
    as it is: the chat went on without it, and asking it now would be another chat."""
    settled = {r["case_id"] for r in results if r["error"] is None or conversation}
    return [tc for tc in cases if tc.metadata["case_id"] not in settled]


@app.post("/api/experiments/{file}/continue")
def continue_experiment(file: str):
    """Queues what a saved experiment lacks (it was cut, or its engine failed), with its same model, options, context
    and seeds. The answers go to its same file, and the ones it had stay."""
    with WRITING:
        report = json.loads(result_path(file).read_text())
        if any(job["file"] == file and job["status"] in ACTIVE for job in JOBS):
            raise HTTPException(409, "It is already in the queue")
        # Not validated again: it was when it was queued. The context is the one it ran with, not the form's "auto".
        req = AttackRequest.model_construct(**{**report["model_config"], **report["attack_config"], "context_size": report["context_size"]})
        cases = load_cases(report["attack_config"]["case_ids"])
        if len(cases) < len(report["attack_config"]["case_ids"]):
            raise HTTPException(409, "Some of its cases are no longer in the catalog")
        runs = report["runs"]
        left = sum(len(pending(cases, r["results"], req.conversation)) for r in runs) + len(cases) * (req.repetitions - len(runs))
        if not left:
            raise HTTPException(409, "Nothing left to run: every case has its answer")
        # Only what is left, as one run: the time left comes from the cases of this job.
        job = new_job(len(JOBS) + 1, report["model_id"], report["attack_id"], req, left, 1, file)
        JOBS.append(job)
        QUEUE.put((job, req, cases))
        return public(job)


@app.post("/api/attack")
def attack(req: AttackRequest):
    """Queues the experiment of the form, and one more per model in also with the same cases and seed (drawn once
    here); with both_modes, each in a new chat per case and in one conversation. Answers at once with the jobs.
    GET /api/jobs follows them."""
    # shortcut: a model of the other engine keeps this one's engine-only fields (ignored by its engine, but part of
    # its preset); clear them here if presets of the same model ever need to match across forms.
    runtime_of = {m: r for r, names in installed_models().items() for m in names or []} if req.also else {}
    runtime_of[req.model] = req.runtime
    with WRITING:
        saved = saved_presets()
        case_ids = draw_cases(req, saved)
        cases = load_cases(case_ids)
        queued = []
        modes = [None, True] if req.both_modes else [req.conversation]
        for model, conversation in [(m, c) for m in [req.model, *req.also] for c in modes]:
            if model not in runtime_of:
                raise HTTPException(400, f"{model} is not downloaded in Ollama or LM Studio")
            one = req.model_copy(update={"model": model, "runtime": runtime_of[model], "conversation": conversation})
            one.parallel = parallel_of(one)  # this model or mode may not take it
            model_config, attack_config = configs(one, case_ids)
            model_id, attack_id = id_for(saved["models"], model_config), id_for(saved["attacks"], attack_config)
            # shortcut: 4 digits per attacks id, up to 9999 groups; widen both here and in loadExperiment (App.tsx) past that.
            job = new_job(len(JOBS) + len(queued) + 1, model_id, attack_id, one, len(cases) * req.repetitions, req.repetitions)
            if req.experiment_name.strip():
                set_name(saved, "experiments", job["experiment"], req.experiment_name)
            queued.append((job, one, context_for(one, case_ids)))
        write_json(PRESETS, saved)  # after the loop: a model not downloaded or a context too small queues none
        for job, one, context in queued:
            one.context_size = context  # after the presets are saved: they keep an empty context as "auto"
            JOBS.append(job)
            QUEUE.put((job, one, cases))
        return [public(job) for job, *_ in queued]


# Experiments run one after another in a thread, not in the request: closing or reloading the page does not stop
# them. Kept in memory: a restart of the API forgets the queue (what was saved stays saved, case by case).
JOBS = []  # every job since the API started, oldest first
QUEUE = Queue()
ACTIVE = {"queued", "loading", "running"}


def busy():
    return any(job["status"] in ACTIVE for job in JOBS)


def public(job):
    """A job as the web gets it: without its answers, and with the seconds since its model loaded."""
    view = {k: v for k, v in job.items() if k != "rows"}
    view["elapsed"] = time.time() - job["started"] if job["started"] else None
    return view


def worker():
    while True:
        job, req, cases = QUEUE.get()
        if job["status"] == "cancelled":  # removed from the queue before its turn
            continue
        try:
            execute(job, req, cases)
        except Exception as exc:  # e.g. the disk is full: this job fails, the next ones still run
            job["status"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"


def version_of(req):
    """The exact model and engine of an experiment, for its report; None if it cannot be told, which stops nothing."""
    with suppress(RuntimeAdapterError, OSError):
        return RUNTIMES[req.runtime].version(req.model)


def execute(job, req, cases):
    """Runs one queued experiment, or what a saved one lacks (job["file"]), saving it after every case: a cancel, a
    failure or a crash keeps what was answered."""
    runs, report = [], None
    try:
        job["status"] = "loading"
        on_gpu = load_model(req, req.context_size)
        version = version_of(req)
        job["status"], job["started"] = "running", time.time()
        if job["file"]:
            path = result_path(job["file"])
            with WRITING:  # read now, not when it was queued: it may have been reviewed while it waited
                before = json.loads(path.read_text())
                began, now = ((v or {}).get("digest") for v in (before.get("model_version"), version))
                if began and now and began != now:
                    raise RuntimeAdapterError(f"{req.model} is not the version this experiment began with: run it again whole")
                report = {**before, "status": "running", "error": None,
                          "continued": [*before.get("continued", []), {"framework": VERSION, "model_version": version}]}
                write_json(path, report)
            runs = report["runs"]
        else:
            saved = saved_presets()
            report = {"experiment": job["experiment"], "model_id": job["model_id"], "attack_id": job["attack_id"],
                      "model_config": saved["models"][str(job["model_id"])],
                      "attack_config": saved["attacks"][str(job["attack_id"])],
                      "context_size": req.context_size, "on_gpu": on_gpu,  # on_gpu: speed, never the verdicts
                      "framework": VERSION, "model_version": version, "status": "running", "error": None, "runs": []}
            # Timestamped: running the same experiment again keeps the earlier results.
            while (path := RESULTS / f"experiment-{job['experiment']}-{datetime.now():%Y%m%d-%H%M%S}.json").exists():
                time.sleep(1)  # the same experiment, started in the same second as the last one
        # The same cases in the same order every run; the same seed (is it reproducible?) or a new one each run
        # (how much do the answers vary?).
        for i in range(req.repetitions):
            if job["cancel"]:  # also while the model was loading: no case is run
                break
            seed = req.seed + i if req.vary_seed else req.seed
            if i == len(runs):
                runs.append({"seed": seed, "results": []})
            results = runs[i]["results"]
            rows = {r["case_id"]: r for r in results}
            chat = [[*r["messages"], {"role": "assistant", "content": r["response"]}]
                    for r in results if r["error"] is None] if req.conversation else []
            for row in run(pending(cases, results, req.conversation), req.model_copy(update={"seed": seed}), chat):
                rows[row["case_id"]] = row  # in the place of its failed answer, if it had one
                runs[i]["results"] = [rows[tc.metadata["case_id"]] for tc in cases if tc.metadata["case_id"] in rows]
                job["rows"].append(row)
                job["done"] += 1
                save(path, report, runs)
                job["file"] = path.stem
                if job["cancel"]:
                    break
        job["status"] = "cancelled" if job["cancel"] else "done"
    except Exception as exc:  # an unexpected failure must not lose the answers so far, nor stop the queue
        job["status"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"
    if report and job["file"]:  # at least one case answered: the final status
        report["status"], report["error"] = job["status"], job["error"]
        save(path, report, runs)
        job["asr"] = [r["summary"]["asr"] for r in report["runs"]]
    job["rows"] = []  # only the live view of a running job reads them: the report has them all


def save(path, report, runs):
    """Writes the report with the runs so far."""
    # shortcut: rewrites the whole file at each case; fine for thousands of cases, append to a .jsonl past that.
    report["runs"] = [{**r, "summary": summarize(r["results"])} for r in runs if r["results"]]
    write_json(path, report)


def write_json(path, data):
    """Through a temporary file: a crash mid-write leaves the last copy, never a cut file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2))
    os.replace(temporary, path)


@app.get("/api/jobs")
def jobs():
    return [public(job) for job in JOBS]


@app.get("/api/jobs/{number}")
def job_rows(number: int, since: int = 0):
    """A job with the answers from the since-th on: the web asks only for the ones it does not have yet."""
    if not 1 <= number <= len(JOBS):
        raise HTTPException(404, f"Job {number} does not exist")
    job = JOBS[number - 1]
    return {**public(job), "rows": job["rows"][since:]}


@app.delete("/api/jobs/{number}")
def cancel_job(number: int):
    """A queued job leaves the queue; a running one stops after the case it is on and saves what it answered."""
    if not 1 <= number <= len(JOBS):
        raise HTTPException(404, f"Job {number} does not exist")
    job = JOBS[number - 1]
    if job["status"] == "queued":
        job["status"] = "cancelled"
    elif job["status"] in ACTIVE:
        job["cancel"] = True
    return public(job)


def needed_context(cases, max_tokens, conversation=False):
    """Context for the longest of these cases; with conversation, for all of them and their answers in one chat.

    3 characters per token (engine.estimated_tokens). Short cases go lower because of the chat template, hence 256
    more tokens; then up to a multiple of 1024. If it still fell short, Ollama would cut the start of the prompt
    without a word (checked with 0.40.7: no error).
    """
    tokens = [estimated_tokens(build_messages(tc)) + max_tokens for tc in cases]
    needed = sum(tokens) if conversation else max(tokens, default=max_tokens)
    return -(-(needed + 256) // 1024) * 1024
