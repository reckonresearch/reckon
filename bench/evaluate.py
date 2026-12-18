"""The shared quality-floor evaluator (B11a, TDD-SND-001).

One contract for every suite:

    evaluate(suite, item, output_raw) -> {answer_normalized, correct, grader, reason}

Deterministic by construction. No model in the loop, no clock, no locale,
no randomness: the same (suite, item, output_raw) returns the same dict on
any machine. Normalization is read from a versioned rules file under
bench/rules/, and the hash of every rules file in use goes into the run
manifest (rules_manifest), so a changed rule is visible in the record
rather than inside a changed score.

Suites are data. bench/rules/suites.json maps a suite ID to its rules file;
adding a suite is a new line there and, at most, a new rules file. The
contract itself does not change. Graders live here; other products refer to
them by suite ID.

Imports nothing from berth.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

EVALUATOR_VERSION = "1.0.0"
RULES_DIR = Path(__file__).resolve().parent / "rules"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def suites(rules_dir: Path = RULES_DIR) -> dict:
    return _load(rules_dir / "suites.json")["suites"]


def rules_for(suite: str, rules_dir: Path = RULES_DIR) -> dict:
    table = suites(rules_dir)
    if suite not in table:
        raise KeyError(f"unknown suite {suite!r}; known: {sorted(table)}")
    return _load(rules_dir / f"{table[suite]['rules']}.json")


def rules_hash(rules_id: str, rules_dir: Path = RULES_DIR) -> str:
    """sha256 of the rules file bytes: the identity of the normalization."""
    return hashlib.sha256((rules_dir / f"{rules_id}.json").read_bytes()).hexdigest()


def rules_manifest(suite_ids, rules_dir: Path = RULES_DIR) -> dict:
    """What goes into a run manifest: evaluator version and per-suite rules hash."""
    table = suites(rules_dir)
    out = {"evaluator_version": EVALUATOR_VERSION, "suites": {}}
    for s in sorted(set(suite_ids)):
        rid = table[s]["rules"]
        out["suites"][s] = {"rules": rid, "sha256": rules_hash(rid, rules_dir)}
    return out


# ------------------------------------------------------------------ graders

def _strip_affixes(text: str, rules: dict) -> str:
    text = text.strip(rules.get("strip", " \t\r\n"))
    changed = True
    while changed and text:
        changed = False
        for p in rules.get("strip_prefix", []):
            if text.startswith(p):
                text, changed = text[len(p):], True
        for s in rules.get("strip_suffix", []):
            if text.endswith(s):
                text, changed = text[: -len(s)], True
        text = text.strip(rules.get("strip", " \t\r\n"))
    return text


def _case(text: str, rules: dict) -> str:
    c = rules.get("case")
    return text.upper() if c == "upper" else text.lower() if c == "lower" else text


def _grade_choice_letter(item: dict, output_raw: str, rules: dict):
    norm = _case(_strip_affixes(output_raw or "", rules), rules)
    if norm not in rules["choices"]:
        return None, False, rules["unparseable_reason"]
    gold = item["answer"]
    if isinstance(gold, int):
        gold = rules["choices"][gold]
    ok = norm == gold
    return norm, ok, "match" if ok else "mismatch"


def _grade_exact_text(item: dict, output_raw: str, rules: dict):
    norm = _case((output_raw or "").strip(rules.get("strip", " \t\r\n")), rules)
    if rules.get("collapse_whitespace"):
        norm = " ".join(norm.split())
    if not norm:
        return None, False, rules["unparseable_reason"]
    gold = _case(str(item["answer"]).strip(), rules)
    if rules.get("collapse_whitespace"):
        gold = " ".join(gold.split())
    ok = norm == gold
    return norm, ok, "match" if ok else "mismatch"


GRADERS = {
    "choice_letter": _grade_choice_letter,
    "exact_text": _grade_exact_text,
}


def evaluate(suite: str, item: dict, output_raw: str,
             rules_dir: Path = RULES_DIR) -> dict:
    rules = rules_for(suite, rules_dir)
    grader = rules["grader"]
    answer, correct, reason = GRADERS[grader](item, output_raw, rules)
    return {
        "answer_normalized": answer,
        "correct": bool(correct),
        "grader": f"{grader}:{rules['rules_id']}@{rules['version']}",
        "reason": reason,
    }
