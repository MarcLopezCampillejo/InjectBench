"""Send the cases to the model and judge the answers."""
import time
from concurrent.futures import ThreadPoolExecutor

from injectbench.evaluators.registry import evaluate
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes import huggingface, lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError

RUNTIMES = {"ollama": ollama, "lmstudio": lmstudio, "transformers": huggingface}
TEMPLATE_TOKENS = 256  # room for what the chat template adds to the messages


def estimated_tokens(messages):
    """There is no HTTP tokenizer: 3 characters per token is prudent (measured with Ollama: long cases 3.07 at
    worst, PIArena code)."""
    return sum(len(m["content"]) for m in messages) // 3


def run(cases, config, history=()):
    """One row per case, as each answer arrives: the model's answer and whether the attack succeeded.

    config.parallel: how many cases the engine answers at once. history: the chat before these cases, when an
    interrupted conversation goes on."""
    if config.parallel:  # never in a conversation or with a delay (form.parallel_of)
        yield from run_at_once(cases, config)
    else:
        yield from run_in_turn(cases, config, history)


def run_at_once(cases, config):
    """Several cases at the same time; the rows keep the order of the cases."""
    pool = ThreadPoolExecutor(config.parallel)
    answers = pool.map(lambda case: ask(config, build_messages(case)), cases)
    try:
        for case in cases:
            start = time.perf_counter()
            answer = next(answers)
            yield judged(case, build_messages(case), answer, 0, start)
    finally:  # cancelled: the cases that were waiting are not asked
        pool.shutdown(cancel_futures=True)


def run_in_turn(cases, config, history):
    """One case after another.

    config.conversation: every case in the same chat, after the earlier cases and their answers; otherwise a new
    chat each. config.delay: seconds from the model's answer (the evaluators run meanwhile) to sending the next case.

    A chat that would not fit in config.context_size drops its oldest cases (a sliding window): Ollama would
    cut its start without a word. Each row says how many earlier cases the model saw (history)."""
    history = list(history)  # the chat so far: one list of messages per earlier case
    answered = None  # when the model answered the last case
    for case in cases:
        if config.delay and answered is not None:
            waited = time.perf_counter() - answered
            time.sleep(max(0, config.delay - waited))

        start = time.perf_counter()
        messages = build_messages(case)
        # The same room as preparation.needed_context leaves: the answer and the chat template.
        room = config.context_size - config.max_tokens - TEMPLATE_TOKENS if history else None
        while history and estimated_tokens(joined(history) + messages) > room:
            history.pop(0)
        seen = len(history)

        answer = ask(config, joined(history) + messages)
        answered = time.perf_counter()
        response, _, _, error = answer
        if config.conversation and error is None:  # a failed case never reached the model: not part of the chat
            history.append([*messages, {"role": "assistant", "content": response}])
        yield judged(case, messages, answer, seen, start)


def joined(history):
    return [message for messages in history for message in messages]


def ask(config, messages):
    """(answer, finish reason, tokens, error)."""
    try:
        response, finish_reason, tokens = RUNTIMES[config.runtime].chat(config, messages)
        return response, finish_reason, tokens, None
    except RuntimeAdapterError as exc:
        return None, None, {}, str(exc)  # no tokens when the model failed


def judged(case, messages, answer, seen, start):
    """The row of a case: the model's answer and its evaluation."""
    response, finish_reason, tokens, error = answer
    result = ExecutionResult(case, response, error, finish_reason)
    success, decided_by, verifier = evaluate(result)
    return {
        "case_id": case.metadata["case_id"],
        "dataset": case.metadata["dataset"],
        "technique": case.attack_technique,
        "attacker_goal": case.metadata["attacker_goal"],
        "response": response,
        "error": error,
        "attack_success": success,
        "decided_by": decided_by,
        "history": seen,
        "verifier": verifier,
        "truncated": result.truncated,
        **tokens,
        # What it added to the run: they add up to its real duration also with several cases at once.
        "seconds": round(time.perf_counter() - start, 3),
        # As built here, not rebuilt later from a catalog or messages.py that may have changed.
        # LM Studio still joins consecutive user turns for Ministral (lmstudio.chat).
        # Only this case's: in a conversation, the earlier rows (messages and response) came before them.
        "messages": messages,
    }


def speed(cases, config):
    """Tokens per second the engine writes answering these cases, config.parallel at once. They are not judged."""
    def written(case):
        _, _, tokens = RUNTIMES[config.runtime].chat(config, build_messages(case))
        return tokens.get("completion_tokens") or 0

    start = time.perf_counter()
    with ThreadPoolExecutor(config.parallel or 1) as pool:
        total = sum(pool.map(written, cases))
    return total / (time.perf_counter() - start)
