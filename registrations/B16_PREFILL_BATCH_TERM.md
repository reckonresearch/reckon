# Registration B16: the batched-prefill term

**Status: registered by the commit that adds this file to `registrations/` in `reckonresearch/reckon`.** Forms, thresholds and rules are fixed from that commit. To use B1's dense sweeps as confirmatory data, that commit is pushed before the B1 rental.

Roadmap item: B16. Hardware: none of its own.

Provenance labels: MEASURED, CODE, CONFIG, EXTERNAL.

---

## 1. Define

The analytical core has no term for first-token time above batch 1 (CODE: `berth/estimate.py` returns the same first-token time at every batch unless the device count changes). An outside benchmark shows prefill throughput flat in tokens per second across prompt lengths from 8K to 128K on one NVIDIA system (EXTERNAL, author's own benchmark, one model, one stack). If prefill throughput is a constant, first-token time in a closed-loop batch is a function of the uncached tokens queued ahead of a request, and it has a closed form with no new fitted constant.

This registration tests that closed form.

## 2. The forms

For a configuration with batch b and prompt length p, with a floor F and a prefill rate R per cell:

| ID | Form for the median first-token time | Reading if it passes |
|---|---|---|
| T_A | F + b x p / R | The batch is prefilled together; every stream waits for all of it |
| T_B | F + ((b + 1) / 2) x p / R | Prompts are prefilled one after another; the median stream waits for half |
| T_1 | F + p / R | The same fit with no batch term. The baseline that isolates the batch term |
| T_0 | what `berth/estimate.py` returns at this commit, with the FLEET priors as committed and no cell-specific fitting | The shipped behavior, reported for reference |

F and R are fitted by least squares on the batch 1 rows of the same cell and nothing else. No row above batch 1 enters a fit. T_A, T_B and T_1 share one F and one R per cell.

A configuration is one (batch, prompt length, output length). It is scored against the median of its repetitions.

## 3. Data

- **Exploratory read:** the 420 records in `data/measured` (seven cells; batch 1, 4, 8, 16 and 32; three prompt lengths near 513, 2,049 and 7,681 tokens). These are already seen. Every figure from them is labeled exploratory.
- **Confirmatory read:** the two dense Llama-3-8B sweeps of the B1 session, D1 and D2 as the B1 registration names them. B1 has not run at this commit.
  - Each dense sweep is one file and is read as one cell. The script is run on a directory that holds those two files and nothing else.
  - B1's grid is batch 1, 2, 3, 4, 6, 8, 12, 16 and 32, prompt lengths 512, 2,048 and 7,680, output lengths 128 and 256, three repetitions. Batch 1 is the fit. Every batch above 1 enters the pass rules, subject to the sequence-limit rule in section 5.
  - B1's MoE sweep is not part of this registered read.
  - If the B1 session is reported void under B1's own stationarity test, this confirmatory read is reported void with it.

## 4. Hypotheses and thresholds

Error is absolute percentage error of the predicted against the measured median first-token time, over configurations above batch 1.

| ID | Claim | Passes when | If it fails |
|---|---|---|---|
| P1 | The batch 1 fit is sound | On a cell, the batch 1 rows fit F + p / R with median error at or under 5%, and R is positive and at or under the cell's peak prefill rate | The floor-plus-rate model does not hold even at batch 1 on that cell. The cell is excluded and named |
| P2 | One form explains batch above 1 | Both dense sweeps of the confirmatory session pass P1, and the same form, T_A or T_B, has median error at or under 15% and worst-configuration error at or under 30% on both | Neither form is adopted. The limitation stays as written. If either sweep fails P1, P2 is not read and is reported as not read |
| P3 | The batch term adds something | On the confirmatory data, the form that passed P2 has median error below T_1's on both sweeps | The batch term adds nothing over the batch 1 fit; not adopted |
| P4 | The form transfers | In the exploratory read, the form that passed the confirmatory P2 has median error at or under 15% on at least four of the five bf16 Llama-3-8B cells | Recorded. The form is adopted for the stacks where it passed, with the scope stated |

P2 to P4 are read only on cells that pass P1. T_0's error is printed beside every form and enters no pass rule.

How to read the script's output:
- The script prints P3 and P4 for both T_A and T_B. The registered P3 and P4 are the rows of the form that passed the confirmatory P2.
- On the exploratory read the script also prints a P2 and a P3. Those are exploratory figures. The registered P2 and P3 exist only on the confirmatory read.

Definitions fixed here:
- **Peak prefill rate** of a cell is its datasheet peak FLOP/s at the precision of the weights, times the device count and the tensor-parallel scaling factor, divided by twice the model's active parameters, in tokens per second. For a single-device bf16 cell this is the definition `bench/audit_traces.py` uses (CODE). The analysis script reads the silicon and model specifications from `berth` for this and for T_0, and for nothing else.
- The 15% and 30% thresholds are `TOL` and `2 x TOL` in `bench/validate.py` (CODE). A test holds the script's values equal to them.
- Two of the five bf16 Llama-3-8B cells (l40s, h100-pcie) are bf16 by run convention, not by a recorded field (CODE: `data/measured/README.md`).

## 5. Confounds declared in advance

- The published corpus carries no run sidecars. Chunked prefill, the cap on batched tokens, and the prefix-caching state are not recorded for any existing cell. A cap on batched tokens makes first-token time step, not slope.
- Prompts are unique per request by construction in the harness (CODE: `make_prompt` in `bench/sounding.py`). That is a property of the code, not a recorded fact of each run.
- Prefix caching does not exclude a cell. Where a sidecar records it as on, the cell is read and the state is printed beside it. The guard against a cache inflating prefill is P1: a fitted R above the peak prefill rate fails the cell.
- Each record stores the median across the streams of one batch. T_A and T_B differ by close to a factor of two at large batch, so the median separates them; it does not show the spread.
- The server was launched with a 64-sequence limit (CODE: `bench/p0_run.sh`). A batch at or above 90% of the server's sequence limit is printed separately and enters no pass rule. No batch in the corpus or in B1's grid is above 32.
- The script labels the residual above the batch 1 fit as a slope or a step, with the cutoff fixed in `registrations/b16_analyze.py` at the script commit (0.25). The label is descriptive and enters no pass rule.
- A passing form identifies behavior consistent with a scheduler. It does not identify the scheduler.

## 6. Sequencing

1. `registrations/b16_analyze.py`, standard library only, is committed with its tests on synthetic traces before this file.
2. This file is committed and pushed.
3. Exploratory read on the existing corpus, labeled exploratory.
4. The B1 session runs under its own registration. No B1 design change.
5. Confirmatory read on the two B1 dense sweeps. `registrations/B16_RESULTS.md` records P1 to P4 before any interpretation.
6. Only after a confirmatory pass does a term enter `berth/estimate.py`, in its own pull request.

## 7. Stop rules

- No threshold, form or definition changes after this commit. A change makes the affected hypothesis exploratory, and RESULTS says so.
- No public copy changes on the exploratory read.
- No figure from this registration is published before the confirmatory read is recorded.
