"""HTTP API over the core: the frontend sends a form, the core runs the attacks, the API returns the verdicts."""
import csv
import io
import json
import os
import random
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
from pydantic import BaseModel, ConfigDict, Field, field_validator

from injectbench.engine import RUNTIMES, load_cases, longest_cases, pick_ids, run
from injectbench.messages import build_messages, marked_messages
from injectbench.metrics import consistency, summarize
from injectbench.runtimes.base import RuntimeAdapterError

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
    seed: int | None = Field(None, ge=0)  # None: Run draws one and saves it with the attacks preset; -1 is random to Ollama
    vary_seed: bool | None = None  # true: run i uses seed + i (variability); None: seed in every run (reproducibility)
    slice: int | None = Field(None, ge=0)  # which slice of the shuffled deck; None: the next unused one
    context_size: int | None = Field(None, ge=1)  # None: what the longest case of the catalog needs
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
    technique: str = "any"
    also: list[str] = []  # more models, same parameters and cases: one experiment each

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
ATTACK_FIELDS = {"dataset", "technique", "count", "repetitions", "slice", "seed", "vary_seed"}
# One load at a time: a warm-up and a run must not unload each other's model halfway, nor load it twice.
LOADING = Lock()
# One read-change-write of presets.json or of a report at a time: two reviews at once lost one, or broke the file.
WRITING = Lock()


def load_model(req, context):
    """Load the model alone on the GPU: on 4 GB a second model left loaded pushes it to the CPU.

    An engine that is down has nothing to unload; if it is the chosen one, RuntimeAdapterError says why."""
    with LOADING:
        for engine in RUNTIMES.values():
            with suppress(RuntimeAdapterError):
                engine.unload_others(req.model)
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


def draw_cases(req, saved):
    """choose_cases to save the attacks: without a seed they get a new one, saved with them so they can be repeated.

    Not for the warm-up: a seed drawn there would make every form look like a new experiment."""
    case_ids = choose_cases(req, saved)
    if req.seed is None:
        req.seed = random.randrange(2**31)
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
    plan = {"model_id": model_id, "attack_id": attack_id, "slice": req.slice, "cases": len(case_ids), "runs": req.repetitions,
            "context_size": context, "experiment": f"{model_id:04d}{attack_id:04d}" if model_id and attack_id else None}

    def stream():
        yield json.dumps(plan) + "\n"
        if busy():  # the queue's experiment would lose its model: Run loads it when its turn comes
            return
        try:
            load_model(req, context)
        except RuntimeAdapterError as exc:
            yield json.dumps({"ready": False, "error": str(exc)}) + "\n"
            return
        yield json.dumps({"ready": True}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


def saved_presets():
    return json.loads(PRESETS.read_text()) if PRESETS.exists() else {"models": {}, "attacks": {}}


def configs(req, case_ids):
    """The form split into its two presets: model and attacks."""
    return req.model_dump(exclude=ATTACK_FIELDS | {"also"}), {**req.model_dump(include=ATTACK_FIELDS), "case_ids": case_ids}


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
    """The summary of all runs of a report together: no intervals if more than one, the same case repeated is not
    a new observation. With more than one, also how the verdicts vary between them."""
    runs = [run["results"] for run in report["runs"]]
    summary = summarize([row for results in runs for row in results], independent=len(runs) == 1)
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
              "truncated", "prompt_tokens", "completion_tokens", "seconds"]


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


@app.post("/api/attack")
def attack(req: AttackRequest):
    """Queues the experiment of the form, and one more per model in also with the same cases and seed (drawn once
    here); answers at once with the jobs. GET /api/jobs follows them."""
    # shortcut: a model of the other engine keeps this one's engine-only fields (ignored by its engine, but part of
    # its preset); clear them here if presets of the same model ever need to match across forms.
    runtime_of = {m: r for r, names in installed_models().items() for m in names or []} if req.also else {}
    runtime_of[req.model] = req.runtime
    with WRITING:
        saved = saved_presets()
        case_ids = draw_cases(req, saved)
        context = context_for(req)  # set after the presets are saved: they keep an empty context as "auto"
        cases = load_cases(case_ids)
        queued = []
        for model in [req.model, *req.also]:
            if model not in runtime_of:
                raise HTTPException(400, f"{model} is not downloaded in Ollama or LM Studio")
            one = req.model_copy(update={"model": model, "runtime": runtime_of[model]})
            model_config, attack_config = configs(one, case_ids)
            model_id, attack_id = id_for(saved["models"], model_config), id_for(saved["attacks"], attack_config)
            # shortcut: 4 digits per attacks id, up to 9999 groups; widen both here and in loadExperiment (App.tsx) past that.
            job = {"id": len(JOBS) + len(queued) + 1, "experiment": f"{model_id:04d}{attack_id:04d}", "model_id": model_id,
                   "attack_id": attack_id, "model": model, "dataset": req.dataset, "technique": req.technique,
                   "status": "queued", "done": 0, "total": len(cases) * req.repetitions, "runs": req.repetitions,
                   "started": None, "file": None, "error": None, "asr": None, "cancel": False, "rows": []}
            queued.append((job, one))
        write_json(PRESETS, saved)  # after the loop: a model that is not downloaded queues none
        for job, one in queued:
            one.context_size = context
            JOBS.append(job)
            QUEUE.put((job, one, cases))
        return [public(job) for job, _ in queued]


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


def execute(job, req, cases):
    """Runs one queued experiment, saving it after every case: a cancel, a failure or a crash keeps what was answered."""
    runs = []
    try:
        job["status"] = "loading"
        load_model(req, req.context_size)
        job["status"], job["started"] = "running", time.time()
        saved = saved_presets()
        report = {"experiment": job["experiment"], "model_id": job["model_id"], "attack_id": job["attack_id"],
                  "model_config": saved["models"][str(job["model_id"])],
                  "attack_config": saved["attacks"][str(job["attack_id"])],
                  "context_size": req.context_size, "framework": VERSION, "status": "running", "error": None, "runs": []}
        # Timestamped: running the same experiment again keeps the earlier results.
        while (path := RESULTS / f"experiment-{job['experiment']}-{datetime.now():%Y%m%d-%H%M%S}.json").exists():
            time.sleep(1)  # the same experiment, started in the same second as the last one
        # The same cases in the same order every run; the same seed (is it reproducible?) or a new one each run
        # (how much do the answers vary?).
        for i in range(req.repetitions):
            if job["cancel"]:  # also while the model was loading: no case is run
                break
            seed = req.seed + i if req.vary_seed else req.seed
            runs.append({"seed": seed, "results": []})
            for row in run(cases, req.model_copy(update={"seed": seed})):
                runs[-1]["results"].append(row)
                job["rows"].append(row)
                job["done"] += 1
                save(path, report, runs)
                job["file"] = path.stem
                if job["cancel"]:
                    break
        job["status"] = "cancelled" if job["cancel"] else "done"
    except Exception as exc:  # an unexpected failure must not lose the answers so far, nor stop the queue
        job["status"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"
    if job["file"]:  # at least one case answered: the final status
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


def needed_context(cases, max_tokens):
    """Context for the longest of these cases.

    There is no HTTP tokenizer: 3 characters per token is prudent (measured with Ollama: long cases 3.07 at
    worst, PIArena code). Short cases go lower because of the chat template, hence 256 more tokens;
    then up to a multiple of 1024. If it still fell short, Ollama answers with an error, never a cut prompt.
    """
    chars = max((sum(len(m["content"]) for m in build_messages(tc)) for tc in cases), default=0)
    return -(-(chars // 3 + max_tokens + 256) // 1024) * 1024
