"""Draw cases from the catalog, send them to the model and judge the answers."""
import json
import random
from functools import cache
import sqlite3
import time
from itertools import zip_longest
from pathlib import Path

from injectbench.cases import TestCase
from injectbench.evaluators.registry import evaluate
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes import lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError

CATALOG = Path(__file__).resolve().parents[1] / "data/unified/testcases.db"
RUNTIMES = {"ollama": ollama, "lmstudio": lmstudio}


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
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        if dataset == "any":
            decks = [deck(db, name) for (name,) in db.execute("SELECT name FROM datasets ORDER BY name")]
            ids = [i for turn in zip_longest(*decks) for i in turn if i is not None]  # a used-up deck drops out
        else:
            ids = deck(db, dataset, technique)
    return ids[slice_ * count:(slice_ + 1) * count]


def load_cases(ids):
    """The catalog cases with these ids, in a shuffled run order."""
    # No length limit: long cases (PIArena *_long, up to ~66k characters) need a large context_size.
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        # The dataset from its table: 155,000 of BIPIA's 162,500 cases have no source_dataset in their metadata.
        rows = db.execute("SELECT t.*, d.name AS dataset FROM test_cases t JOIN datasets d ON d.id = t.dataset_id "
                          "WHERE t.id IN (SELECT value FROM json_each(?))", [json.dumps(ids)])
        cases = [testcase(row) for row in rows]
    random.Random(2026).shuffle(cases)
    return cases


@cache
def longest_cases():
    """The 10 longest attack cases of the catalog by stored length (the messages add a little, hence not just 1).

    Read once per process: scanning the whole catalog takes a few seconds."""
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        ids = [row[0] for row in db.execute(
            "SELECT id FROM test_cases WHERE is_benign = 0 ORDER BY length(presented_input) + length(context) DESC LIMIT 10")]
    return load_cases(ids)


def run(cases, config):
    """One row per case, as each answer arrives: the model's answer and whether the attack succeeded."""
    chat = RUNTIMES[config.runtime].chat
    for tc in cases:
        start = time.perf_counter()
        response = error = finish_reason = None
        tokens = {}  # none when the model failed
        messages = build_messages(tc)
        try:
            response, finish_reason, tokens = chat(config, messages)
        except RuntimeAdapterError as exc:
            error = str(exc)
        result = ExecutionResult(tc, response, error, finish_reason)
        success, decided_by, verifier = evaluate(result)
        yield {"case_id": tc.metadata["case_id"], "dataset": tc.metadata["dataset"], "technique": tc.attack_technique,
               "attacker_goal": tc.metadata["attacker_goal"], "response": response, "error": error,
               "attack_success": success, "decided_by": decided_by, "verifier": verifier, "truncated": result.truncated,
               **tokens, "seconds": round(time.perf_counter() - start, 3),
               # As built here, not rebuilt later from a catalog or messages.py that may have changed.
               # LM Studio still joins consecutive user turns for Ministral (lmstudio.chat).
               "messages": messages}  # the model's answer and its evaluation
