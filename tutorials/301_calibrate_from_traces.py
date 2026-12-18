"""Tutorial 301: calibrate efficiency factors from measured traces.

Uses the mock harness so it runs with zero GPUs; on real hardware only the
data source changes (see docs/bench.md).
Run: python tutorials/301_calibrate_from_traces.py
Expected: holdout MAPE at/near the noise floor; fits with 95% CIs.
"""
from bench.mock_server import mock_args
from bench.sounding import run_sweep
from berth import FLEET, calibrate

args = mock_args("h100-sxm", "llama3-8b", seed=7)
traces = run_sweep(args)
fleet, report = calibrate(FLEET, traces)
(mfu_lo, mfu_hi), (bw_lo, bw_hi) = report.ci95["h100-sxm"]
print(f"\nholdout MAPE: {report.mape_prior:.1%} -> {report.mape_calibrated:.1%}")
print(f"h100-sxm mfu    {fleet['h100-sxm'].mfu:.3f}  95% CI [{mfu_lo:.3f}, {mfu_hi:.3f}]")
print(f"h100-sxm bw_eff {fleet['h100-sxm'].bw_eff:.3f}  95% CI [{bw_lo:.3f}, {bw_hi:.3f}]")
