"""Running experiments: warm-up, calibration, the queue."""
from fastapi import APIRouter, HTTPException

from injectbench import storage
from injectbench.catalog import load_cases, pick_ids
from injectbench.engine import RUNTIMES, speed
from injectbench.form import AttackRequest, parallel_of
from injectbench.jobs import ACTIVE, JOBS, busy, enqueue, new_job, pending, public
from injectbench.preparation import (
    LOADING, choose_cases, context_for, draw_cases, load_model, needed_context, technique_of, unload_others,
)
from injectbench.routes.models import installed_models
from injectbench.routes.stream import stream
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.storage import (
    WRITING, attack_config, experiment_number, find_id, id_for, model_config, read_report, saved_presets, set_name,
)

router = APIRouter()


@router.post("/api/warmup")
def warmup(req: AttackRequest):
    """What Run would do with this form, at once; then {"ready": true} once the model is loaded for it.

    The web calls it while the form is filled in, so Run does not wait for the model."""
    saved = saved_presets()
    case_ids = choose_cases(req, saved)
    context = context_for(req, case_ids)
    model_id = find_id(saved["models"], model_config(req))
    attack_id = find_id(saved["attacks"], attack_config(req, case_ids))

    def messages():
        yield {
            "model_id": model_id,
            "attack_id": attack_id,
            "slice": req.slice,
            "cases": len(case_ids),
            "runs": req.repetitions,
            "context_size": context,
            "experiment": experiment_number(model_id, attack_id) if model_id and attack_id else None,
        }
        if busy():  # the queue's experiment would lose its model: Run loads it when its turn comes
            return
        try:
            yield {"ready": True, "on_gpu": load_model(req, context)}
        except RuntimeAdapterError as exc:
            yield {"ready": False, "error": str(exc)}

    return stream(messages())


CASES_AT_ONCE = [1, 2, 4, 8, 16, 32, 64, 128, 256]  # 256: the most of llama.cpp, which Ollama and LM Studio run (LLAMA_MAX_SEQ)


@router.post("/api/calibrate")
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
    more = pick_ids(req.dataset, 2 * CASES_AT_ONCE[-1], 0, technique_of(req))
    cases = [case for case in load_cases([*ids, *more]) if needed_context([case], req.max_tokens) <= context]

    def messages():
        best, fastest = 1, 0
        for parallel in CASES_AT_ONCE:
            yield {"trying": parallel}
            try:
                now = measured_speed(req, cases, context, parallel)
            except RuntimeAdapterError as exc:
                if parallel == 1:
                    yield {"error": str(exc)}
                    return
                break  # it does not fit
            if now is None:
                yield {"error": "an experiment was queued meanwhile"}
                return
            yield {"parallel": parallel, "speed": round(now)}
            if now <= 1.1 * fastest:
                break
            best, fastest = parallel, now
        yield {"best": best}

    return stream(messages())


def measured_speed(req, cases, context, parallel):
    """Tokens per second with that many cases at once; None if an experiment was queued meanwhile."""
    # Short answers, to be quick; the same for every step.
    config = req.model_copy(update={"parallel": parallel, "context_size": context, "max_tokens": min(req.max_tokens, 64),
                                    "temperature": 0, "seed": 0})
    sample = [cases[i % len(cases)] for i in range(max(8, 2 * parallel))]
    with LOADING:  # only while measuring: a page closed midway must not keep it
        if busy():  # the experiment's model may be loaded already
            return None
        unload_others(None)  # also this model: what it remembers of the last step would speed this one up
        RUNTIMES[req.runtime].load(config, context)
        return speed(sample, config)


@router.post("/api/attack")
def attack(req: AttackRequest):
    """Queues the experiment of the form, and one more per model in also with the same cases and seed (drawn once
    here); with both_modes, each in a new chat per case and in one conversation. Answers at once with the jobs.
    GET /api/jobs follows them."""
    runtime_of = {}
    if req.also:
        for runtime, names in installed_models().items():
            runtime_of.update({name: runtime for name in names or []})
    runtime_of[req.model] = req.runtime

    with WRITING:
        saved = saved_presets()
        case_ids = draw_cases(req, saved)
        cases = load_cases(case_ids)
        queued = []
        for model in [req.model, *req.also]:
            if model not in runtime_of:
                raise HTTPException(400, f"{model} is not downloaded in Ollama or LM Studio")
            for conversation in [None, True] if req.both_modes else [req.conversation]:
                # shortcut: a model of the other engine keeps this one's engine-only fields (ignored by its engine, but
                # part of its preset); clear them here if presets of the same model ever need to match across forms.
                one = req.model_copy(update={"model": model, "runtime": runtime_of[model], "conversation": conversation})
                one.parallel = parallel_of(one)  # this model or mode may not take it
                model_id = id_for(saved["models"], model_config(one))
                attack_id = id_for(saved["attacks"], attack_config(one, case_ids))
                if req.experiment_name.strip():
                    set_name(saved, "experiments", experiment_number(model_id, attack_id), req.experiment_name)
                # After its preset, which keeps an empty context as "auto".
                one.context_size = context_for(one, case_ids)
                job = new_job(model_id, attack_id, one, total=len(cases) * req.repetitions, runs=req.repetitions)
                queued.append((job, one))

        # After the loop: a model not downloaded or a context too small queues none.
        storage.write_json(storage.PRESETS, saved)
        for job, one in queued:
            enqueue(job, one, cases)
        return [public(job) for job, _ in queued]


@router.post("/api/experiments/{file}/continue")
def continue_experiment(file: str):
    """Queues what a saved experiment lacks (it was cut, or its engine failed), with its same model, options, context
    and seeds. The answers go to its same file, and the ones it had stay."""
    with WRITING:
        report = read_report(file)
        if any(job["file"] == file and job["status"] in ACTIVE for job in JOBS):
            raise HTTPException(409, "It is already in the queue")
        # Not validated again: it was when it was queued. The context is the one it ran with, not the form's "auto".
        saved = {**report["model_config"], **report["attack_config"], "context_size": report["context_size"]}
        req = AttackRequest.model_construct(**saved)
        case_ids = report["attack_config"]["case_ids"]
        cases = load_cases(case_ids)
        if len(cases) < len(case_ids):
            raise HTTPException(409, "Some of its cases are no longer in the catalog")

        left = len(cases) * (req.repetitions - len(report["runs"]))  # the runs that did not start
        for run in report["runs"]:
            left += len(pending(cases, run["results"], req.conversation))
        if not left:
            raise HTTPException(409, "Nothing left to run: every case has its answer")

        # Only what is left, as one run: the time left comes from the cases of this job.
        job = new_job(report["model_id"], report["attack_id"], req, total=left, runs=1, file=file)
        enqueue(job, req, cases)
        return public(job)


@router.get("/api/jobs")
def jobs():
    return [public(job) for job in JOBS]


def find_job(number):
    if not 1 <= number <= len(JOBS):
        raise HTTPException(404, f"Job {number} does not exist")
    return JOBS[number - 1]


@router.get("/api/jobs/{number}")
def job_rows(number: int, since: int = 0):
    """A job with the answers from the since-th on: the web asks only for the ones it does not have yet."""
    job = find_job(number)
    return {**public(job), "rows": job["rows"][since:]}


@router.delete("/api/jobs/{number}")
def cancel_job(number: int):
    """A queued job leaves the queue; a running one stops after the case it is on and saves what it answered."""
    job = find_job(number)
    if job["status"] == "queued":
        job["status"] = "cancelled"
    elif job["status"] in ACTIVE:
        job["cancel"] = True
    return public(job)
