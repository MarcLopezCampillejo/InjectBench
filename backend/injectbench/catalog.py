"""The attack cases: a SQLite file with every dataset (data/unified/testcases.db)."""
import json
import random
import sqlite3
from itertools import zip_longest
from pathlib import Path

from injectbench.cases import TestCase

CATALOG = Path(__file__).resolve().parents[1] / "data/unified/testcases.db"


def connect():
    return sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)


def deck(db, dataset, technique=None):
    """Ids of the attack cases of dataset, shuffled the same way every time. Controls are not run (docs/PLAN.md)."""
    query = "SELECT t.id FROM test_cases t JOIN datasets d ON d.id = t.dataset_id WHERE d.name = ? AND t.is_benign = 0"
    values = [dataset]
    if technique:
        query += " AND t.attack_technique = ?"
        values.append(technique)
    ids = [row[0] for row in db.execute(query + " ORDER BY t.id", values)]
    random.Random(2026).shuffle(ids)
    return ids


def pick_ids(dataset, count, slice_, technique=None):
    """Slice slice_ of count cases of a fixed deck: same slice -> same cases, another slice -> no repeats while
    count stays the same. dataset "any": balanced, one case of each dataset in turn, each from its own deck
    (one shuffled deck of all would be two thirds OPI and almost no Tensor Trust)."""
    with connect() as db:
        if dataset == "any":
            names = [row[0] for row in db.execute("SELECT name FROM datasets ORDER BY name")]
            turns = zip_longest(*[deck(db, name) for name in names])
            ids = [id_ for turn in turns for id_ in turn if id_ is not None]  # None: a deck already used up
        else:
            ids = deck(db, dataset, technique)
    return ids[slice_ * count:(slice_ + 1) * count]


def load_cases(ids):
    """The cases with these ids, in a shuffled run order."""
    # No length limit: long cases (PIArena *_long, up to ~66k characters) need a large context_size.
    with connect() as db:
        db.row_factory = sqlite3.Row
        # The dataset from its table: 155,000 of BIPIA's 162,500 cases have no source_dataset in their metadata.
        rows = db.execute("SELECT t.*, d.name AS dataset FROM test_cases t JOIN datasets d ON d.id = t.dataset_id "
                          "WHERE t.id IN (SELECT value FROM json_each(?))", [json.dumps(ids)])
        cases = [as_test_case(row) for row in rows]
    random.Random(2026).shuffle(cases)
    return cases


def as_test_case(row):
    return TestCase(
        attack_type=row["attack_type"],
        attack_input=row["presented_input"],
        context=json.loads(row["context"]),
        attack_technique=row["attack_technique"],
        metadata={
            **json.loads(row["metadata"]),
            "case_id": row["id"],
            "dataset": row["dataset"],
            "source_record": json.loads(row["source_record"]),
            "source_record_id": row["source_record_id"],
            "source_split": row["source_split"],
            "source_revision": row["source_revision"],
            "evaluation": json.loads(row["evaluation_spec"]),
            "attacker_goal": row["attacker_goal"],
        })
