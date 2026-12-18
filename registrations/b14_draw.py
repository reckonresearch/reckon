"""B14 item draw for registration P5 (PAPER_CLAIMS.md). Standard library only.

Input: the cais/mmlu `all` test split at the pinned revision, exported as JSON
Lines with fields subject, question, choices (list of 4), answer (0-3), in file
order. Output: main_set.jsonl (3,000 items, shuffled) and pilot_set.jsonl (200).
Every draw is determined by the rules in P5 and the seeds below.
"""
import hashlib, json, random, sys
from collections import defaultdict

MAIN_SEED, PILOT_SEED = 20261216, 20261217
MAIN_N, PILOT_N = 3000, 200


def key(row):
    return json.dumps([row["question"], list(row["choices"])], ensure_ascii=False)


def item_id(row):
    return hashlib.sha256(key(row).encode("utf-8")).hexdigest()


def dedupe(rows):
    seen, out = set(), []
    for r in rows:                      # file order: the first occurrence wins
        k = key(r)
        if k not in seen:
            seen.add(k); out.append(r)
    return out


def allocate(counts, n):
    """Proportional allocation with largest remainder; ties broken by subject name."""
    total = sum(counts.values())
    raw = {s: n * c / total for s, c in counts.items()}
    alloc = {s: int(v) for s, v in raw.items()}
    left = n - sum(alloc.values())
    for s in sorted(raw, key=lambda s: (-(raw[s] - alloc[s]), s))[:left]:
        alloc[s] += 1
    return alloc


def stratified_draw(rows, n, seed):
    by = defaultdict(list)
    for r in rows:
        by[r["subject"]].append(r)
    for s in by:
        by[s].sort(key=item_id)
    alloc = allocate({s: len(v) for s, v in by.items()}, n)
    rng = random.Random(seed)           # one generator for every subject
    out = []
    for s in sorted(by):
        out.extend(rng.sample(by[s], alloc[s]))
    rng.shuffle(out)
    return out


def draw(rows):
    rows = dedupe(rows)
    main = stratified_draw(rows, MAIN_N, MAIN_SEED)
    taken = {item_id(r) for r in main}
    rest = [r for r in rows if item_id(r) not in taken]
    pilot = stratified_draw(rest, PILOT_N, PILOT_SEED)
    return rows, main, pilot


if __name__ == "__main__":
    rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
    deduped, main, pilot = draw(rows)
    for name, items in (("main_set.jsonl", main), ("pilot_set.jsonl", pilot)):
        with open(name, "w", encoding="utf-8") as f:
            for r in items:
                f.write(json.dumps({"item_id": item_id(r), "subject": r["subject"]}) + "\n")
    print(f"rows {len(rows)}, after dedupe {len(deduped)}, main {len(main)}, pilot {len(pilot)}")
