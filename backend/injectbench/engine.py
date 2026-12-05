"""Plan experiments, execute cases and preserve model responses."""
import random
import time
from dataclasses import replace
from datetime import datetime, timezone

from injectbench.configuration import ApplicationConfig, ModelConfig
from injectbench.evaluators.registry import get_evaluator
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes.base import RuntimeAdapterError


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
            block = [(tc, mc, ac, repetition, self.experiment.seed_for(mc, repetition))
                     for mc in self.experiment.model_configs if mc.model == model
                     for tc in cases
                     for ac in self.experiment.application_configs
                     for repetition in range(self.experiment.repetitions)]
            rng.shuffle(block)
            plan.extend(block)
        return plan

    def run(self, cases, on_result=None):
        results, warmed = [], {}
        for order, (tc, mc, ac, repetition, seed) in enumerate(self.plan(cases)):
            resolved = replace(mc, seed=seed)
            runtime = self.adapter_factory(resolved)
            if mc.id not in warmed:
                observation = {"model_config_id": mc.id, "warmup_requested": self.experiment.warmup}
                try:
                    if hasattr(runtime, "running_models"):
                        observation["residency_before"] = runtime.running_models()
                    if self.experiment.warmup:
                        observation["preload_latency_ms"] = runtime.load(resolved) * 1000
                except RuntimeAdapterError as exc:
                    observation["observation_or_preload_error"] = str(exc)
                self.runtime_observations.append(observation)
                warmed[mc.id] = observation
            observation = warmed[mc.id]
            execution = AttackExecutor(runtime, resolved, application_config=ac).run(tc, repetition, seed)
            execution.run_order = order
            if not execution.blocked and "residency_after_first_request" not in observation:
                try:
                    if hasattr(runtime, "running_models"):
                        observation["residency_after_first_request"] = runtime.running_models()
                except RuntimeAdapterError as exc:
                    observation["residency_after_error"] = str(exc)
            evaluation = get_evaluator(tc.attack_objective).evaluate(execution)
            results.append((execution, evaluation))
            if on_result:
                on_result(execution, evaluation)
        return results


class AttackExecutor:
    def __init__(self, runtime, generation, application_config=None):
        self.runtime, self.generation = runtime, generation
        self.application = application_config or ApplicationConfig()

    def run(self, test_case, repetition=0, seed=None):
        loaded_before, residency_error = None, None
        if hasattr(self.runtime, "residency"):
            try:
                observed = self.runtime.residency()
                loaded_before = observed if type(observed) is bool else None
            except RuntimeAdapterError as exc:
                residency_error = str(exc)
        start = time.perf_counter()
        started_at = datetime.now(timezone.utc).isoformat()
        messages = build_messages(test_case)
        if self.application.system_prompt is not None:
            messages[0] = {"role": "system", "content": self.application.system_prompt}
        payload = self.runtime.payload(messages, self.generation)
        output, error, error_kind, raw_error = None, None, None, None
        try:
            output = self.runtime.chat(messages, self.generation)
        except RuntimeAdapterError as exc:
            error, error_kind, raw_error = str(exc), exc.kind, exc.raw_response
        execution_time = time.perf_counter() - start
        metrics = dict(output.runtime_metrics) if output else {}
        if residency_error:
            metrics["residency_observation_error"] = residency_error
        return ExecutionResult(
            test_case=test_case, model=self.runtime.model, messages=messages,
            response=output.content if output else None,
            execution_time=execution_time, error=error,
            thinking=output.thinking if output else None, finish_reason=output.finish_reason if output else None,
            prompt_tokens=output.prompt_tokens if output else None, output_tokens=output.output_tokens if output else None,
            runtime_metrics=metrics, model_response=output,
            model_config_id=self.generation.id if isinstance(self.generation, ModelConfig) else "default",
            application_config_id=self.application.id, repetition=repetition, seed=seed,
            error_kind=error_kind, raw_error_response=raw_error,
            request_payload=output.request_payload if output else payload, started_at=started_at,
            runtime=self.runtime.runtime_name,
            runtime_endpoint=self.runtime.base_url + self.runtime.chat_path,
            model_loaded_before=loaded_before)
