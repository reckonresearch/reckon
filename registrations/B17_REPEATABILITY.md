# Registration B17: repeatability tolerance and the tie rule

**Status: registered by the commit that adds this file.** The rule below is D-30 (decided Dec 15, 2026), implemented by `bench/repeatability.py`, sha256 `e0b43d03737c30f14ebf89c4577c7812926b1c53b3dfceed2423382cda0ae8cf`, committed before this file at reckon commit `545e8f126aaeb23c229df55d37bb1738f099fffe`. No session data exists at that commit. The rule, the thresholds and the d2 table do not change after it. Design: TDD-SND-002 v0.3. Session drift: registrations/B17_DRIFT.md, committed with this file.

## Ranking metric

Cost per million output tokens at each operating point, at the record's dated price, from the decode rate (batch / TPOT). TTFT and the TTFT and TPOT spreads are stored as diagnostics and never affect rank.

## Per record

Five or more repetitions in one session under identical conditions; ten in the ranked sweep. Repetitions whose conditions fields differ are rejected before any statistic.

```
spread_rel = (max - min) / median
se         = 1.2533 * (spread_rel / d2(n)) / sqrt(n)
half_width = max(tolerance_floor, 2 * se)
interval   = median * (1 - half_width), median * (1 + half_width)
```

| n | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|
| d2(n) | 2.326 | 2.534 | 2.704 | 2.847 | 2.970 | 3.078 |

interval_basis is `se` when 2 * se exceeds the floor, `floor` otherwise, and `floor_only` below five repetitions.

## Thresholds

| rule | value |
|---|---|
| Tie (D17a) | two ranked rows tie when their intervals overlap |
| Tolerance floor | 2.5% + 1.25 x tau_ucl, per family, from registrations/B17_DRIFT.md |
| Family unranked | floor above 25% (tau_ucl above 18%) |
| No drift study | family unranked, flag `drift_not_measured` |
| Unstable | spread_rel above 40%: flag `unstable`, not ranked |
| Few repetitions | fewer than 5: shown, labeled, not ranked; interval is the floor alone (`floor_only`) |
| Quality | ranked only with quality_eval evaluated and meets_floor true (registrations/B14_QUALITY_FLOOR.md) |
| Identity | ranked only with identity_level detected |

## Published per record

median, spread_rel, se, half_width, interval_low, interval_high, interval_basis (se, floor or floor_only), floor, threshold, rule_version, tau, flags (a list; [] when none), quality_eval, meets_floor, identity_level, model_revision, repo_sha. Drift is published per family in the sidecar.

## Family floors

Filled only by the registered formula, floor = 0.025 + 1.25 x tau_ucl, applied to the tau_ucl that `bench/drift.py` reports in registrations/B17_DRIFT-RESULTS.md. No other input enters this table.

| family | tau_ucl | floor | status |
|---|---|---|---|
| NVIDIA | from B17_DRIFT-RESULTS.md | 0.025 + 1.25 x tau_ucl | |
| AMD | from B17_DRIFT-RESULTS.md | 0.025 + 1.25 x tau_ucl | |
