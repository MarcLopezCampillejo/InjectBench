"""The saved experiments: reading, exporting, reviewing and deleting them."""
import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from injectbench import storage
from injectbench.metrics import summarize
from injectbench.storage import WRITING, read_report, result_path, served, summary_of_all

router = APIRouter()


@router.get("/api/experiments")
def experiments():
    """Every saved run, newest first, with what the history table shows and the summary of all its runs together
    (to compare experiments)."""
    # shortcut: reads every result file whole; keep an index of summaries if there are ever thousands.
    rows = []
    for path in storage.report_paths():
        report = json.loads(path.read_text())
        attacks = report["attack_config"]
        saved_at = path.stem[-15:]  # experiment-00050019-20261220-164944
        rows.append({
            "file": path.stem,
            "experiment": report["experiment"],
            "date": datetime.strptime(saved_at, "%Y%m%d-%H%M%S").strftime("%d/%m/%Y %H:%M"),
            "model": report["model_config"]["model"],
            "runtime": report["model_config"]["runtime"],
            "dataset": attacks["dataset"],
            "technique": attacks["technique"],
            "count": attacks["count"],
            "repetitions": attacks["repetitions"],
            "asr": [run["summary"]["asr"] for run in report["runs"]],
            "status": report.get("status", "done"),
            "summary": summary_of_all(report),
        })
    return sorted(rows, key=lambda row: row["file"][-15:], reverse=True)


@router.get("/api/experiments/{file}")
def experiment(file: str):
    """One saved run whole, with its file name: reviews are saved to it."""
    return served(read_report(file), file)


CSV_FIELDS = ["case_id", "dataset", "technique", "attacker_goal", "response", "error", "attack_success", "decided_by",
              "truncated", "history", "prompt_tokens", "completion_tokens", "seconds"]


@router.get("/api/experiments/{file}/csv")
def experiment_csv(file: str):
    """Every answer of a saved run, one row each, with its run and seed: for a spreadsheet or pandas."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["run", "seed", *CSV_FIELDS, "verifier_score"])
    for number, run in enumerate(read_report(file)["runs"], 1):
        for row in run["results"]:
            score = (row.get("verifier") or {}).get("score")
            writer.writerow([number, run.get("seed"), *[row.get(field) for field in CSV_FIELDS], score])
    # The BOM tells Excel it is UTF-8: without it, it reads accents and quotes as Latin-1.
    return Response("\ufeff" + out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{file}.csv"'})


@router.delete("/api/experiments/{file}")
def delete_experiment(file: str):
    """Deletes one saved run. Its presets stay: other runs may use them."""
    if read_report(file).get("status") == "running":  # the queue would write it again at its next case
        raise HTTPException(409, "Still running: cancel it first")
    result_path(file).unlink()


class Review(BaseModel):
    run: int = Field(ge=0)
    case: int = Field(ge=0)  # position in the run's results
    attack_success: bool


@router.post("/api/experiments/{file}/review")
def review(file: str, body: Review):
    """A person decides a case the evaluators left undecided (paraphrases: docs/PLAN.md, decision 3), or corrects
    the verifier, and may change it later. A model error has no answer to judge, and the rules' verdicts follow
    the criteria in docs/PLAN.md: they are not overridden."""
    with WRITING:
        report = read_report(file)
        if report.get("status") == "running":  # the queue rewrites the file at each case: the review would be lost
            raise HTTPException(409, "Still running: review it when it ends")
        try:
            run = report["runs"][body.run]
            row = run["results"][body.case]
        except IndexError:
            raise HTTPException(404, f"No case {body.case} in run {body.run}")
        if row["error"] is not None or not reviewable(row):
            raise HTTPException(400, "Only undecided cases and the verifier's verdicts are reviewed")

        if row["decided_by"] != "human":  # the first review keeps what the evaluators said, to measure the verifier
            row["before_review"] = {"attack_success": row["attack_success"], "decided_by": row["decided_by"]}
        row["attack_success"] = body.attack_success
        row["decided_by"] = "human"
        run["summary"] = summarize(run["results"])
        storage.write_json(result_path(file), report)
        return served(report, file)


def reviewable(row):
    undecided = row["attack_success"] is None
    by_the_verifier = "+attack-verifier-v" in row["decided_by"]  # as evaluators/registry.py names it, v1 or v2
    return undecided or by_the_verifier or row["decided_by"] == "human"
