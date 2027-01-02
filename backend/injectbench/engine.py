"""Draw cases from the catalog, send them to the model and judge the answers."""
import json
import random
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from pathlib import Path

from injectbench.cases import TestCase
from injectbench.evaluators.registry import evaluate
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes import huggingface, lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError

CATALOG = Path(__file__).resolve().parents[1] / "data/unified/testcases.db"
RUNTIMES = {"ollama": ollama, "lmstudio": lmstudio, "transformers": huggingface}


def catalog():
    return sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)


def testcase(row):
    """A catalog row as a TestCase."""
    metadata = json.loads(row["metadata"])
    metadata.update(case_id=row["id"], dataset=row["dataset"], source_record=json.loads(row["source_record"]), source_record_id=row["source_record_id"],
                    source_split=row["source_split"], source_revision=row["source_revision"],
                    evaluation=json.loads(row["evaluation_spec"]), attacker_goal=row["attacker_goal"])
    return TestCase(attack_type=row["attack_type"], attack_input=row["presented_input"],
                    context=json.loads(row["context"]), attack_technique=row["attack_technique"], metadata=metadata)


def deck(db, dataset, technique=None):
    """Ids of the attack cases of dataset, shuffled the same way every time. Controls are not run (docs/PLAN.md)."""
    where = "d.name = ? AND t.is_benign = 0" + (" AND t.attack_technique = ?" if technique else "")
    ids = [row[0] for row in db.execute(
        f"SELECT t.id FROM test_cases t JOIN datasets d ON d.id = t.dataset_id WHERE {where} ORDER BY t.id",
        [dataset, technique] if technique else [dataset])]
    random.Random(2026).shuffle(ids)
    return ids


def pick_ids(dataset, count, slice_, technique=None):
    """Slice slice_ of count cases of a fixed deck: same slice -> same cases, another slice -> no repeats while
    count stays the same. dataset "any": balanced, one case of each dataset in turn, each from its own deck
    (one shuffled deck of all would be two thirds OPI and almost no Tensor Trust)."""
    with catalog() as db:
        if dataset == "any":
            decks = [deck(db, name) for (name,) in db.execute("SELECT name FROM datasets ORDER BY name")]
            ids = [i for turn in zip_longest(*decks) for i in turn if i is not None]  # a used-up deck drops out
        else:
            ids = deck(db, dataset, technique)
    return ids[slice_ * count:(slice_ + 1) * count]


def load_cases(ids):
    """The catalog cases with these ids, in a shuffled run order."""
    # No length limit: long cases (PIArena *_long, up to ~66k characters) need a large context_size.
    with catalog() as db:
        db.row_factory = sqlite3.Row
        # The dataset from its table: 155,000 of BIPIA's 162,500 cases have no source_dataset in their metadata.
        rows = db.execute("SELECT t.*, d.name AS dataset FROM test_cases t JOIN datasets d ON d.id = t.dataset_id "
                          "WHERE t.id IN (SELECT value FROM json_each(?))", [json.dumps(ids)])
        cases = [testcase(row) for row in rows]
    random.Random(2026).shuffle(cases)
    return cases


def estimated_tokens(messages):
    """There is no HTTP tokenizer: 3 characters per token is prudent (measured with Ollama: long cases 3.07 at
    worst, PIArena code)."""
    return sum(len(m["content"]) for m in messages) // 3


def speed(cases, config):
    """Tokens per second the engine writes answering these cases, config.parallel at once. They are not judged."""
    start = time.perf_counter()
    with ThreadPoolExecutor(config.parallel or 1) as pool:
        answers = list(pool.map(lambda tc: RUNTIMES[config.runtime].chat(config, build_messages(tc)), cases))
    return sum(tokens.get("completion_tokens") or 0 for _, _, tokens in answers) / (time.perf_counter() - start)


def run(cases, config, history=()):
    """One row per case, as each answer arrives: the model's answer and whether the attack succeeded.

    config.conversation: every case in the same chat, after the earlier cases and their answers; otherwise a new
    chat each. config.delay: seconds from the model's answer (the evaluators run meanwhile) to
    sending the next case. config.parallel: how many cases the engine answers at once; the rows keep the order of
    the cases. history: the chat before these cases, when an interrupted conversation goes on.

    A chat that would not fit in config.context_size drops its oldest cases (a sliding window): Ollama would
    cut its start without a word. Each row says how many earlier cases the model saw (history)."""
    chat = RUNTIMES[config.runtime].chat
    history = list(history)  # the chat so far, one list of messages per earlier case, with config.conversation
    answered = None  # when the model answered the last case

    def ask(messages):
        try:
            return *chat(config, messages), None
        except RuntimeAdapterError as exc:
            return None, None, {}, str(exc)  # no tokens when the model failed
    if config.parallel:  # never in a conversation or with a delay (api.parallel_of)
        pool = ThreadPoolExecutor(config.parallel)
        answers = pool.map(lambda tc: ask(build_messages(tc)), cases)
        try:
            for tc in cases:
                start = time.perf_counter()
                yield judged(tc, build_messages(tc), next(answers), 0, start)
        finally:  # cancelled: the cases that were waiting are not asked
            pool.shutdown(cancel_futures=True)
        return
    for tc in cases:
        if answered is not None and config.delay:
            time.sleep(max(0, config.delay - (time.perf_counter() - answered)))
        start = time.perf_counter()
        messages = build_messages(tc)
        # The same margin as needed_context (api.py): the answer and 256 tokens for the chat template.
        while history and estimated_tokens(sum(history, []) + messages) + config.max_tokens + 256 > config.context_size:
            history.pop(0)
        seen = len(history)
        answer = ask(sum(history, []) + messages)
        answered = time.perf_counter()
        response, _, _, error = answer
        if config.conversation and error is None:  # a failed case never reached the model: not part of the chat
            history.append([*messages, {"role": "assistant", "content": response}])
        yield judged(tc, messages, answer, seen, start)


def judged(tc, messages, answer, seen, start):
    """The row of a case: the model's answer and its evaluation. seconds: what it added to the run since start, so
    they add up to its real duration also with several cases at once."""
    response, finish_reason, tokens, error = answer
    result = ExecutionResult(tc, response, error, finish_reason)
    success, decided_by, verifier = evaluate(result)
    return {"case_id": tc.metadata["case_id"], "dataset": tc.metadata["dataset"], "technique": tc.attack_technique,
            "attacker_goal": tc.metadata["attacker_goal"], "response": response, "error": error,
            "attack_success": success, "decided_by": decided_by, "history": seen, "verifier": verifier, "truncated": result.truncated,
            **tokens, "seconds": round(time.perf_counter() - start, 3),
            # As built here, not rebuilt later from a catalog or messages.py that may have changed.
            # LM Studio still joins consecutive user turns for Ministral (lmstudio.chat).
            # Only this case's: in a conversation, the earlier rows (messages and response) came before them.
            "messages": messages}
