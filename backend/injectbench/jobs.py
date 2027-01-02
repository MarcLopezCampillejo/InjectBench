"""The queue: experiments run one after another in a thread, not in the request, so closing the page does not stop them.

In memory: a restart of the API forgets the queue (what was saved stays saved, case by case)."""
import json
import time
from contextlib import suppress
from datetime import datetime
from queue import Queue

from injectbench import storage
from injectbench.engine import RUNTIMES, run
from injectbench.metrics import summarize
from injectbench.preparation import load_model
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.storage import WRITING, experiment_number, result_path, saved_presets, write_json
from injectbench.version import VERSION

JOBS = []  # every job since the API started, oldest first
QUEUE = Queue()  # (job, req, cases) of the ones waiting
ACTIVE = {"queued", "loading", "running"}


def new_job(model_id, attack_id, req, total, runs, file=None):
    """A job, not queued yet. file: the saved experiment it goes on with; None for a new one, until its first answer."""
    return {
        "id": None,  # enqueue gives it
        "experiment": experiment_number(model_id, attack_id),
        "model_id": model_id,
        "attack_id": attack_id,
        "model": req.model,
        "dataset": req.dataset,
        "technique": req.technique,
        "status": "queued",
        "done": 0,
        "total": total,
        "runs": runs,
        "started": None,
        "file": file,
        "error": None,
        "asr": None,
        "cancel": False,
        "rows": [],  # the answers so far, for the live view
    }


def enqueue(job, req, cases):
    job["id"] = len(JOBS) + 1
    JOBS.append(job)
    QUEUE.put((job, req, cases))


def busy():
    return any(job["status"] in ACTIVE for job in JOBS)


def public(job):
    """A job as the web gets it: without its answers, and with the seconds since its model loaded."""
    view = {name: value for name, value in job.items() if name != "rows"}
    view["elapsed"] = time.time() - job["started"] if job["started"] else None
    return view


def pending(cases, results, conversation):
    """The cases a run still lacks: those not run and those the model failed. In a conversation a failed one stays
    as it is: the chat went on without it, and asking it now would be another chat."""
    settled = {row["case_id"] for row in results if row["error"] is None or conversation}
    return [case for case in cases if case.metadata["case_id"] not in settled]


def worker():
    while True:
        job, req, cases = QUEUE.get()
        if job["status"] == "cancelled":  # removed from the queue before its turn
            continue
        try:
            execute(job, req, cases)
        except Exception as exc:  # e.g. the disk is full: this job fails, the next ones still run
            fail(job, exc)


def fail(job, exc):
    job["status"] = "failed"
    job["error"] = f"{type(exc).__name__}: {exc}"


def execute(job, req, cases):
    """Runs one queued experiment, or what a saved one lacks (job["file"]), saving it after every case: a cancel, a
    failure or a crash keeps what was answered."""
    report = None
    try:
        job["status"] = "loading"
        on_gpu = load_model(req, req.context_size)
        version = version_of(req)
        job["status"] = "running"
        job["started"] = time.time()
        if job["file"]:
            path = result_path(job["file"])
            report = reopened_report(path, req, version)
        else:
            path = new_path(job["experiment"])
            report = new_report(job, req, version, on_gpu)
        # The same cases in the same order every run.
        for i in range(req.repetitions):
            if job["cancel"]:  # also while the model was loading: no case is run
                break
            run_once(i, job, req, cases, path, report)
        job["status"] = "cancelled" if job["cancel"] else "done"
    except Exception as exc:  # an unexpected failure must not lose the answers so far, nor stop the queue
        fail(job, exc)

    if report and job["file"]:  # at least one case answered: the final status
        report["status"], report["error"] = job["status"], job["error"]
        report["runs"] = [run for run in report["runs"] if run["results"]]  # the last one may have failed at its start
        save(path, report)
        job["asr"] = [run["summary"]["asr"] for run in report["runs"]]
    job["rows"] = []  # only the live view of a running job reads them: the report has them all


def version_of(req):
    """The exact model and engine of an experiment, for its report; None if it cannot be told, which stops nothing."""
    with suppress(RuntimeAdapterError, OSError):
        return RUNTIMES[req.runtime].version(req.model)


def new_path(experiment):
    """Timestamped: running the same experiment again keeps the earlier results."""
    while True:
        path = storage.RESULTS / f"experiment-{experiment}-{datetime.now():%Y%m%d-%H%M%S}.json"
        if not path.exists():
            return path
        time.sleep(1)  # the same experiment, started in the same second as the last one


def new_report(job, req, version, on_gpu):
    saved = saved_presets()
    return {
        "experiment": job["experiment"],
        "model_id": job["model_id"],
        "attack_id": job["attack_id"],
        "model_config": saved["models"][str(job["model_id"])],
        "attack_config": saved["attacks"][str(job["attack_id"])],
        "context_size": req.context_size,
        "on_gpu": on_gpu,  # speed, never the verdicts
        "framework": VERSION,
        "model_version": version,
        "status": "running",
        "error": None,
        "runs": [],
    }


def reopened_report(path, req, version):
    """The report of an experiment that goes on, marked as running. Refused if its model is another one now."""
    with WRITING:  # read now, not when it was queued: it may have been reviewed while it waited
        report = json.loads(path.read_text())
        began = (report.get("model_version") or {}).get("digest")
        now = (version or {}).get("digest")
        if began and now and began != now:
            raise RuntimeAdapterError(f"{req.model} is not the version this experiment began with: run it again whole")
        report["status"] = "running"
        report["error"] = None
        report.setdefault("continued", []).append({"framework": VERSION, "model_version": version})
        write_json(path, report)
    return report


def run_once(i, job, req, cases, path, report):
    """Run number i: every case once, or the ones it lacks. Saves the report after each answer."""
    # The same seed every run (is it reproducible?) or a new one each (how much do the answers vary?).
    seed = req.seed + i if req.vary_seed else req.seed
    if i == len(report["runs"]):
        report["runs"].append({"seed": seed, "results": []})
    this_run = report["runs"][i]
    earlier = this_run["results"]
    rows = {row["case_id"]: row for row in earlier}

    chat = []  # what the model already saw, in a conversation that goes on
    if req.conversation:
        for row in earlier:
            if row["error"] is None:
                chat.append([*row["messages"], {"role": "assistant", "content": row["response"]}])

    for row in run(pending(cases, earlier, req.conversation), req.model_copy(update={"seed": seed}), chat):
        rows[row["case_id"]] = row  # in the place of its failed answer, if it had one
        in_order = [case.metadata["case_id"] for case in cases]
        this_run["results"] = [rows[case_id] for case_id in in_order if case_id in rows]
        save(path, report)
        job["rows"].append(row)
        job["done"] += 1
        job["file"] = path.stem
        if job["cancel"]:
            break


def save(path, report):
    # shortcut: rewrites the whole file at each case; fine for thousands of cases, append to a .jsonl past that.
    for run in report["runs"]:
        run["summary"] = summarize(run["results"])
    write_json(path, report)
