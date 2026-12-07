# Registration B1: MoE decode term, dense control on the same box

**Status: registered by the commit that adds this file.** The script `b1_analyze.py` is committed to `registrations/` before this file. The pushed commit of this file is the registration, and it precedes the pod rental. No data for this run exists at that commit. No threshold, statistic or batch set in this file changes after it.

Predictions are computed at reckon commit `7ff602e2109fc33afe89a5407a3a6140a8715526`.
Registered script: `registrations/b1_analyze.py`, sha256 `4605d9f006d1b33aff06de872b4b82daa0a743c0dce4cda6d608a274758a0cac`.

Provenance labels used here: MEASURED (in `data/measured` at 7ff602e), DERIVED (computed from MEASURED by the registered script), CONFIG (spec sheet or model card), EST (estimate).

---

## 1. Define

The Index page says mixture-of-experts decode appears to move about 1.6 times the bytes active parameters predict. berth has no MoE decode term: `estimate.py` charges active parameters only. The claim rests on one cell, `a100-80g_qwen3-30b-a3b.jsonl` (60 records, MEASURED).

Three explanations fit that one cell, and the existing data cannot separate them:

1. **MoE-specific.** Expert routing reads more bytes than active parameters account for.
2. **Box or stack.** That pod, or its serving-stack version, ran below the A100 prior. The published corpus has no per-record timestamp and no sidecar for these cells, so nothing shows whether the A100 dense cell and the A100 MoE cell came from one pod.
3. **Artifact.** The cell does not reproduce.

B1 separates them with one rented box and one session.

## 2. What the existing data already shows (exploratory, already seen)

All figures DERIVED from `data/measured` at 7ff602e with the `a100-80g` FLEET priors (`hbm_bw_tbs` 2.0, `bw_eff` 0.75, CONFIG), no fitting. The two cell files and the priors are unchanged since 28bd4c2, where these figures were first computed. Statistic: median over repetitions per configuration, then median over the six configurations at each batch.

| Batch | Dense Llama-3-8B, measured / predicted TPOT | MoE Qwen3-30B-A3B, measured / predicted TPOT | MoE implied byte multiplier κ |
|---|---|---|---|
| 1 | 0.991 | 1.578 | 1.606 |
| 4 | 0.988 | 2.516 | 2.741 |
| 8 | 0.991 | 2.007 | 2.092 |
| 16 | 1.189 | 2.096 | 2.493 |
| 32 | 1.648 | 2.470 | 3.896 |

κ is the multiplier on active weight bytes that makes the memory roofline equal the measurement: κ = (TPOT × effective bandwidth − KV bytes) / active weight bytes.

Three facts follow, and each shaped this design:

- **The 1.6 figure is a batch 1 figure.** κ at batch 1 spans 1.58 to 1.63 across its six configurations. At batch 4 and 8 the median is 2.74 and 2.09. A single multiplier of 1.6 misses the 15 percent gate above batch 1 (median error 23 percent at batch 1 to 8 with a multiplier of 1.6).
- **A dense A100 cell already exists and fits.** `a100-80g_llama3-8b.jsonl` lands within 1.2 percent of the untuned prior at batch 1, 4 and 8. Whether it shared a pod with the MoE cell cannot be determined from any surviving record.
- **Above batch 8 the dense cell also runs over the prior** (1.19 at batch 16, 1.65 at batch 32). The excess there is not MoE-specific, so the registered analysis uses batch 1, 4 and 8 only.

Repetition noise is small: TPOT coefficient of variation across the two repetitions has median 0.20 percent and maximum 3.34 percent on the MoE cell, 0.03 and 0.29 percent on the dense cell (DERIVED).

## 3. Design

One A100 80GB pod, one session, one serving-stack version, three sweeps in this order:

1. **D1**: dense, Llama-3-8B, bf16.
2. **M**: MoE, Qwen3-30B-A3B, bf16.
3. **D2**: dense again, Llama-3-8B, bf16.

The dense runs bracket the MoE run so drift inside the session is measured instead of assumed.

**Fixed conditions (recorded in `meta.txt` and the run sidecar, both kept with the cell):**

