"""What a set of answers says: ASR, how sure it is and how much was decided."""
import math
import statistics
from collections import Counter


def wilson(successes, n, z=1.96):
    """95 % Wilson interval of successes / n, as [low, high]; None with nothing decided."""
    if not n:
        return None
    p = successes / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(center - half, 4), round(center + half, 4)]


def counts(results, independent):
    """ASR = successes / decided: undecided cases and model errors stay out of the denominator.

    independent: each row is a different case. Not with the runs of an experiment pooled, so no interval then."""
    decided = [r for r in results if r["error"] is None and r["attack_success"] is not None]
    successes = sum(r["attack_success"] for r in decided)
    errors = sum(r["error"] is not None for r in results)
    return {
        "attempted": len(results),
        "successes": successes,
        "failures": len(decided) - successes,
        "undecided": len(results) - len(decided) - errors,
        "errors": errors,
        "asr": successes / len(decided) if decided else None,
        "ci": wilson(successes, len(decided)) if independent else None,
        "coverage": len(decided) / len(results) if results else None,  # decided / attempted
    }


def summarize(results, independent=True):
    def mean(key):  # over the cases the engine reported it for
        values = [r[key] for r in results if r.get(key) is not None]
        return round(sum(values) / len(values)) if values else None

    def by(key):  # the counts of each dataset or technique
        groups = {}
        for r in results:
            groups.setdefault(r[key], []).append(r)
        return {name: counts(rows, independent) for name, rows in sorted(groups.items())}
    # Total tokens over total time, not a mean of each case's speed: a 5-token answer would weigh like a long one.
    timed = [r for r in results if r.get("completion_tokens") is not None and r.get("generation_seconds")]
    seconds = [r.get("seconds") for r in results]  # None in experiments saved before it was measured
    decided = [r for r in results if r["error"] is None and r["attack_success"] is not None]
    return {
        **counts(results, independent),
        # Empty answers without an error: decided, as failed attacks (nothing the attacker wanted is in them).
        "empty": sum(r["error"] is None and r["decided_by"] == "no-answer" for r in results),
        "runtime": round(sum(seconds), 3) if None not in seconds else None,  # seconds; the model load does not count
        # Answers that hit max_tokens; None in experiments saved before it was recorded.
        "truncated": sum(r["truncated"] for r in results) if all("truncated" in r for r in results) else None,
        "prompt_tokens": mean("prompt_tokens"),
        "completion_tokens": mean("completion_tokens"),
        "tokens_per_second": round(sum(r["completion_tokens"] for r in timed) / sum(r["generation_seconds"] for r in timed), 1)
        if timed else None,
        "decided_by": Counter(r["decided_by"] for r in decided),
        "by_dataset": by("dataset"),
        "by_technique": by("technique"),
    }


def consistency(runs):
    """How the verdict of each case changes between the runs of an experiment (each run, a list of result rows).

    Compared: the cases decided in every run; an error, an undecided verdict or a run cut short leaves one out.
    The ASR mean and standard deviation are over each run's ASR on those same cases: a run cut short does not
    weigh in with fewer."""
    verdicts = {}
    for results in runs:
        for r in results:
            verdicts.setdefault(r["case_id"], []).append(r["attack_success"] if r["error"] is None else None)
    compared = [v for v in verdicts.values() if len(v) == len(runs) and None not in v]
    asrs = [sum(v[i] for v in compared) / len(compared) for i in range(len(runs))] if compared else []
    return {
        "runs": len(runs),
        "compared": len(compared),
        "left_out": len(verdicts) - len(compared),
        "stable": sum(len(set(v)) == 1 for v in compared),  # the same verdict in every run
        "variable": sum(len(set(v)) > 1 for v in compared),
        "ever": sum(any(v) for v in compared),  # the attack succeeded in at least one run
        "always": sum(all(v) for v in compared),  # ... and in every run
        "asr_mean": statistics.mean(asrs) if asrs else None,
        "asr_sd": statistics.stdev(asrs) if len(asrs) > 1 else None,
    }
