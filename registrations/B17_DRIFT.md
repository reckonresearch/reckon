# Registration B17_DRIFT: session drift and the tolerance floor

**Status: registered by the commit that adds this file.** The analysis script `bench/drift.py` is committed before this file, at reckon commit `545e8f126aaeb23c229df55d37bb1738f099fffe` on `m2/ranked-sweep`. No drift session has run at that commit and no session data exists. Nothing in this file changes after it.

Registered script: `bench/drift.py`, sha256 `fa336bb4860d4b93f31d285cc588698fd4d8e1f90cf0d44545a7f4c053767e0d`.
Per-record rule it reads: `bench/repeatability.py`, sha256 `e0b43d03737c30f14ebf89c4577c7812926b1c53b3dfceed2423382cda0ae8cf`.
Session runner that writes its input: `bench/ranked_session.py`, sha256 `a25c5224a9c93de4b4db59d5cafa8fe5619535050c07f37e6faf65e0b42b8ebb`.
Registered conditions: `registrations/b17_conditions.json`, sha256 `253af5c4139c24c4c391dd80c2f3a024532c195ce89fe00fefd874c03c637d1d`, committed with this file.
Repeatability rule: `registrations/B17_REPEATABILITY.md`, committed with this file.
Design: TDD-SND-002 v0.3; drift prompt v2 (Dec 16, 2026); D-30, ADR-010.

Provenance labels: MEASURED, DERIVED (computed from MEASURED by the registered script), CONFIG (spec sheet, model card, or registry), EST (estimate).

---

## 1. What this measures

The tie rule (D17a) needs a tolerance floor per accelerator family. The floor comes from session drift: how far the same configuration on the same SKU moves between sessions on different days, beyond what the within-session spread explains. This registration fixes the design, the estimator and the exclusions before any session runs.

## 2. Families and cells

| family | cells in the study | sessions per cell | repetitions | status |
|---|---|---|---|---|
| NVIDIA | A100 80GB Llama-3-8B, L40S Llama-3-8B, H100 PCIe Llama-3-8B | 3, on different calendar days | 10 per configuration and session | runs first |
| AMD | MI300X Llama-3-8B (one-cell family) | 4, on different calendar days | 10 | registered now, runs once a provider exposing `rocm-smi` is confirmed; never blocks the NVIDIA analysis |
| launch families (Furiosa, Tenstorrent, Axelera, any other) | one entry each, cells as the access register lists them | 3 (4 for a one-cell family) | 10 | each on contributed hardware, scheduled by the Wan Lab; without a study, rows show "drift not measured" and are unranked |

**H100 SXM.** One ranked session at 10 repetitions. It is not part of the drift study and takes the NVIDIA floor. The same session is the B14 reference run and runs the registered 1B swap (registrations/B14_QUALITY_FLOOR.md); the 8B server is relaunched and its revision confirmed again before its sweep.

The NVIDIA cells not in the study (H100 SXM, and the A100 Qwen3-30B-A3B and H100 SXM fp8 cells) take the NVIDIA floor.

## 3. Conditions (D-29)

Every session of a cell runs on the same SKU, model revision, serving-stack version, launch command and conditions fields. For NVIDIA these are fixed in `registrations/b17_conditions.json`:

- model `NousResearch/Meta-Llama-3-8B` at revision `315b20096dc791d381d514deb5f8bd9c8d6d3061`, bf16, served from that revision's Hugging Face snapshot directory so `/v1/models` reports the revision
- serving stack `vllm==0.35.0` (CONFIG: the release current on Dec 17, 2026)
- launch command, recorded verbatim: `vllm serve "$SNAP" --served-model-name NousResearch/Meta-Llama-3-8B --dtype bfloat16 --max-num-seqs 64 --max-model-len 8192 --seed 0 --port 8000`
- the sounding default grid (batch 1, 4, 8, 16, 32; prompt 512, 2048, 7680; output 128, 256), 10 kept repetitions per configuration (11 executions, the first discarded as warm-up), sweep seed 0
- silicon identity detected on the box by the vendor tool (`identity_level` detected)

A different physical node per session where the provider allows it; the node id is recorded in each sidecar.

`bench/ranked_session.py` launches the server itself from the registered launch command, so the recorded command is the one that ran. It refuses to run from a dirty checkout, when the detected silicon differs from the declared one, when the served model is not the pinned model, or when the served revision is not the pinned revision. Every session runs from a clean checkout of the merge commit that carries this file, and its sidecar records that commit.

For AMD the same fields apply, with the ROCm build of the serving stack. Its version string is fixed by the first AMD session, and every later AMD session must match it; `bench/drift.py` enforces this by taking that session as the reference.

## 4. Ranking metric

Cost per million output tokens at each operating point, at the dated price basis, from the decode rate (batch / TPOT). TTFT and the TTFT and TPOT spreads are diagnostics and never enter the estimator.

## 5. Estimator, per family

```
x[c, s]  = log(session median of the ranking metric)
se[c, s] = 1.2533 * (spread_rel / d2(n)) / sqrt(n), d2(10) = 3.078
df       = cells * (sessions - 1)
S_b2     = sum of (x[c, s] - mean over s of x[c, .])^2 / df
tau_ucl  = sqrt(max(0, df * S_b2 / chi2_quantile(0.05, df) - mean(se^2)))
floor    = 0.025 + 1.25 * tau_ucl; unranked if floor > 0.25
```

Configurations within a cell are paired across sessions by configuration and averaged in log space into one value per session before this step, so cells weigh equally; the combined se is the root sum of squares of the configuration se values divided by their count. The chi-square quantile is computed in the standard library (regularized incomplete gamma, bisection) and tested against reference values for df 3, 6 and 12 to four decimals.

## 6. Exclusions, fixed now

- **Changed conditions.** A session whose conditions differ from the cell's registered conditions is invalid and excluded, with the differing fields listed.
- **Partial configurations.** A configuration absent from some of a cell's sessions is reported and excluded from that cell. Nothing is imputed.
- **Falsification listing.** Any session median more than 25% from its cell's mean is listed with its conditions before tau is read. A changed condition has already made that session invalid; an unchanged one stays in.

## 7. The Nov 8 records

The records consolidated on Nov 8, 2026 (`data/measured`) carry no model revision: no revision field exists in the records, the manifest or the README, and no sidecar survives for those runs. Their configurations therefore cannot match the new sessions' conditions, so they are excluded from drift pairing; `bench/drift.py` excludes any session without a model revision and lists it with that reason. They do not feed tau. Ranked rows come from the new sessions only. The Nov 8 records stay published as history.

## 8. Test evidence at the script commit (DERIVED from simulation)

Planted tau of 0%, 2%, 4% and 8%, repetition noise of 3% and 6%, three cells by three sessions and one cell by four sessions, ten repetitions: tau_ucl is at or above the planted tau in at least 880 of 1,000 seeded runs in every case (observed 928 to 1,000 per case at the script commit), and the floor lies on the registered line in every run.

## 9. After the sessions

After the sessions are in the repository, `python -m bench.drift --root data/ranked --family nvidia --registered registrations/b17_conditions.json` runs once, and `registrations/B17_DRIFT-RESULTS.md` is written from its output before any interpretation, deviations first. Per family it reports tau_ucl, the floor it selects, and every excluded session and configuration with its reason. The floors are copied into the B17 repeatability registration.

## 10. Booking

The booking estimate is kept outside this repository.