- Pod type, GPU name and driver from `nvidia-smi`. Silicon provenance must record `captured`.
- **Serving stack.** The vLLM version that produced the two existing A100 cells is not recoverable: no metadata for those runs survives. This run pins the vLLM release current on the rental date. The version string is written into `B1_RESULTS.md` before any result is read. H3 and H6 therefore compare across serving-stack versions, and a miss on either is reported with that statement beside it.
- Launch command identical across the three sweeps except for the model.
- `--max-num-seqs 64`, prefix caching probed and recorded, quantization cross-checked against the launch flags.

**Grid (per sweep):**

- Batch: 1, 2, 3, 4, 6, 8, 12, 16, 32.
- Prompt tokens: 512, 2048, 7680. Output tokens: 128, 256.
- 3 repetitions, randomized order, warm-up discarded. 162 records per sweep.

Batch 1, 4 and 8 are the registered points. Batch 2, 3, 6 and 12 are new and exploratory: they map where the multiplier steps. Batch 16 and 32 are reported and excluded from every pass or fail.

**Microbenches.** If the read-stream and attention-path microbenches are merged before the rental, both run on this box and their output is filed with the cell. They carry no B1 hypothesis. Any hypothesis about them is registered separately.

**Time (EST):** two model downloads (16 GB and 61 GB, CONFIG), three loads, three sweeps of 162 records: 4 hours.

## 4. Hypotheses, thresholds and what each failure means

R_B is the median measured / predicted TPOT at batch B. κ_B is the median implied multiplier at batch B. Every threshold below is frozen by this commit.

| ID | Claim | Passes when | If it fails |
|---|---|---|---|
| H1 | The box matches the A100 prior on a dense model | R_B(dense) is inside 0.85 to 1.15 at batch 1, 4 and 8, in both D1 and D2 | The box or stack is off the prior. No MoE conclusion is drawn from this session. The MoE sentence comes off the Index page until a clean session exists |
| H2 | The session is stationary | R_B(D2) / R_B(D1) is inside 0.95 to 1.05 at batch 1, 4 and 8 | Drift. The session is void for H3 to H6 and is reported as void |
| H3 | The batch 1 excess reproduces | κ_1 is inside 1.45 to 1.75 (existing cell: 1.606) | "About 1.6 times" is retired from public copy, whichever side the miss falls on |
| H4 | The excess is MoE-specific | R_1(MoE) / mean R_1(dense) is at or above 1.30 (existing cells: 1.59) | The excess is a property of the box. Explanation 2 stands and the MoE claim is withdrawn |
| H5 | The excess grows with batch, so one multiplier is the wrong term | κ_4 / κ_1 is at or above 1.25 (existing cell: 1.71) | The constant form stands. The existing batch 4 points were an artifact and the term is one multiplier at κ_1 |
| H6 | **The term gate.** Frozen term T0 predicts the new MoE sweep | Median absolute error of T0 is at or under 15 percent at each of batch 1, 4 and 8 | No MoE term ships. The Index keeps the cell as "missed the gate" |

**T0, frozen here:** active weight bytes are multiplied by κ(1) = 1.606, κ(4) = 2.741, κ(8) = 2.092 (DERIVED from the existing cell). T0 is a calibration ladder with the same standing as the MI300X key-value ladder already in `silicon.py`. It is not a closed form.

**Decision table:**

- H1, H2, H3, H4 and H6 pass: the MoE decode term passes for this cell. Public copy drops "appears to" for the batch 1 statement and states the batch dependence.
- H1 or H2 fails: no result. The session is re-run on a different pod.
- H1 and H2 pass and any of H3, H4, H6 fails: the term fails its gate. The result is recorded and the Index text changes per the table.

Either outcome resolves the MoE term.

## 5. What a pass does not show

- **Generalization.** T0 comes from this model on this silicon and is tested on the same pair. A pass shows the effect is real, MoE-specific and reproducible. It does not show a MoE term that transfers. The transfer test is a larger MoE model on different silicon, and its prediction is registered from T0, or from a closed form fitted to the batch 2 to 12 points of this run, before that rental.
- **Mechanism.** The batch 2, 3, 6 and 12 points are for building a closed form. Any form fitted to them is a new hypothesis, tested on the transfer run.
- **High batch.** Nothing above batch 8 is claimed.

## 6. Confounds declared in advance

