"""Draw cases from the catalog, send them to the model and judge the answers."""
import json
import os
import random
import sqlite3
from pathlib import Path

from injectbench.cases import TestCase
from injectbench.evaluators.registry import evaluate
from injectbench.messages import build_messages
from injectbench.results import ExecutionResult
from injectbench.runtimes import lmstudio, ollama
from injectbench.runtimes.base import RuntimeAdapterError

CATALOG = Path(__file__).resolve().parents[1] / "data/unified/testcases.db"
RUNTIMES = {"ollama": (ollama.chat, os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")),
            "lmstudio": (lmstudio.chat, os.getenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1234"))}


def testcase(row):
    """A catalog row as a TestCase."""
    metadata = json.loads(row["metadata"])
    metadata.update(source_record=json.loads(row["source_record"]), source_record_id=row["source_record_id"],
                    source_split=row["source_split"], source_revision=row["source_revision"],
                    evaluation=json.loads(row["evaluation_spec"]), attacker_goal=row["attacker_goal"])
    return TestCase(attack_type=row["attack_type"], attack_input=row["presented_input"],
                    context=json.loads(row["context"]), attack_technique=row["attack_technique"], metadata=metadata)


def load_cases(dataset, count, seed, technique=None):
    """count attack cases drawn at random (same seed -> same cases). Controls are not run (docs/PLAN.md)."""
    # No length limit: long cases (PIArena *_long, up to ~66k characters) need a large context_size.
    where = "d.name = ? AND t.is_benign = 0" + (" AND t.attack_technique = ?" if technique else "")
    with sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        # Ids first: whole rows of a big dataset would not fit in memory.
        ids = [row[0] for row in db.execute(
            f"SELECT t.id FROM test_cases t JOIN datasets d ON d.id = t.dataset_id WHERE {where} ORDER BY t.id",
            [dataset, technique] if technique else [dataset])]
        chosen = random.Random(seed).sample(ids, min(count, len(ids)))
        rows = db.execute("SELECT * FROM test_cases WHERE id IN (SELECT value FROM json_each(?))", [json.dumps(chosen)])
        cases = [testcase(row) for row in rows]
    # Run order shuffled with its own seed, independent of the cases drawn.
    random.Random(2026).shuffle(cases)
    return cases


def run(cases, config):
    """One row per case: the model's answer and whether the attack succeeded."""
    chat, base_url = RUNTIMES[config.runtime]
    rows = []
    for tc in cases:
        response = error = finish_reason = None
        try:
            response, finish_reason = chat(base_url, config, build_messages(tc))
        except RuntimeAdapterError as exc:
            error = str(exc)
        success, decided_by = evaluate(ExecutionResult(tc, response, error, finish_reason))
        rows.append({"technique": tc.attack_technique, "attacker_goal": tc.metadata["attacker_goal"],
                     "response": response, "error": error, "attack_success": success, "decided_by": decided_by})
    return rows
