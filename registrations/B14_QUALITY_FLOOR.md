# Registration B14: quality floor check

**Status: Registered on commit.**

Source: section P5 of PAPER_CLAIMS (registration I-REG, Drive, 03 Registrations), revised Dec 16, 2026, reproduced verbatim below. P5 is registered here on its own, like B1; PAPER_CLAIMS cites this file and does not register P5 again.

Registered at reckon commit `93d1f76c847133af240c658c3d1831a50a3998c0`.
Registered script: `registrations/b14_draw.py`, sha256 `19a245de09fc6597acbeb73e2660036b57c8a4a554ba7ffa7615811516d17e79`.
Registered item list: `registrations/b14_items.json`, sha256 `44fb1fe5f0d7162a148d24561bd84d12963da6d108eaf15c0c8e574c53f844bc` (main set 3,000 items, sizing pilot 200, as written by the script).

---

## Founder's decisions (Dec 17, 2026)

1. Every value marked PROPOSED in P5 is accepted as written. From this commit none of them changes.
2. P5 is registered on its own, like B1. PAPER_CLAIMS cites this registration.
3. The per-deployment floor decision (the B14 decision rule below) gates Arena ranking from the first ranked sweep. The 20-run validation trials (A4 and B14, swapped and identical endpoints) run before the paper and are reported against the registered rates.

## Checks run before this commit (Dec 17, 2026)

- `huggingface_hub` 2.4.0, anonymous: each pinned revision resolves, and each is its repository's main tip.
  - `cais/mmlu` `c30699e8356da336a370243923dbaf21066bb9fe`: resolves; main tip.
  - `NousResearch/Meta-Llama-3-8B` `315b20096dc791d381d514deb5f8bd9c8d6d3061`: resolves; main tip.
  - `NousResearch/Llama-3.2-1B` `a9745ffc3556f145a830ac0c203509ba860582a3`: resolves; main tip, as P5 requires.
- `cais/mmlu` `all/test-00000-of-00001.parquet` at the pinned revision: sha256 `74a41822ce7d3def56e1682f958469c04642a5336a5ce912fa375fdb90fb25d7`, 14,042 rows; 13,937 after deduplication. Exported to JSON Lines in file order (fields subject, question, choices, answer) and drawn with `b14_draw.py`; two runs gave identical output.
- `data/measured` records no model revision for the Llama-3-8B cells (no revision field in the records, the manifest or the README). The reference revision above is therefore the one pinned in P5, confirmed against Hugging Face; it could not be compared with `data/measured`.
- The `unsloth/Llama-3.2-3B` revision is not recorded here; P5 records it at its pull, before its first run.

---

## P5. The quality floor is checkable two ways (A4, B14)

The two checks answer different questions, so each is registered against the failure it is built to catch. A4 detects any change of weights or precision. B14 decides whether a deployment's accuracy stays within a margin of the reference; by design it passes a swap that costs less than the margin.

**A4, parity check** (same weights, same precision, same outputs on a standard set). **Passes when** (PROPOSED):

- it flags at least 19 of 20 runs in which the endpoint was deliberately swapped (fp8 for bf16 weights, or a different model of similar size), and  
- it flags 0 of 20 runs on identical endpoints.

**B14, task-accuracy floor check.** Decision rule, fixed before any hardware run (TDD-SND-001 v0.2): the deployment and a reference run of the same weights answer the same items; the deployment meets the floor only if the one-sided 95% upper bound of its accuracy drop (reference minus deployment, from discordant items) is below 3 points.

