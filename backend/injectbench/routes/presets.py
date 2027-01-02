"""The saved presets: the two halves of the form, and the names of presets and experiments."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from injectbench import storage
from injectbench.catalog import load_cases
from injectbench.form import AttackRequest
from injectbench.jobs import ACTIVE, JOBS
from injectbench.messages import marked_messages
from injectbench.preparation import draw_cases
from injectbench.storage import WRITING, attack_config, id_for, model_config, saved_presets, set_name

router = APIRouter()


class Name(BaseModel):
    name: str


@router.get("/api/presets")
def presets():
    return saved_presets()


@router.post("/api/presets/{table}")
def save_preset(table: Literal["models", "attacks"], req: AttackRequest, name: str = ""):
    """Saves one card of the form as a preset named name (empty: no name), without running it.

    A saved id never changes its configuration (experiments refer to it): the same configuration keeps its id
    and only takes the name, a changed one becomes a new preset."""
    with WRITING:
        saved = saved_presets()
        config = model_config(req) if table == "models" else attack_config(req, draw_cases(req, saved))
        # draw_cases sets the slice and the seed in req: attack_config has to read them after it.
        number = str(id_for(saved[table], config))
        set_name(saved, table, number, name)
        storage.write_json(storage.PRESETS, saved)
        return {"id": number, "presets": saved}


@router.put("/api/experiments/{number}/name")
def name_experiment(number: str, body: Name):
    """Names an experiment: its two presets together, so every time it is run. Experiments are not stored apart:
    one exists if both of its presets do."""
    with WRITING:
        saved = saved_presets()
        model_id, attack_id = number[:4].lstrip("0"), number[4:].lstrip("0")
        if len(number) != 8 or not number.isdigit() or model_id not in saved["models"] or attack_id not in saved["attacks"]:
            raise HTTPException(404, f"Experiment {number} does not exist")
        set_name(saved, "experiments", number, body.name)
        storage.write_json(storage.PRESETS, saved)
        return saved


@router.put("/api/presets/attacks/{number}/name")
def name_attacks(number: str, body: Name):
    """Names an attacks preset, from the Attacks tab: only a label, as in save_preset."""
    with WRITING:
        saved = saved_presets()
        attacks_preset(saved, number)
        set_name(saved, "attacks", number, body.name)
        storage.write_json(storage.PRESETS, saved)
        return saved


def attacks_preset(saved, number):
    if number not in saved["attacks"]:
        raise HTTPException(404, f"Attacks preset {number} does not exist")
    return saved["attacks"][number]


@router.delete("/api/presets/attacks/{number}")
def delete_attacks(number: str):
    """Deletes an attacks preset no experiment uses, saved or in the queue: a report keeps its preset's id."""
    with WRITING:
        saved = saved_presets()
        attacks_preset(saved, number)
        used = [json.loads(path.read_text()).get("attack_id") for path in storage.report_paths()]
        used += [job["attack_id"] for job in JOBS if job["status"] in ACTIVE]
        if int(number) in used:
            raise HTTPException(409, f"Attacks preset {number} is used by an experiment: delete its runs first")

        del saved["attacks"][number]
        set_name(saved, "attacks", number, "")
        # The names of its experiments too: a new preset may take its id again (id_for).
        for experiment in list(saved["names"].get("experiments", {})):
            if int(experiment[4:]) == int(number):
                set_name(saved, "experiments", experiment, "")
        storage.write_json(storage.PRESETS, saved)
        return saved


@router.get("/api/attacks/{number}")
def attack_cases(number: str):
    """The cases of an attacks preset, in the order Run sends them (load_cases), with what tells them apart."""
    attacks = attacks_preset(saved_presets(), number)
    return [{"case_id": case.metadata["case_id"],
             "dataset": case.metadata["dataset"],
             "technique": case.attack_technique,
             "attacker_goal": case.metadata["attacker_goal"]} for case in load_cases(attacks["case_ids"])]


@router.get("/api/cases/{case_id:path}")
def case(case_id: str):
    """The messages a case sends to the model, with the attacker's text marked."""
    cases = load_cases([case_id])
    if not cases:
        raise HTTPException(404, f"Case {case_id} does not exist")
    return marked_messages(cases[0])
