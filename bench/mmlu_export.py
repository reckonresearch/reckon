"""Export the B14 task data (cais/mmlu, config all) at the pinned revision.

Writes <out>/test.jsonl and <out>/dev.jsonl (fields subject, question, choices,
answer; file order) for bench.quality. Content is fetched on the box, never
vendored into the repo: the repo carries item IDs and hashes only.

Needs huggingface_hub and pyarrow, imported here and nowhere else. The test
split's parquet must match the sha256 recorded in registrations/b14_items.json.

    python -m bench.mmlu_export --out ~/b14-data
"""

import argparse
import hashlib
import json
from pathlib import Path

from bench.quality import DATASET, load_items


def export(out: Path) -> dict:
    try:
        import pyarrow.parquet as pq
        from huggingface_hub import hf_hub_download
    except ImportError as err:
        raise SystemExit("pip install huggingface_hub pyarrow  (B14 export only)") from err
    out.mkdir(parents=True, exist_ok=True)
    want = load_items()["source"]["file_sha256"]
    report = {}
    for split in ("test", "dev"):
        path = hf_hub_download(DATASET["id"], f"all/{split}-00000-of-00001.parquet",
                               repo_type="dataset", revision=DATASET["revision"],
                               local_dir=out / "parquet", token=False)
        sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if split == "test" and sha != want:
            raise SystemExit(f"test parquet sha256 {sha} != registered {want}")
        rows = pq.read_table(path).to_pylist()
        dest = out / f"{split}.jsonl"
        with dest.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps({"subject": r["subject"], "question": r["question"],
                                    "choices": list(r["choices"]), "answer": r["answer"]},
                                   ensure_ascii=False) + "\n")
        report[split] = {"parquet_sha256": sha, "rows": len(rows)}
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    print(json.dumps(export(p.parse_args().out), indent=1))
