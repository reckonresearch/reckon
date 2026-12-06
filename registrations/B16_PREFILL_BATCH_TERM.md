# Registration B16: the batched-prefill term

**Status: DRAFT, not registered.** This file becomes the registration when the founder commits it to `registrations/` in `reckonresearch/reckon`. To use B1's dense sweeps as confirmatory data it must be committed and pushed before the B1 rental. Values marked PROPOSED are the founder's to change before that commit and nobody's to change after it.

Roadmap item: B16 (proposed in `claude/OPTIMIZATION_PLAN_ROUTING_HTDYM.md`). Hardware: none of its own.

Provenance labels: MEASURED, CODE, CONFIG, PROPOSED, EXTERNAL.

---

## 1. Define

The analytical core has no term for first-token time above batch 1. That is a located limitation: the scoped error holds at batch 1 and the aggregate does not. An outside benchmark shows prefill throughput flat in tokens per second across prompt lengths from 8K to 128K on one NVIDIA system (EXTERNAL, author's own benchmark, one model, one stack). If prefill throughput is a constant, first-token time in a closed-loop batch is a function of the uncached tokens queued ahead of a request, and it has a closed form with no new fitted constant.

This registration tests that closed form.

## 2. The forms

For a configuration with batch b and prompt length p, with a floor F and a prefill rate R per cell:

| ID | Form for the median first-token time | Reading if it passes |
|---|---|---|
| T_A | F + b x p / R | The batch is prefilled together; every stream waits for all of it |
| T_B | F + ((b + 1) / 2) x p / R | Prompts are prefilled one after another; the median stream waits for half |
| T_0 | whatever `berth/estimate.py` returns at the registration commit | The current behavior, as the baseline |

F and R are fitted by least squares on the batch 1 rows of the same cell and nothing else. No row above batch 1 enters a fit.

## 3. Data

- **Exploratory read:** the 420 records in `data/measured` (seven cells). These are already seen. Every figure from them is labeled exploratory.
- **Confirmatory read:** the two dense Llama-3-8B sweeps in the B1 session (registered points batch 1, 4 and 8; mapping points 2, 3, 6 and 12), provided this file is pushed before that rental. If B1 has already run, the confirmatory data is the first cell measured after this commit, and this section is amended before the commit to name it.

## 4. Hypotheses and thresholds

Error is absolute percentage error of the predicted against the measured median first-token time, over configurations above batch 1.

| ID | Claim | Passes when | If it fails |
|---|---|---|---|
| P1 | The batch 1 fit is sound | On each cell, the batch 1 rows fit F + p / R with median error at or under 5% (PROPOSED) and R at or under the cell's peak prefill rate | The floor-plus-rate model does not hold even at batch 1 on that cell. The cell is excluded and named |
| P2 | One form explains batch above 1 | The same form, T_A or T_B, has median error at or under 15% and worst-configuration error at or under 30% on both dense sweeps of the confirmatory session | Neither form is adopted. The limitation stays as written |
| P3 | The form beats the baseline | The passing form's median error is below T_0's on the confirmatory data | The form adds nothing; not adopted |
| P4 | The form transfers | In the exploratory read, the form that passes P2 has median error at or under 15% on at least four of the five bf16 Llama-3-8B cells (PROPOSED) | Recorded. The form is adopted for the stacks where it passed, with the scope stated |

P2 to P4 are read only on cells that pass P1.

The 15% and 30% thresholds are the existing `TOL` and `2 x TOL` in `bench/validate.py` (CODE).

## 5. Confounds declared in advance

- `chunked_prefill` and `max_num_batched_tokens` are in the sidecar's unknown list for every existing cell. A cap on batched tokens makes first-token time step, not slope. A stepped residual is reported as a step.
- Each record stores the median across the streams of one batch. T_A and T_B differ by close to a factor of two at large batch, so the median separates them; it does not show the spread.
- The server was launched with a 64-sequence limit (CONFIG, from the replication path). Batches at or near it are reported separately.
- A passing form identifies behavior consistent with a scheduler. It does not identify the scheduler.
- Prefix caching state is probed per run. A cell measured with caching on and non-unique prompts is excluded.

## 6. Sequencing

1. Commit `registrations/b16_analyze.py`, standard library only, with its tests on synthetic traces.
2. Commit and push this file.
3. Exploratory read on the existing corpus. Write the output, labeled exploratory.
4. B1 session runs under its own registration. No B1 design change.
5. Confirmatory read on the B1 dense sweeps. Write `registrations/B16_RESULTS.md` with P1 to P4 marked before any interpretation.
6. Only after a confirmatory pass does a term enter `berth/estimate.py`, in its own pull request, with the scoped and aggregate figures recomputed.

## 7. Stop rules

- No threshold or form changes after the commit. A change makes the affected hypothesis exploratory, and RESULTS says so.
- No public copy changes on the exploratory read.
- Error figures from this registration stay internal until the founder decides otherwise under D-12.
