"""tools/gen_arena_data.py: the rules the Chip Arena console ranks by."""

import importlib.util
import json
from pathlib import Path

import pytest

from berth.silicon import FLEET

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "gen_arena_data", ROOT / "tools" / "gen_arena_data.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

CELLS = gen.load_cells()
LIST = {s: hw.base_price_hr for s, hw in FLEET.items()}
VOICE = gen.WORKLOADS[0]


def quote(**over):
    q = {"silicon": "l40s", "provider": "Runpod", "tier": "Pods, on demand",
         "usd_per_hr": 1.09,
         "availability": "available", "url": "https://www.runpod.io/pricing",
         "date_quoted": "2026-12-05"}
    q.update(over)
    return q


def write_quotes(tmp_path, *quotes):
    p = tmp_path / "prices.json"
    p.write_text(json.dumps({"quotes": list(quotes)}))
    return p


def test_committed_prices_file_is_valid():
    quotes = gen.load_quotes()
    assert set(quotes) <= set(FLEET)


@pytest.mark.parametrize("bad", [
    {"silicon": "nope"}, {"usd_per_hr": 0}, {"usd_per_hr": "1.09"}, {"url": "http://x"},
    {"date_quoted": "Dec 5"}, {"provider": ""},
])
def test_a_bad_quote_stops_the_build(tmp_path, bad):
    with pytest.raises(SystemExit):
        gen.load_quotes(write_quotes(tmp_path, quote(**bad)))


def test_two_quotes_for_one_chip_stop_the_build(tmp_path):
    with pytest.raises(SystemExit):
        gen.load_quotes(write_quotes(tmp_path, quote(), quote()))


def test_a_chip_without_a_quote_falls_back_to_the_list_price(tmp_path):
    history = {s: {"date": "2026-07-02", "url": "u"} for s in FLEET}
    out = gen.prices(history, gen.load_quotes(write_quotes(tmp_path, quote())))
    assert out["l40s"]["basis"] == "quote" and out["l40s"]["usd_per_hr"] == 1.09
    assert out["l40s"]["availability"] == "available"
    assert out["h100-pcie"] == {"usd_per_hr": FLEET["h100-pcie"].base_price_hr, "basis": "list",
                                "url": "u", "date": "2026-07-02"}


def test_cost_matches_berths_formula():
    # $/hr over output tokens per hour, per million: 1 device, batch 8, 10 ms.
    assert gen.cost_per_m(2.0, 1, 8, 10.0) == pytest.approx(2.0 / (800 * 3600) * 1e6)


def test_snap_keeps_exact_settings_and_refuses_distant_ones():
    assert gen.snap(VOICE, CELLS) == {"prompt": 512, "output": 128}
    assert gen.snap({**VOICE, "prompt": 16384}, CELLS) is None
    assert gen.snap({**VOICE, "output": 1024}, CELLS) is None
    assert gen.snap({**VOICE, "model": "llama3-70b"}, CELLS) is None
    assert gen.snap({**VOICE, "prompt": 4096}, CELLS)["prompt"] in (7680, 7681, 7682)


def test_ranking_is_by_cost_and_ranks_only_bf16_rows_that_meet_the_deadline():
    for w in gen.WORKLOADS:
        b = gen.board(w, CELLS, LIST)
        costs = [r["cost"] for r in b["ranked"]]
        assert costs == sorted(costs)
        assert all(r["feasible"] and not r["cell"].endswith("_fp8") for r in b["ranked"])


def test_fp8_is_held_out_by_the_quality_floor():
    b = gen.board(VOICE, CELLS, LIST)
    fp8 = [r for r in b["unranked"] if r["cell"].endswith("_fp8")]
    assert fp8 and all(r["why"] == "quality" for r in fp8)


def test_a_deadline_nobody_meets_ranks_nobody():
    b = gen.board({**VOICE, "ttft_ms": 1}, CELLS, LIST)
    assert b["ranked"] == [] and b["picks"] is None


def test_an_empty_corpus_ranks_nothing():
    b = gen.board(VOICE, [], LIST)
    assert b["at"] is None and b["ranked"] == [] and len(b["not_run"]) == len(FLEET)


def test_the_slower_record_decides():
    cell = next(c for c in CELLS if c["cell"] == "l40s_llama3-8b")
    row = gen.measured_row(cell, VOICE, {"prompt": 512, "output": 128}, LIST["l40s"])
    recs = gen.setting_records(cell, {"prompt": 512, "output": 128}, row["batch"])
    assert row["tpot_ms"] == max(r["measured_tpot_ms"] for r in recs)
    assert row["ttft_ms"] == max(r["measured_ttft_ms"] for r in recs)


def test_estimates_are_never_ranked_and_cover_only_unmeasured_chips():
    b = gen.board(VOICE, CELLS, LIST)
    measured = {r["cell"].split("_")[0] for r in b["ranked"] + b["unranked"]
                if not r["cell"].endswith("_fp8")}
    assert not measured & {e["silicon"] for e in b["estimates"]}


def test_fixture_is_current():
    """The page's tests compare against this file; regenerate with tools/gen_arena_data.py."""
    fixture = json.loads((ROOT / "arena" / "test" / "fixtures" / "boards.json").read_text())
    price_of = {s: p["usd_per_hr"] for s, p in gen.prices(
        {s: {"date": "", "url": ""} for s in FLEET}, gen.load_quotes()).items()}
    assert fixture[0] == gen.board(VOICE, CELLS, price_of)
