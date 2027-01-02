"""What an experiment needs before its first case: which cases, how much context, and the model loaded."""
import random
from contextlib import suppress
from threading import Lock

from fastapi import HTTPException

from injectbench.catalog import load_cases, pick_ids
from injectbench.engine import RUNTIMES, TEMPLATE_TOKENS, estimated_tokens
from injectbench.messages import build_messages
from injectbench.runtimes.base import RuntimeAdapterError

# One load at a time: a warm-up and a run must not unload each other's model halfway, nor load it twice.
LOADING = Lock()


def technique_of(req):
    return None if req.technique == "any" else req.technique


def choose_cases(req, saved):
    """Ids of the cases Run uses: the slice of the form, or the next unused one of this deck (set in req.slice)."""
    if req.slice is None:
        used = [a["slice"] for a in saved["attacks"].values()
                if (a["dataset"], a["technique"], a["count"]) == (req.dataset, req.technique, req.count)]
        req.slice = max(used, default=-1) + 1
    case_ids = pick_ids(req.dataset, req.count, req.slice, technique_of(req))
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


def needed_context(cases, max_tokens, conversation=False):
    """Context for the longest of these cases; with conversation, for all of them and their answers in one chat.

    Rounded up to a multiple of 1024. If it still fell short, Ollama would cut the start of the prompt without a word
    (checked with 0.40.7: no error)."""
    tokens = [estimated_tokens(build_messages(case)) + max_tokens for case in cases]
    needed = sum(tokens) if conversation else max(tokens, default=max_tokens)
    blocks = (needed + TEMPLATE_TOKENS + 1023) // 1024
    return blocks * 1024


def context_for(req, case_ids):
    """The form's context or, if empty, what these cases need: no more, so the model fits in a small GPU.

    Changing the cases may reload the model (Ollama reloads on any change of num_ctx); rounding to 1024 tokens spares
    most. Less than the longest case needs is refused: Ollama would cut its start silently."""
    cases = load_cases(case_ids)
    needed = needed_context(cases, req.max_tokens)
    if req.context_size and req.context_size < needed:
        raise HTTPException(400, f"Context size {req.context_size} is below the {needed} tokens the longest case needs: "
                                 "Ollama would silently cut its start. Raise it or leave it empty (auto)")
    if not req.conversation:
        return req.context_size or needed

    # All the cases together, up to the model's maximum: engine.run_in_turn drops the oldest ones past it.
    context = req.context_size or needed_context(cases, req.max_tokens, conversation=True)
    with suppress(RuntimeAdapterError):  # an engine that is down: the run's error says so
        longest = RUNTIMES[req.runtime].max_context(req.model)
        if longest:
            context = min(context, longest)
    return context


def unload_others(keep):
    """Unloads every model but keep (None: all) from every engine. One that is down has nothing to unload."""
    for engine in RUNTIMES.values():
        with suppress(RuntimeAdapterError):
            engine.unload_others(keep)


def load_model(req, context):
    """Loads the model alone on the GPU: on 4 GB a second model left loaded pushes it to the CPU. Returns the
    share of the model on the GPU, None if the engine does not say (LM Studio has no on_gpu).

    If the chosen engine is down, RuntimeAdapterError says why."""
    engine = RUNTIMES[req.runtime]
    with LOADING:
        unload_others(req.model)
        engine.load(req, context)
        if hasattr(engine, "on_gpu"):
            return engine.on_gpu(req.model)
        return None