- **Item count (PROPOSED), set by a sizing pilot:** before the 20-run trials, one extra identical-endpoint run on 200 items measures the flip rate (the share of items whose outcome differs between two identical runs). The pilot is not counted in the trials. Flip rate at or below 10%: 2,000 items. At or below 15%: 3,000 items. Above 15%: B14 is not offered as a floor and is reported that way.  
- **Task set (PROPOSED):** MMLU test split, `cais/mmlu`, config `all`, split `test` (MIT license, 14,042 rows), pinned at revision `c30699e8356da336a370243923dbaf21066bb9fe`.  
- **Item draw (PROPOSED), fully determined by these rules and the seed:**  
  1. Deduplicate: key each row by its exact question text plus its four choices, ignoring subject. Keep the first row of each key in file order; drop the rest. This removes exact duplicates within and across subjects.  
  2. Seed: `20261216`. All draws use Python's `random.Random(seed)`, standard library, with each subject's rows sorted by the sha256 of their key before drawing.  
  3. Main set: 3,000 items stratified by subject, allocated in proportion to each subject's deduplicated count (largest remainder for rounding), drawn from one generator, `Random(20261216)`, created once and used for every subject in alphabetical order (`sample` per subject). The list is then shuffled once with the same generator. When the pilot calls for 2,000 items, they are the first 2,000 of that shuffled list.  
  4. Sizing pilot: 200 items drawn the same way with seed `20261217` from the deduplicated rows not in the main set.  
  5. The script that performs steps 1 to 4 (`registrations/b14_draw.py`) is committed with this file, and its output (item IDs and the sha256 of each item) is committed before any hardware run.  
- **Prompt and scoring:** 5-shot from the MMLU dev split, the same five examples for every item in a subject; the endpoint returns one token at temperature 0; the evaluator reads the letter A to D (TDD-SND-001 rules file `mmlu_letter_v1`); anything else is wrong with reason "unparseable".  
- **Reference model:** `NousResearch/Meta-Llama-3-8B` at revision `315b20096dc791d381d514deb5f8bd9c8d6d3061`, bf16. This must equal the revision recorded in `data/measured`; if it does not, the `data/measured` revision is used and this line is corrected before the commit. Meta reports 66.6 on MMLU 5-shot for the base Llama 3 8B.  
- **Swap for B14 (PROPOSED):** `NousResearch/Llama-3.2-1B` at revision `a9745ffc3556f145a830ac0c203509ba860582a3`, bf16, same tokenizer, same prompts. Meta reports 49.3 on MMLU 5-shot for the instruction-tuned 1B, about 17 points below the 8B, so a gap of at least 5 points is expected with a wide margin. The gap is measured in the reference session; if it is under 5 points, the swap part of B14 is reported as "not testable", never as a pass.  
- **Also run, reported without a threshold:** `unsloth/Llama-3.2-3B` (base, bf16, Llama 3.2 Community License; no NousResearch mirror was found) as a closer swap. Its revision is recorded here at the pull, before its first run. Meta's figures put it within a few points of the 8B, so it shows where the floor check stops telling the two apart.  
- **Provenance of the revisions (THIRD\_PARTY):** read from Hugging Face pages on Dec 16, 2026 through cached copies (dataset main tip; 8B main tip; the 1B commit that last changed its tokenizer). Before the commit, `huggingface_hub` confirms each pinned revision resolves and that the 1B revision is its main tip; any mismatch stops the commit.

**B14 passes when** (PROPOSED):

- it marks at least 19 of 20 swapped runs as below the floor, and  
- it marks 0 of 20 identical-endpoint runs as below the floor.

**Reported without a threshold:** B14's decision on the fp8 swap runs. It is expected to pass them when fp8 costs under 3 points, which is the point of a floor; the measured drop is reported beside it.

**Why these numbers.** Simulation, Dec 16 (`p5_registration_sizing.csv`, `quality_floor_paired_sim.csv`, EST): at 2,000 items and a 10% flip rate, an identical endpoint is wrongly failed in 0.46% of runs, so "0 of 20" holds with probability 0.91; at 1,000 items it would hold with probability 0.16, so the claim would fail by chance. A 5-point drop passes the floor in at most 0.06% of runs at any size tested. At 3,000 items and a 15% flip rate, "0 of 20" holds with probability 0.91. The earlier two-proportion rule passed a 5-point drop in 53% of runs at 500 items and is withdrawn.

**Fails when** either check misses either rate. The check that fails is reported with its observed rates and is not offered as a floor.
