"""Plan experiments, execute cases and preserve model responses."""
import random
import time
from dataclasses import replace
from datetime import datetime, timezone
import json
import sqlite3
from pathlib import Path




from injectbench.configuration import ModelConfig
from injectbench.evaluators.registry import get_evaluator
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes.base import RuntimeAdapterError
from injectbench.cases import AttackObjective, AttackType, TestCase

ROOT = Path(__file__).resolve().parents[1]  # backend/
CATALOG = ROOT / "data/unified/testcases.db"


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
