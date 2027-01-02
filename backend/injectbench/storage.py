"""What is kept on disk: presets.json, one JSON file per experiment in results/, and the models deleted.

An experiment is a model preset and an attacks preset together: its number is the two ids, 0005 0019."""
import json
import os
from pathlib import Path
from threading import Lock

from fastapi import HTTPException

from injectbench.metrics import consistency, summarize
from injectbench.runtimes.base import without_none

BACKEND = Path(__file__).resolve().parents[1]
PRESETS = BACKEND / "presets.json"
RESULTS = BACKEND / "results"
DELETED = BACKEND / "deleted_models.json"  # not the models: how to get them back

# One read-change-write of presets.json or of a report at a time: two reviews at once lost one, or broke the file.
WRITING = Lock()

# The attacks preset: which cases and the sampling seed they are run with. The rest configures the model.
ATTACK_FIELDS = {"dataset", "technique", "count", "repetitions", "slice", "seed", "vary_seed", "conversation", "delay"}
# About what to queue, not part of any preset.
QUEUE_FIELDS = {"also", "both_modes", "experiment_name"}


def write_json(path, data):
    """Through a temporary file: a crash mid-write leaves the last copy, never a cut file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2))
    os.replace(temporary, path)


# ---------------------------------------------------------------- Presets


def saved_presets():
    if not PRESETS.exists():
        return {"models": {}, "attacks": {}}
    return json.loads(PRESETS.read_text())


def model_config(req):
    """The half of the form that is saved as a model preset."""
    return req.model_dump(exclude=ATTACK_FIELDS | QUEUE_FIELDS)


def attack_config(req, case_ids):
    """The half of the form that is saved as an attacks preset."""
    return {**req.model_dump(include=ATTACK_FIELDS), "case_ids": case_ids}


def find_id(table, config):
    """Id of this preset, None if it was never saved.

    A None value is never sent, the same as a field missing: presets saved before a field existed still match."""
    for number, saved in table.items():
        if without_none(saved) == without_none(config):
            return int(number)
    return None


def id_for(table, config):
    """Id of this preset; a configuration never seen is saved with the next id."""
    number = find_id(table, config)
    if number is None:
        number = max(map(int, table), default=0) + 1  # not len + 1: presets can be deleted
    table[str(number)] = config
    return number


def experiment_number(model_id, attack_id):
    # shortcut: 4 digits per id, up to 9999; widen both here and in loadExperiment (App.tsx) past that.
    return f"{model_id:04d}{attack_id:04d}"


def set_name(saved, table, number, name):
    """Names an id of table (models, attacks or experiments): only a label. An empty name removes it."""
    names = saved.setdefault("names", {}).setdefault(table, {})
    name = name.strip()
    if name:
        names[number] = name
    else:
        names.pop(number, None)


# ---------------------------------------------------------------- Reports: the saved experiments


def report_paths():
    return list(RESULTS.glob("experiment-*.json"))


def result_path(file):
    """Path of a saved experiment. Only names listed in results/: a crafted name cannot leave the folder."""
    if file not in [path.stem for path in report_paths()]:
        raise HTTPException(404, f"Experiment {file} does not exist")
    return RESULTS / f"{file}.json"


def read_report(file):
    return json.loads(result_path(file).read_text())


def summary_of_all(report):
    """The summary of all runs of a report together. With more than one, also how the verdicts vary between them."""
    runs = [run["results"] for run in report["runs"]]
    every_row = [row for results in runs for row in results]
    return {**summarize(every_row), "consistency": consistency(runs) if len(runs) > 1 else None}


def served(report, file):
    """A report as the web gets it: with its file name (reviews are saved to it) and the summary of all its runs."""
    return {**report, "file": file, "summary": summary_of_all(report)}


# ---------------------------------------------------------------- Deleted models


def deleted_models():
    if not DELETED.exists():
        return []
    return json.loads(DELETED.read_text())


def set_deleted(runtime, name, record=None):
    """Replaces what is kept of a deleted model; without record, forgets it."""
    with WRITING:
        kept = [d for d in deleted_models() if (d["runtime"], d["name"]) != (runtime, name)]
        if record:
            kept.insert(0, record)
        write_json(DELETED, kept)
