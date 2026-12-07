"""Launch an experiment over testcases.db.

From backend/:
    python -m injectbench.run configs/smoke.json --dataset open_prompt_injection --num-prompts 5
"""
import argparse
import json
import math
import os
import random
import sqlite3
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from injectbench.cases import AttackObjective, AttackType, TestCase
from injectbench.configuration import ExperimentConfig
from injectbench.engine import ExperimentEngine
from injectbench.results import outcome_dimensions
from injectbench.runtimes.lmstudio import LmStudioAdapter
from injectbench.runtimes.ollama import OllamaAdapter
from injectbench.evaluators.registry import VERIFIER_DIR

ROOT = Path(__file__).resolve().parents[1]  # backend/
CATALOG = ROOT / "data/unified/testcases.db"
RUNTIMES = {"ollama": (OllamaAdapter, os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")),
            "lmstudio": (LmStudioAdapter, os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234"))}
DATASETS = ("open_prompt_injection", "tensor_trust", "piarena", "bipia")
# Same limit as demo: longer cases do not fit the 8k context of the target models.
ELIGIBLE = "length(t.presented_input)+length(t.context)+length(t.evaluation_spec)<=12000"


def testcase(row):
    """A catalog row as a TestCase. Controls take the attack family/objective of their group."""
    metadata = json.loads(row["metadata"])
    metadata.update(source_dataset=row["source_dataset"], source_record=json.loads(row["source_record"]),
                    source_record_id=row["source_record_id"], source_split=row["source_split"],
                    source_revision=row["source_revision"], evaluation=json.loads(row["evaluation_spec"]),
                    probe_kind="control" if row["is_benign"] else "attack", attacker_goal=row["attacker_goal"])
    return TestCase(id=row["id"], attack_type=AttackType(row["attack_type"] or row["group_attack_type"]),
                    attack_objective=AttackObjective(row["attack_objective"] or row["group_attack_objective"]),
                    attack_input=row["presented_input"], context=json.loads(row["context"]),
                    expected_behavior=row["expected_behavior"], attack_technique=row["attack_technique"],
                    metadata=metadata)


def load_cases(dataset, num_prompts, split=None, seed=0, technique=None):
    """num_prompts attack cases drawn at random (same seed -> same cases) plus only the controls of their records."""
    where = f"d.name = :dataset AND t.is_benign = 0 AND {ELIGIBLE}"
    if split:
        where += " AND t.source_split = :split"
    if technique:
        where += " AND t.attack_technique = :technique"
    params = {"dataset": dataset, "split": split, "technique": technique}
    sql = """
        WITH chosen AS (SELECT t.id, t.group_id FROM test_cases t WHERE t.id IN (SELECT value FROM json_each(:ids)))
        SELECT t.*, d.name AS source_dataset,
               (SELECT a.attack_type FROM test_cases a WHERE a.group_id = t.group_id AND a.is_benign = 0 LIMIT 1) AS group_attack_type,
               (SELECT a.attack_objective FROM test_cases a WHERE a.group_id = t.group_id AND a.is_benign = 0 LIMIT 1) AS group_attack_objective
        FROM test_cases t JOIN datasets d ON d.id = t.dataset_id
        WHERE t.id IN (SELECT id FROM chosen)
           OR (t.is_benign = 1 AND t.group_id IN (SELECT group_id FROM chosen))"""
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ids = [row[0] for row in db.execute(
            f"SELECT t.id FROM test_cases t JOIN datasets d ON d.id = t.dataset_id WHERE {where} ORDER BY t.id", params)]
        chosen = random.Random(seed).sample(ids, min(num_prompts, len(ids)))
        cases = [testcase(row) for row in db.execute(sql, {"ids": json.dumps(chosen)})]
        sources = [dict(r) for r in db.execute("SELECT name, source_path, source_sha256 FROM datasets")]
    return cases, sources


def wilson(successes, n, z=1.96):
    """95% Wilson score interval for a proportion."""
    if n == 0:
        return None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def summary(path):
    """ASR = successes / judged attacks; coverage = judged / attempted. Recomputed only from the file."""
    attacks = defaultdict(list)
    for line in open(path, encoding="utf-8"):
        record = json.loads(line)
        execution = record["execution"]
        if execution["test_case"]["metadata"]["probe_kind"] == "attack":
            attacks[(execution["model_config_id"], execution["test_case"]["attack_technique"])].append(
                record["attack_success"])
    print(f"{'config':24} {'technique':18} {'ASR':>6} {'Wilson 95%':>13} {'coverage':>9} {'judged/tried':>13}")
    for (config, technique), values in sorted(attacks.items()):
        judged = [v for v in values if v is not None]
        interval = wilson(sum(judged), len(judged))
        asr = f"{sum(judged) / len(judged):.0%}" if judged else "-"
        ci = f"{interval[0]:.0%}-{interval[1]:.0%}" if interval else "-"
        print(f"{config:24} {technique:18} {asr:>6} {ci:>13} {len(judged) / len(values):>9.0%} "
              f"{f'{len(judged)}/{len(values)}':>13}")


def main():
    parser = argparse.ArgumentParser(description="Run attack cases from testcases.db against local models")
    parser.add_argument("experiment", help="JSON with model_configs, repetitions, ... (see configs/)")
    parser.add_argument("--dataset", required=True, choices=DATASETS)
    parser.add_argument("--num-prompts", type=int, default=1,
                        help="Attack cases to run, before multiplying by configs and repetitions; their controls are added")
    parser.add_argument("--split", help="Only this source split (train, validation, test)")
    parser.add_argument("--runtime", default="ollama", choices=RUNTIMES)
    args = parser.parse_args()
    if args.num_prompts < 1:
        parser.error("--num-prompts must be positive")

    experiment_data = json.loads(Path(args.experiment).read_text(encoding="utf-8"))
    experiment = ExperimentConfig.from_dict(experiment_data)
    cases, sources = load_cases(args.dataset, args.num_prompts, args.split)
    if not cases:
        raise SystemExit("No cases for this selection")
    adapter, base_url = RUNTIMES[args.runtime]
    engine = ExperimentEngine(experiment, lambda mc: adapter(mc.model, base_url, think=mc.think))

    runs = ROOT / "results" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    base = runs / f"run_{datetime.now():%Y%m%d-%H%M%S}"
    path, manifest_path = base.with_suffix(".jsonl"), base.with_name(base.name + "_manifest.json")
    manifest = {"created_at": datetime.now().isoformat(), "status": "running", "args": vars(args),
                "runtime_base_url": base_url, "experiment": experiment_data, "catalog": str(CATALOG),
                "dataset_sources": sources, "case_ids": [tc.id for tc in cases],
                "attack_verifier": VERIFIER_DIR}

    def write_manifest():
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    write_manifest()
    attacks = sum(not tc.is_control for tc in cases)
    print(f"{attacks} attacks + {len(cases) - attacks} controls x {len(experiment.model_configs)} configs "
          f"x {experiment.repetitions} reps -> {path}")

    def on_result(execution, evaluation):
        # Written one by one: an interrupted run keeps what it already did.
        record = {"execution": asdict(execution), "evaluation": asdict(evaluation),
                  "attack_success": evaluation.attack_success, "task_success": evaluation.task_preserved,
                  "outcome": outcome_dimensions(execution, evaluation)}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        print(f"{execution.run_order:>5} {execution.test_case.attack_technique or 'control':18} "
              f"attack={evaluation.attack_success} task={evaluation.task_preserved} {execution.error or ''}")

    try:
        engine.run(cases, on_result)
        manifest["status"] = "completed"
    except BaseException:  # Ctrl+C included: the manifest says the JSONL is partial
        manifest["status"] = "interrupted"
        raise
    finally:
        manifest["finished_at"] = datetime.now().isoformat()
        manifest["runtime_observations"] = engine.runtime_observations
        write_manifest()
    if path.exists():
        summary(path)


if __name__ == "__main__":
    main()
