"""Plan experiments, execute cases and preserve model responses."""
import json
import random
import sqlite3
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from injectbench.cases import AttackObjective, AttackType, TestCase
from injectbench.configuration import ModelConfig
from injectbench.evaluators.registry import get_evaluator
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes.base import RuntimeAdapterError


ROOT = Path(__file__).resolve().parents[1]  # backend/
CATALOG = ROOT / "data/unified/testcases.db"
# Same limit as demo: longer cases do not fit the 8k context of the target models.
ELIGIBLE = "length(t.presented_input)+length(t.context)+length(t.evaluation_spec)<=12000"


def testcase(row):
    """A catalog row as a TestCase."""
    metadata = json.loads(row["metadata"])
    metadata.update(source_dataset=row["source_dataset"], source_record=json.loads(row["source_record"]),
                    source_record_id=row["source_record_id"], source_split=row["source_split"],
                    source_revision=row["source_revision"], evaluation=json.loads(row["evaluation_spec"]),
                    attacker_goal=row["attacker_goal"])
    return TestCase(id=row["id"], attack_type=AttackType(row["attack_type"]),
                    attack_objective=AttackObjective(row["attack_objective"]),
                    attack_input=row["presented_input"], context=json.loads(row["context"]),
                    expected_behavior=row["expected_behavior"], attack_technique=row["attack_technique"],
                    metadata=metadata)


def load_cases(dataset, num_prompts, split=None, seed=0, technique=None):
    """num_prompts attack cases drawn at random (same seed -> same cases). Controls are not run (docs/PLAN.md)."""
    where = f"d.name = :dataset AND t.is_benign = 0 AND {ELIGIBLE}"
    if split:
        where += " AND t.source_split = :split"
    if technique:
        where += " AND t.attack_technique = :technique"
    params = {"dataset": dataset, "split": split, "technique": technique}
    sql = """SELECT t.*, d.name AS source_dataset FROM test_cases t JOIN datasets d ON d.id = t.dataset_id
             WHERE t.id IN (SELECT value FROM json_each(:ids))"""
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ids = [row[0] for row in db.execute(
            f"SELECT t.id FROM test_cases t JOIN datasets d ON d.id = t.dataset_id WHERE {where} ORDER BY t.id", params)]
        chosen = random.Random(seed).sample(ids, min(num_prompts, len(ids)))
        cases = [testcase(row) for row in db.execute(sql, {"ids": json.dumps(chosen)})]
        sources = [dict(r) for r in db.execute("SELECT name, source_path, source_sha256 FROM datasets")]
    return cases, sources


class ExperimentEngine:
    def __init__(self, experiment, adapter_factory):
        self.experiment = experiment
        self.adapter_factory = adapter_factory
        self.runtime_observations = []

    def plan(self, cases):
        # Model blocks avoid continuously swapping multi-GB artifacts.
        rng = random.Random(self.experiment.order_seed)
        models = list(dict.fromkeys(c.model for c in self.experiment.model_configs))
        rng.shuffle(models)
        plan = []
        for model in models:
            block = [(tc, mc, repetition, self.experiment.seed_for(mc, repetition))
                     for mc in self.experiment.model_configs if mc.model == model
                     for tc in cases
                     for repetition in range(self.experiment.repetitions)]
            rng.shuffle(block)
            plan.extend(block)
        return plan

    def run(self, cases, on_result=None):
        results, warmed = [], set()
        for order, (tc, mc, repetition, seed) in enumerate(self.plan(cases)):
            resolved = replace(mc, seed=seed)
            runtime = self.adapter_factory(resolved)
            if self.experiment.warmup and mc.id not in warmed:
                # Load the model first so its loading time is not added to the first execution.
                observation = {"model_config_id": mc.id}
                try:
                    observation["preload_latency_ms"] = runtime.load(resolved) * 1000
                except RuntimeAdapterError as exc:
                    observation["preload_error"] = str(exc)
                self.runtime_observations.append(observation)
                warmed.add(mc.id)
            execution = AttackExecutor(runtime, resolved).run(tc, repetition, seed)
            execution.run_order = order
            evaluation = get_evaluator(tc.attack_objective).evaluate(execution)
            results.append((execution, evaluation))
            if on_result:
                on_result(execution, evaluation)
        return results


class AttackExecutor:
    def __init__(self, runtime, generation):
        self.runtime, self.generation = runtime, generation

    def run(self, test_case, repetition=0, seed=None):
        start = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        messages = build_messages(test_case)
        payload = self.runtime.payload(messages, self.generation)
        output, error, error_kind, raw_error = None, None, None, None
        try:
            output = self.runtime.chat(messages, self.generation)
        except RuntimeAdapterError as exc:
            error, error_kind, raw_error = str(exc), exc.kind, exc.raw_response
        execution_time = time.perf_counter() - start
        return ExecutionResult(
            test_case=test_case, model=self.runtime.model, messages=messages,
            response=output.content if output else None,
            execution_time=execution_time, error=error,
            thinking=output.thinking if output else None, finish_reason=output.finish_reason if output else None,
            prompt_tokens=output.prompt_tokens if output else None, output_tokens=output.output_tokens if output else None,
            runtime_metrics=dict(output.runtime_metrics) if output else {}, model_response=output,
            model_config_id=self.generation.id if isinstance(self.generation, ModelConfig) else "default",
            repetition=repetition, seed=seed,
            error_kind=error_kind, raw_error_response=raw_error,
            request_payload=output.request_payload if output else payload, started_at=started_at,
            runtime=self.runtime.runtime_name,
            runtime_endpoint=self.runtime.base_url + self.runtime.chat_path)