- **Serving-stack version.** The existing cells' version is unknown (section 3). A stack upgrade has measured over 2x on identical hardware, so a version mismatch can fail H3 and H6 with no change in the physics.
- **Output-length dependence at long prompts.** In both existing A100 cells, TPOT at the 7680-token prompt and batch above 1 is higher at 128 output tokens than at 256. At batch 8 the dense cell reads 26.5 ms against 21.2 ms, and the MoE cell 21.8 ms against 17.2 ms (DERIVED). The roofline has no term that depends on output length, so this is serving-stack behavior inside the measured TPOT. The registered statistic is a median over six configurations per batch, of which two sit at the long prompt, so the effect reaches R_B and κ_B at batch 4 and 8 only weakly. It is the likeliest source of the single 39 percent configuration error of T0 at batch 8 in the existing cell. If the pinned vLLM release behaves differently here, κ_4 and κ_8 can move with no change in the MoE physics. RESULTS reports TPOT at 128 and 256 output tokens side by side for the long prompt in all three sweeps.
- **Model card figures.** Qwen3-30B-A3B parameter counts (30.5B total, 3.3B active, 128 experts, top 8, 48 layers) are CONFIG from the model card. An error in active parameters moves κ proportionally and does not move H4, H5 or the measured ratios.
- **Routing.** The roofline assumes weights are read once per step. Expert weights touched by a batch depend on routing, which the harness does not observe.
- **Replication on a seen cell.** H3 and H6 are replication tests on a cell already seen. They are labeled as replication in every write-up.
- **Shared pod.** Whether the two existing A100 cells shared a pod cannot be determined. The bracket design of this run answers the question for the new data and leaves it open for the old.

## 7. Stop rules

- Abort the session if `nvidia-smi` reports a different card than declared (the harness already refuses).
- Abort at 12 pod-hours.
- No threshold, statistic or batch set changes after the registration commit. A change makes the run exploratory, and RESULTS says so in its first line.

## 8. Outputs

- Three JSONL files plus sidecars and `meta.txt`, committed to `data/measured/` through the contributed-trace gate.
- `registrations/B1_RESULTS.md`: the pinned vLLM version first, then the script output verbatim, every hypothesis marked pass or fail, written before any interpretation.
- Index page and docs updated in the same pull request as RESULTS.

## 9. Registration record

| Item | Value |
|---|---|
| Predictions computed at | reckon `7ff602e2109fc33afe89a5407a3a6140a8715526` |
| Registered script | `registrations/b1_analyze.py`, sha256 `4605d9f006d1b33aff06de872b4b82daa0a743c0dce4cda6d608a274758a0cac` |
| vLLM version of the existing A100 cells | Not recoverable |
| Did the two existing A100 cells share a pod | Cannot be determined |
| vLLM version for this run | The release current on the rental date, written into RESULTS before unblinding |
| Data for this run at the registration commit | None |

## Appendix: the registered analysis

`b1_analyze.py` reads the three JSONL files, computes R_B and κ_B exactly as defined above, and prints pass or fail for H1 to H6.

Dry run at 7ff602e on the existing cells, with the dense cell passed as both D1 and D2 (so H2 is trivially satisfied and H6 is in-sample), reproduces the table in section 2 and prints:

```
dense measured/predicted by batch, run 1: {1: 0.991, 4: 0.988, 8: 0.991, 16: 1.189, 32: 1.648}
dense measured/predicted by batch, run 2: {1: 0.991, 4: 0.988, 8: 0.991, 16: 1.189, 32: 1.648}
MoE   measured/predicted by batch:        {1: 1.578, 4: 2.516, 8: 2.007, 16: 2.096, 32: 2.47}
MoE   kappa by batch:                     {1: 1.606, 4: 2.741, 8: 2.092, 16: 2.493, 32: 3.896}
T0 median and max APE by batch:           {1: (0.009, 0.014), 4: (0.022, 0.068), 8: (0.047, 0.39)}

  PASS  H1 dense inside gate, both runs
  PASS  H2 no drift across the bracket
  PASS  H3 kappa at batch 1 replicates
  PASS  H4 excess is MoE-specific
  PASS  H5 excess grows with batch
  PASS  H6 frozen term T0 inside gate
```

This output is in-sample and is not a result. It shows the script runs and matches section 2.

To reproduce:

```
python registrations/b1_analyze.py --repo . \
  --dense1 data/measured/a100-80g_llama3-8b.jsonl \
  --moe    data/measured/a100-80g_qwen3-30b-a3b.jsonl \
  --dense2 data/measured/a100-80g_llama3-8b.jsonl
```
