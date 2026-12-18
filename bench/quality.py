"""B14: task-accuracy quality floor check (registrations/B14_QUALITY_FLOOR.md).

A deployment and a reference run of the same weights answer the same MMLU
items. The deployment meets the floor only if the one-sided 95% upper bound
of its accuracy drop (reference minus deployment, from discordant items) is
below 3 points. Item count comes from the registered sizing pilot: 2,000
items at a flip rate of 10% or less, 3,000 at 15% or less, otherwise B14 is
not offered.

Every constant below is fixed by the registration. None is a parameter.

The task content is not vendored. The repo holds item IDs and hashes
(registrations/b14_items.json); the MMLU rows are read from a local export of
cais/mmlu at the pinned revision (MIT license), and each row is matched to
its item by the registered ID, the sha256 of [question, choices].

Scoring goes through bench.evaluate, suite "b14_mmlu" (rules mmlu_letter_v1),
so the B11a contract is the only grader. Imports nothing from berth.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from bench.evaluate import evaluate, rules_manifest

REGISTRATION = "registrations/B14_QUALITY_FLOOR.md"
ITEMS_PATH = Path(__file__).resolve().parent.parent / "registrations" / "b14_items.json"
SUITE = "b14_mmlu"

MARGIN = 0.03            # registered: drop upper bound must be below 3 points
Z_95_ONE_SIDED = 1.6448536269514722
SHOTS = 5
LETTERS = ("A", "B", "C", "D")
DATASET = {"id": "cais/mmlu", "config": "all", "split": "test",
           "revision": "c30699e8356da336a370243923dbaf21066bb9fe", "license": "MIT"}
REFERENCE = {"model_id": "NousResearch/Meta-Llama-3-8B",
             "revision": "315b20096dc791d381d514deb5f8bd9c8d6d3061", "precision": "bf16"}
SWAP = {"model_id": "NousResearch/Llama-3.2-1B",
        "revision": "a9745ffc3556f145a830ac0c203509ba860582a3", "precision": "bf16"}


# ------------------------------------------------------------- the task set

def item_id(question: str, choices) -> str:
    """Registered item ID: identical to registrations/b14_draw.py."""
    key = json.dumps([question, list(choices)], ensure_ascii=False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def load_items(path: Path = ITEMS_PATH) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return {"main": [r["item_id"] for r in doc["main"]],
            "pilot": [r["item_id"] for r in doc["pilot"]],
            "source": doc["source"], "sha256": hashlib.sha256(
                Path(path).read_bytes()).hexdigest()}


def index_rows(rows) -> dict:
    """item_id -> row, keeping the first row of each key in file order."""
    out: dict = {}
    for r in rows:
        out.setdefault(item_id(r["question"], r["choices"]), r)
    return out


def dev_shots(dev_rows) -> dict:
    """Subject -> its first five dev rows in file order (the same five for
    every item in that subject, as registered)."""
    out: dict = {}
    for r in dev_rows:
        lst = out.setdefault(r["subject"], [])
        if len(lst) < SHOTS:
            lst.append(r)
    return out


def _fmt(row, with_answer: bool) -> str:
    lines = [row["question"].strip()]
    lines += [f"{L}. {c}" for L, c in zip(LETTERS, row["choices"], strict=True)]
    ans = f" {LETTERS[row['answer']]}" if with_answer else ""
    return "\n".join(lines) + f"\nAnswer:{ans}"


def build_prompt(row: dict, shots: list) -> str:
    subject = row["subject"].replace("_", " ")
    head = f"The following are multiple choice questions (with answers) about {subject}.\n\n"
    body = "\n\n".join(_fmt(s, True) for s in shots)
    return head + body + "\n\n" + _fmt(row, False)


def item_count_for_flip_rate(flip_rate: float) -> int | None:
    """Registered sizing: 2,000 at <= 10%, 3,000 at <= 15%, else not offered."""
    if flip_rate <= 0.10:
        return 2000
    if flip_rate <= 0.15:
        return 3000
    return None


def flip_rate(run_a: dict, run_b: dict) -> float:
    """Share of items whose correct/incorrect outcome differs between two runs."""
    common = sorted(set(run_a) & set(run_b))
    if not common:
        raise ValueError("no common items")
    return sum(run_a[i] != run_b[i] for i in common) / len(common)


# ----------------------------------------------------------- the decision

def paired_drop(reference: dict, deployment: dict) -> dict:
    """Paired non-inferiority on the same items (TDD-SND-001 v0.2).

    b = reference right, deployment wrong; c = the reverse. The drop is
    (b - c) / n; its variance is the paired-proportion (Wald) variance,
    (b + c - (b - c)^2 / n) / n^2. Meets the floor only if
    drop + z95 * sd < 3 points.
    """
    ids = sorted(set(reference) & set(deployment))
    if set(ids) != set(reference) or set(ids) != set(deployment):
        raise ValueError("reference and deployment must answer the same items")
    n = len(ids)
    b = sum(1 for i in ids if reference[i] and not deployment[i])
    c = sum(1 for i in ids if deployment[i] and not reference[i])
    drop = (b - c) / n
    var = max(0.0, (b + c - (b - c) ** 2 / n)) / n ** 2
    ucl = drop + Z_95_ONE_SIDED * math.sqrt(var)
    return {"n": n, "b": b, "c": c,
            "reference_accuracy": sum(reference[i] for i in ids) / n,
            "deployment_accuracy": sum(deployment[i] for i in ids) / n,
            "drop": drop, "drop_ucl95": ucl, "margin": MARGIN,
            "meets_floor": ucl < MARGIN}


def detectable_drops(n: int, flip: float) -> dict:
    """Drops flagged with 50% and 95% probability at n items and a given
    discordance rate (normal approximation). Flagged means the bound reaches
    the margin."""
    sd = math.sqrt(flip / n)
    return {"flag_50pct": MARGIN - Z_95_ONE_SIDED * sd, "flag_95pct": MARGIN}


# ------------------------------------------------------------- running it

def score_outputs(outputs: dict, rows_by_id: dict) -> dict:
    """item_id -> evaluate() result, for raw completions keyed by item."""
    return {i: evaluate(SUITE, {"answer": rows_by_id[i]["answer"]}, outputs[i])
            for i in outputs}


def run_items(complete, ids, rows_by_id: dict, shots_by_subject: dict) -> dict:
    """Ask `complete(prompt) -> str` for each item; return item_id -> correct."""
    out = {}
    for i in ids:
        row = rows_by_id[i]
        raw = complete(build_prompt(row, shots_by_subject[row["subject"]]))
        out[i] = evaluate(SUITE, {"answer": row["answer"]}, raw)["correct"]
    return out


def quality_eval(result: dict | None, *, evaluated_by: str, items_sha256: str,
                 reference_run: str | None) -> dict:
    """The record-format block. state is evaluated, declared or not_evaluated.
    No tiers are defined here."""
    base = {"floor_ref": f"B14:{SUITE}:drop_ucl95<{MARGIN}",
            "evaluated_by": evaluated_by,
            "rules": rules_manifest([SUITE]),
            "items_sha256": items_sha256,
            "reference_run": reference_run}
    if result is None:
        return {"state": "not_evaluated", **base}
    return {"state": "evaluated", **base, **result}
